"""Strategy backtests and archived results."""
import datetime
import json
import logging
from contextvars import copy_context
from typing import Annotated, Any, Dict, List, Literal, Optional
from uuid import UUID

from anyio import CancelScope
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import desc
from sqlalchemy.orm import Session

from core import strategy
from core.backtest_market import warmup_start
from core.batch_market import BatchMarketRegistry, market_key
from core.constants import DEFAULT_INITIAL_CASH
from core.contract_backtest import contract_scope
from core.database import BacktestRecord
from core.engine import BacktestEngine
from core.errors import internal_error
from core.history import archive_page, history_page, summary_query, summary
from core.market_worker import market_worker_session
from core.optimizer import OPTIMIZABLE_STRATEGIES, StrategyOptimizer
from core.result_window import timestamp
from dependencies import get_db

router = APIRouter(prefix='/api/backtest')
logger = logging.getLogger(__name__)


class BacktestRequest(BaseModel):
    symbol: str
    period: str
    market_type: str = "futures" # 市场类型：futures/stock
    strategy_params: Dict[str, Any]
    initial_cash: float = DEFAULT_INITIAL_CASH
    auto_optimize: bool = False # 是否开启自动优化
    start_date: Optional[str] = None # 开始时间 (YYYY-MM-DD)
    end_date: Optional[str] = None   # 结束时间 (YYYY-MM-DD)
    strategy_name: str = "TrendFollowingStrategy"
    data_source: str = "main" # 数据来源: main (主力), weighted (加权/指数)
    data_provider: Literal['akshare', 'tqsdk', 'gm', 'tdx'] = 'akshare'
    contract_month: Optional[str] = Field(default=None, pattern=r'^\d{2}(0[1-9]|1[0-2])$')
    contract_end_date: Optional[str] = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')
    synthesize_60: bool = False


def resolve_backtest_contract(request):
    if request.contract_month:
        scope = contract_scope(request.symbol, request.contract_month, request.market_type,
                               request.data_provider, request.data_source, end_date=request.contract_end_date,
                               strategy_name=request.strategy_name)
        return request.model_copy(update=scope)
    return request


batch_markets = BatchMarketRegistry()


class BatchMarketRequest(BaseModel):
    batch_id: UUID
    tasks: List[BacktestRequest] = Field(min_length=2, max_length=5000)


@router.post('/batch-market')
def prepare_batch_market(batch: BatchMarketRequest):
    warmups = {}
    for task in batch.tasks:
        try:
            req = resolve_backtest_contract(task)
            if not req.start_date:
                continue
            cls = getattr(strategy, req.strategy_name)
            params = {**dict(cls.params._getitems()), **req.strategy_params}
            start = warmup_start(timestamp(req.start_date, '开始日期'), req.period, params)
        except (AttributeError, ValueError, TypeError, OverflowError):
            continue  # The corresponding item reports its own validation error.
        args = dict(symbol=req.symbol, period=req.period, market_type=req.market_type,
                    end_date=req.end_date, data_source=req.data_source, data_provider=req.data_provider,
                    cache_contract=True, required_start_date=req.start_date)
        if req.synthesize_60 and req.period == '60':
            args['synthesize_60'] = True
        key = market_key(args)
        warmups[key] = min(warmups.get(key, start), start)
    batch_markets.get(batch.batch_id, warmups)
    return {'batch_id': str(batch.batch_id)}


@router.post("")
def run_backtest(request: BacktestRequest, batch_id: UUID | None = None):
    try:
        request = resolve_backtest_contract(request)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    print(f"收到回测请求: {request.symbol}, {request.period}, {request.market_type}, {request.strategy_params}, 策略: {request.strategy_name}, 自动优化: {request.auto_optimize}, 时间段: {request.start_date} - {request.end_date}")
    scope = batch_markets.get(batch_id) if batch_id else None
    engine = BacktestEngine(scope) if scope else BacktestEngine()

    # 1. 运行初始回测
    result = engine.run(
        symbol=request.symbol,
        period=request.period,
        market_type=request.market_type,
        strategy_params=request.strategy_params,
        initial_cash=request.initial_cash,
        start_date=request.start_date,
        end_date=request.end_date,
        strategy_name=request.strategy_name,
        data_source=request.data_source,
        data_provider=request.data_provider,
        contract_month=request.contract_month, contract_end_date=request.contract_end_date,
        synthesize_60=request.synthesize_60
    )

    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])

    result['optimization_info'] = {'triggered': False}
    if request.auto_optimize and request.strategy_name in OPTIMIZABLE_STRATEGIES:
        # Specific contracts are already resolved. Passing contract_month again
        # would reset the split dates to the full delivery window.
        try:
            optimizer = StrategyOptimizer(engine) if scope else StrategyOptimizer()
            result['optimization_info'] = optimizer.validate_candidate(
                result, symbol=request.symbol, period=request.period, initial_params=request.strategy_params,
                strategy_name=request.strategy_name, data_provider=request.data_provider, data_source=request.data_source,
                market_type=request.market_type, initial_cash=request.initial_cash, synthesize_60=request.synthesize_60,
            )
        except Exception:
            logger.exception('Backtest candidate validation failed')
            result['optimization_info']['message'] = '样本外验证未完成，已保留原始回测报告。'
    return result


class BacktestBatchRequest(BaseModel):
    batch_id: UUID | None = None
    tasks: list[Any] = Field(min_length=1, max_length=4)


def batch_rows(batch):
    with market_worker_session():
        for index, payload in enumerate(batch.tasks):
            try:
                request = BacktestRequest.model_validate(payload)
                report = run_backtest(request, batch_id=batch.batch_id)
                line = json.dumps({'index': index, 'success': True, 'data': report},
                                  ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            except ValidationError as error:
                line = json.dumps({'index': index, 'success': False,
                                   'detail': error.errors(include_url=False, include_context=False, include_input=False)},
                                  ensure_ascii=False)
            except HTTPException as error:
                line = json.dumps({'index': index, 'success': False, 'detail': error.detail}, ensure_ascii=False)
            except Exception:
                logger.exception('Backtest batch item %d failed', index)
                line = json.dumps({'index': index, 'success': False, 'detail': '回测执行失败，请查看后端日志'}, ensure_ascii=False)
            yield (line + '\n').encode('utf-8')


class BacktestBatchResponse(StreamingResponse):
    def __init__(self, rows):
        self.rows = rows
        self.worker_context = copy_context()
        super().__init__(self.iterate_rows(), media_type='application/x-ndjson',
                         headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})

    async def iterate_rows(self):
        # Each step may use a different thread. Keep the same provider session across them.
        while (row := await run_in_threadpool(self.worker_context.run, next, self.rows, None)) is not None:
            yield row

    async def stream_response(self, send):
        try:
            await super().stream_response(send)
        finally:
            # Wait for any current item, then close its worker even if the client disconnected.
            with CancelScope(shield=True):
                await run_in_threadpool(self.worker_context.run, self.rows.close)


@router.post('/batch', response_class=StreamingResponse)
def run_backtest_batch(batch: BacktestBatchRequest):
    return BacktestBatchResponse(batch_rows(batch))


class SaveBacktestRequest(BaseModel):
    symbol: str
    period: str
    strategy_name: str
    strategy_params: Dict[str, Any]
    initial_cash: Optional[float] = None
    final_value: Optional[float] = None
    net_profit: Optional[float] = None
    return_rate: Optional[float] = None
    sharpe_ratio: Optional[float] = None
    max_drawdown: Optional[float] = None
    total_trades: Optional[int] = None
    win_rate: Optional[float] = None
    detail_data: Dict[str, Any]

@router.post("/save")
def save_backtest_result(request: SaveBacktestRequest, db: Session = Depends(get_db)):
    try:
        record = BacktestRecord(
            symbol=request.symbol,
            period=request.period,
            strategy_name=request.strategy_name,
            strategy_params=request.strategy_params,
            initial_cash=request.initial_cash,
            final_value=request.final_value,
            net_profit=request.net_profit,
            return_rate=request.return_rate,
            sharpe_ratio=request.sharpe_ratio,
            max_drawdown=request.max_drawdown,
            total_trades=request.total_trades,
            win_rate=request.win_rate,
            detail_data=request.detail_data,
            is_optimized=0
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return {"status": "success", "id": record.id}
    except Exception:
        db.rollback()
        raise internal_error('回测保存失败，请稍后重试') from None

@router.get("/list")
def list_backtests(db: Session = Depends(get_db)):
    try:
        records = summary_query(db).order_by(desc(BacktestRecord.timestamp), desc(BacktestRecord.id)).all()
        return [summary(record) for record in records]
    except Exception:
        raise internal_error('历史记录读取失败，请稍后重试') from None

@router.get('/history')
def paged_backtests(cursor: Annotated[Optional[int], Query(gt=0)] = None,
                    limit: Annotated[int, Query(ge=1, le=500)] = 200,
                    db: Session = Depends(get_db)):
    return history_page(db, cursor=cursor, limit=limit)


@router.get('/archive')
def get_backtest_archive(page: Annotated[int, Query(ge=1)] = 1,
                         limit: Annotated[int, Query(ge=1, le=100)] = 10,
                         query: Annotated[str, Query(max_length=100)] = '', symbol: str | None = None,
                         strategy: str | None = None, outcome: Literal['profit', 'loss', 'flat'] | None = None,
                         start: datetime.date | None = None, end: datetime.date | None = None,
                         sort: Literal['savedAt', 'returnPct', 'netProfit', 'drawdownPct'] = 'savedAt',
                         direction: Literal['asc', 'desc'] = 'desc', charts: bool = True,
                         alias_symbols: Annotated[list[str] | None, Query(max_length=200)] = None,
                         alias_strategies: Annotated[list[str] | None, Query(max_length=200)] = None,
                         db: Session = Depends(get_db)):
    return archive_page(db, page=page, limit=limit, query=query, symbol=symbol, strategy=strategy, outcome=outcome,
                        start=start, end=end, sort=sort, direction=direction, charts=charts,
                        alias_symbols=alias_symbols or (), alias_strategies=alias_strategies or ())


@router.get("/{record_id}")
def get_backtest_detail(record_id: int, db: Session = Depends(get_db)):
    try:
        record = db.query(BacktestRecord).filter(BacktestRecord.id == record_id).first()
        if not record:
            raise HTTPException(status_code=404, detail="Record not found")

        # 基础 metrics 从数据库列获取
        metrics = {
            "initial_cash": record.initial_cash,
            "final_value": record.final_value,
            "net_profit": record.net_profit,
            "return_rate": record.return_rate,
            "sharpe_ratio": record.sharpe_ratio,
            "max_drawdown": record.max_drawdown,
            "total_trades": record.total_trades,
            "win_rate": record.win_rate
        }

        # 从 detail_data 中合并更多 metrics (如 max_capital_usage 等)
        # 优先使用 detail_data 中的数据，因为它包含更完整的指标字段
        if record.detail_data and isinstance(record.detail_data, dict):
            saved_metrics = record.detail_data.get("metrics", {})
            if saved_metrics:
                metrics.update(saved_metrics)

        return {
            "id": record.id,
            "timestamp": record.timestamp,
            "symbol": record.symbol,
            "period": record.period,
            "strategy_name": record.strategy_name,
            "strategy_params": record.strategy_params,
            "metrics": metrics,
            "detail_data": record.detail_data
        }
    except HTTPException:
        raise
    except Exception:
        raise internal_error('回测详情读取失败，请稍后重试') from None

@router.delete("/{record_id}")
def delete_backtest(record_id: int, db: Session = Depends(get_db)):
    try:
        record = db.query(BacktestRecord).filter(BacktestRecord.id == record_id).first()
        if not record:
            raise HTTPException(status_code=404, detail="Record not found")
        db.delete(record)
        db.commit()
        return {"status": "success", "message": "Record deleted"}
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise internal_error('回测删除失败，请稍后重试') from None
