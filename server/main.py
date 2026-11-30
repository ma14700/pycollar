from fastapi import FastAPI, HTTPException, Depends, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List, Literal, Annotated
import uvicorn
import sys
import os
import json
import logging
from uuid import UUID

logger = logging.getLogger(__name__)

# 确保 core 模块可以被导入
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import akshare as ak
import datetime
from core.engine import BacktestEngine
from core import strategy
from core.backtest_market import warmup_start
from core.batch_market import BatchMarketRegistry, market_key
from core.result_window import timestamp
from core.errors import internal_error, unexpected_error
from core.database import init_db, SessionLocal, BacktestRecord, SimulationRecord, BacktestNote
from core.backtest_notes import BacktestNotePayload, save_note, note_summary
from core.history import archive_page, history_page, summary_query, summary
from core.optimizer import OPTIMIZABLE_STRATEGIES, StrategyOptimizer
from core.data_loader import fetch_futures_data
from core.constants import FUTURES_MULTIPLIERS, FUTURES_NAMES
from core.tq_provider import provider_status, fetch_tq_quote, fetch_tq_contracts, tq_symbol
from core.gm_provider import provider_status as gm_provider_status, fetch_gm_quote, fetch_gm_contracts
from core.market_cache import MarketCache, ResourceValue
from core.contract_backtest import contract_scope
from core.candle_compare import compare_market_candles
from core.cross_probability import market_cross_probability
from core.simulated_market import load_replay_market, load_replay_daily
from core.simulation_history import save_snapshot, SnapshotConflict, simulation_page, summarize as simulation_summary
from core.recent_news import get_recent_news
from core.jin10_mcp import status as jin10_mcp_status
from core.market_quotes import get_market_quotes
from core.a_grade_backtest import run_a_grade_backtest
from core.keep_simple_v2_report import run_keep_simple_v2_backtest
from sqlalchemy.orm import Session
from sqlalchemy import desc

# 初始化数据库
init_db()

app = FastAPI()
app.add_exception_handler(Exception, unexpected_error)

# 数据库依赖
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# 配置 CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 允许所有来源，生产环境应限制
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class BacktestRequest(BaseModel):
    symbol: str
    period: str
    market_type: str = "futures" # 市场类型：futures/stock
    strategy_params: Dict[str, Any]
    initial_cash: float = 1000000.0 # 初始资金
    auto_optimize: bool = False # 是否开启自动优化
    start_date: Optional[str] = None # 开始时间 (YYYY-MM-DD)
    end_date: Optional[str] = None   # 结束时间 (YYYY-MM-DD)
    strategy_name: str = "TrendFollowingStrategy"
    data_source: str = "main" # 数据来源: main (主力), weighted (加权/指数)
    data_provider: Literal['akshare', 'tqsdk', 'gm'] = 'akshare'
    contract_month: Optional[str] = Field(default=None, pattern=r'^\d{2}(0[1-9]|1[0-2])$')
    synthesize_60: bool = False


@app.get('/api/data/providers')
def get_data_providers():
    return {"tqsdk": provider_status(), "gm": gm_provider_status()}


@app.get('/api/futures/contracts')
def get_futures_contracts(symbol: str, data_provider: Literal['tqsdk', 'gm'] = 'tqsdk'):
    try:
        resolved = tq_symbol(symbol)
        if not resolved.startswith('KQ.m@'):
            raise ValueError('请选择期货品种后查询具体合约')
        loader = fetch_gm_contracts if data_provider == 'gm' else fetch_tq_contracts
        return MarketCache().resource(f'contracts:v2:{data_provider}:{resolved}',
            lambda: {'contracts': loader(symbol)}, ttl=3600)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None


@app.get('/api/news/recent')
def recent_news(refresh: bool = False, provider: Literal['auto', 'eastmoney', 'google', 'jin10', 'domestic'] = 'auto'):
    return get_recent_news(refresh=refresh, provider=provider)


@app.get('/api/news/jin10/status')
def get_jin10_mcp_status():
    return jin10_mcp_status()


@app.get('/api/market/oil-quotes', include_in_schema=False)
@app.get('/api/market/quotes')
def market_quotes(refresh: bool = False):
    return get_market_quotes(refresh=refresh)


class CandleCompareRequest(BaseModel):
    symbol: str = Field(min_length=2, max_length=24)
    period: Literal['daily', '1', '5', '15', '30', '60'] = 'daily'
    data_provider: Literal['akshare', 'tqsdk', 'gm'] = 'tqsdk'
    data_source: Literal['main', 'weighted'] = 'main'
    window_size: int = Field(default=50, ge=10, le=500)
    top_k: int = Field(default=5, ge=1, le=20)
    min_similarity: float = Field(default=0, ge=0, le=100, allow_inf_nan=False)
    continuation_bars: int = Field(default=20, ge=0, le=200)
    exclude_overlapping_samples: bool = False
    ma_periods: List[Literal[20, 60, 144]] = Field(default_factory=list, max_length=3)
    target_end: Optional[str] = None
    search_start: Optional[str] = None
    search_end: Optional[str] = None
    synthesize_60: bool = False


class CrossProbabilityRequest(BaseModel):
    symbol: str = Field(min_length=2, max_length=24)
    period: Literal['daily', '1', '5', '15', '30', '60'] = 'daily'
    data_provider: Literal['akshare', 'tqsdk', 'gm'] = 'tqsdk'
    data_source: Literal['main', 'weighted'] = 'main'
    pairs: List[Literal['20/55', '20/144', '55/144']] = Field(min_length=1, max_length=3)
    observation_bars: Optional[int] = Field(default=None, strict=True, ge=1, le=10000)
    observation_delay: int = Field(default=0, strict=True, ge=0, le=10000)
    reverse_exit: bool = False
    optimize: bool = False
    max_search_bars: int = Field(default=200, strict=True, ge=1, le=1000)
    start: Optional[str] = None
    end: Optional[str] = None
    synthesize_60: bool = False


class SimulationOrder(BaseModel):
    date: str = Field(min_length=10, max_length=32)
    action: Literal['开多', '开空', '加多', '加空', '减多', '减空', '平多', '平空']
    price: float = Field(gt=0, allow_inf_nan=False)
    size: int = Field(ge=1, le=1000000)
    fee: float = Field(ge=0, allow_inf_nan=False)
    pnl: Optional[float] = Field(default=None, allow_inf_nan=False)
    stopPrice: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)


class SimulationPosition(BaseModel):
    direction: Literal[1, -1]
    price: float = Field(gt=0, allow_inf_nan=False)
    size: int = Field(ge=1, le=1000000)
    date: str = Field(min_length=10, max_length=32)
    entryFee: float = Field(ge=0, allow_inf_nan=False)
    stopPrice: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)
    stopLots: Optional[int] = Field(default=None, ge=1, strict=True)


class SimulationSnapshot(BaseModel):
    revision: int = Field(ge=1)
    symbol: str = Field(min_length=2, max_length=24, pattern=r'^[A-Za-z]+(?:0|\d{4})$')
    data_provider: Literal['akshare', 'tqsdk', 'gm']
    data_source: Literal['main', 'weighted'] = 'main'
    period: Literal['5', '60'] = '60'
    synthesize_60: bool = False
    start_date: str = Field(min_length=10, max_length=32)
    current_time: str = Field(min_length=10, max_length=32)
    current_price: float = Field(gt=0, allow_inf_nan=False)
    initial_cash: float = Field(gt=0, allow_inf_nan=False)
    balance: float = Field(allow_inf_nan=False)
    multiplier: float = Field(gt=0, allow_inf_nan=False)
    margin_rate: float = Field(gt=0, le=1, allow_inf_nan=False)
    fee: float = Field(ge=0, allow_inf_nan=False)
    position: Optional[SimulationPosition] = None
    orders: List[SimulationOrder] = Field(max_length=10000)


def normalize_simulation_record_id(record_id: str):
    try:
        return str(UUID(record_id))
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail='模拟记录编号无效') from None


@app.put('/api/simulation-records/{record_id}')
def put_simulation_record(record_id: str, snapshot: SimulationSnapshot, db: Session = Depends(get_db)):
    canonical_id = normalize_simulation_record_id(record_id)
    try:
        save_snapshot(db, canonical_id, snapshot.revision, snapshot.model_dump(mode='json'))
    except SnapshotConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    return {'id':canonical_id, 'status':'saved'}


@app.get('/api/simulation-records')
def list_simulation_records(db: Session = Depends(get_db), *,
                            page: Annotated[int, Query(ge=1)] = 1, limit: Annotated[int, Query(ge=1, le=100)] = 10,
                            query: Annotated[str, Query(max_length=100)] = '',
                            provider: Literal['tqsdk', 'gm', 'akshare'] | None = None,
                            position: bool | None = None, sort: str = 'updated_at',
                            direction: Literal['asc', 'desc'] = 'desc'):
    return simulation_page(db, page=page, limit=limit, query=query, provider=provider,
                           position=position, sort=sort, direction=direction)


@app.get('/api/simulation-records/{record_id}')
def get_simulation_record(record_id: str, db: Session = Depends(get_db)):
    row = db.get(SimulationRecord, normalize_simulation_record_id(record_id))
    if row is None:
        raise HTTPException(status_code=404, detail='模拟记录不存在')
    return simulation_summary(row, detail=True)


@app.delete('/api/simulation-records/{record_id}')
def delete_simulation_record(record_id: str, db: Session = Depends(get_db)):
    row = db.get(SimulationRecord, normalize_simulation_record_id(record_id))
    if row is None:
        raise HTTPException(status_code=404, detail='模拟记录不存在')
    db.delete(row)
    db.commit()
    return {'status':'deleted'}


@app.get('/api/backtest-notes')
def list_backtest_notes(page: int = Query(1, ge=1), db: Session = Depends(get_db)):
    page_size = 12
    notes = db.query(BacktestNote)
    rows = notes.order_by(BacktestNote.created_at.desc(), BacktestNote.id.desc()).offset((page - 1) * page_size).limit(page_size)
    return {'items': [note_summary(note) for note in rows], 'total': notes.count()}


@app.get('/api/backtest-notes/{note_id}')
def get_backtest_note(note_id: UUID, db: Session = Depends(get_db)):
    note = db.get(BacktestNote, str(note_id))
    if note is None:
        raise HTTPException(status_code=404, detail='回测心得不存在')
    return {**note_summary(note), 'content': note.content, 'snapshot': note.snapshot}


@app.put('/api/backtest-notes/{note_id}')
def put_backtest_note(note_id: UUID, payload: BacktestNotePayload, db: Session = Depends(get_db)):
    save_note(db, str(note_id), payload)
    return {'id': str(note_id)}


class SimulatedMarketRequest(BaseModel):
    data_source: Literal['main', 'weighted'] = 'main'
    symbol: str = Field(min_length=2, max_length=24, pattern=r'^[A-Za-z]+(?:0|\d{4})$')
    start_date: Optional[str] = Field(default=None, min_length=10, max_length=10, pattern=r'^\d{4}-\d{2}-\d{2}$')
    synthesize_60: bool = False
    data_provider: Literal['akshare', 'tqsdk', 'gm'] = 'tqsdk'
    period: Literal['5', '60'] = '60'


class SimulatedDailyRequest(BaseModel):
    data_source: Literal['main', 'weighted'] = 'main'
    symbol: str = Field(min_length=2, max_length=24, pattern=r'^[A-Za-z]+(?:0|\d{4})$')
    start_date: str = Field(min_length=10, max_length=10, pattern=r'^\d{4}-\d{2}-\d{2}$')
    data_provider: Literal['akshare', 'tqsdk', 'gm'] = 'tqsdk'


@app.post('/api/simulated-market/daily')
def simulated_daily(request: SimulatedDailyRequest):
    try:
        return load_replay_daily(**request.model_dump())
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None


@app.post('/api/simulated-market')
def simulated_market(request: SimulatedMarketRequest):
    try:
        return load_replay_market(**request.model_dump())
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None


@app.post('/api/candles/cross-probability')
def cross_probability(request: CrossProbabilityRequest):
    try:
        return market_cross_probability(**request.model_dump())
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except Exception:
        logger.exception('Cross probability calculation failed')
        raise HTTPException(status_code=502, detail='行情分析暂时失败，请检查数据源或稍后重试') from None


@app.post('/api/candles/compare')
def compare_candles(request: CandleCompareRequest):
    try:
        return compare_market_candles(**request.model_dump())
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except Exception:
        raise HTTPException(status_code=502, detail='行情对比暂时失败，请检查数据源或稍后重试') from None

def get_all_stock_info():
    try:
        # 获取A股股票列表 (代码, 名称)
        # 结果包含: code, name
        df = ak.stock_info_a_code_name()
        return df
    except Exception as e:
        print(f"Error fetching stock list from AkShare: {e}")
        return None

def _build_symbols(market_type):
    if market_type == 'futures':
        # FUTURES_NAMES is imported from core.constants
        
        # Generate list from FUTURES_MULTIPLIERS
        futures_list = []
        for code, multiplier in FUTURES_MULTIPLIERS.items():
            # Basic name mapping (can be expanded)
            name = FUTURES_NAMES.get(code, code)
            futures_list.append({
                "code": f"{code}0", # Main contract convention
                "name": f"{code} ({name})", 
                "multiplier": multiplier
            })
        return {"futures": futures_list}
    elif market_type == 'stock':
        stocks_list = []
        
        # 1. Add Indices (Hardcoded as they are not in stock_info_a_code_name usually)
        indices = [
            {"code": "sh000001", "name": "上证指数", "multiplier": 1},
            {"code": "sz399001", "name": "深证成指", "multiplier": 1},
            {"code": "sh000300", "name": "沪深300", "multiplier": 1},
            {"code": "sh000905", "name": "中证500", "multiplier": 1},
            {"code": "sh000852", "name": "中证1000", "multiplier": 1},
            {"code": "sz399006", "name": "创业板指", "multiplier": 1},
        ]
        stocks_list.extend(indices)

        # 2. Fetch Stocks
        df = get_all_stock_info()
        
        if df is not None and not df.empty:
            # Optimize iteration
            records = df.to_dict('records')
            for row in records:
                code = str(row['code'])
                name = row['name']
                
                # Determine prefix
                full_code = code
                if len(code) == 6:
                    if code.startswith('6'):
                        full_code = f"sh{code}"
                    elif code.startswith('0') or code.startswith('3'):
                        full_code = f"sz{code}"
                    elif code.startswith('4') or code.startswith('8') or code.startswith('9'):
                        full_code = f"bj{code}"
                
                stocks_list.append({
                    "code": full_code,
                    "name": name,
                    "multiplier": 100 # Default stock multiplier
                })
        else:
             # Fallback to hardcoded list if network fails
             stocks_list.extend([
                {"code": "sh600519", "name": "贵州茅台", "multiplier": 100},
                {"code": "sz000858", "name": "五粮液", "multiplier": 100},
                {"code": "sh600036", "name": "招商银行", "multiplier": 100},
                {"code": "sz002594", "name": "比亚迪", "multiplier": 100},
                {"code": "sh601318", "name": "中国平安", "multiplier": 100},
                {"code": "sz300750", "name": "宁德时代", "multiplier": 100},
                {"code": "sh600030", "name": "中信证券", "multiplier": 100}
             ])
             
        result = {"stocks": stocks_list}
        return result if df is not None and not df.empty else ResourceValue(result, ttl=60, fallback=True)
    else:
        return {"error": "Invalid market_type"}


@app.get("/api/symbols")
def get_symbols(market_type: str = 'futures'):
    if market_type not in ('futures', 'stock'):
        return {"error": "Invalid market_type"}
    cache_key = 'symbols:v3:futures' if market_type == 'futures' else 'symbols:v1:stock'
    return MarketCache().resource(cache_key, lambda: _build_symbols(market_type),
                                   ttl=86400 if market_type == 'futures' else 21600)

@app.get("/api/quote/latest")
def get_latest_quote(symbol: str, market_type: str = 'futures', data_source: str = 'main', data_provider: Literal['akshare', 'tqsdk', 'gm'] = 'akshare'):
    try:
        if data_provider == 'tqsdk':
            if market_type != 'futures':
                raise ValueError('天勤免费版在本平台仅支持期货')
            return fetch_tq_quote(symbol, data_source)
        if data_provider == 'gm':
            return fetch_gm_quote(symbol, data_source, **({'market_type': market_type} if market_type != 'futures' else {}))
        if market_type == 'stock':
             # 股票日线 (使用最近一年的数据以加快速度)
             start_dt = (datetime.datetime.now() - datetime.timedelta(days=365)).strftime("%Y%m%d")
             end_dt = (datetime.datetime.now() + datetime.timedelta(days=30)).strftime("%Y%m%d")
             code = symbol[-6:]
             try:
                 df = ak.stock_zh_a_hist(symbol=code, period="daily", start_date=start_dt, end_date=end_dt, adjust="qfq")
                 
                 if df is None or df.empty:
                     raise ValueError("Empty dataframe from EastMoney")
                 
                 latest = df.iloc[-1]
                 price = float(latest['收盘'])
                 date = str(latest['日期'])
             except Exception as e:
                 print(f"Quote EastMoney failed, trying Sina: {e}")
                 # Fallback to Sina
                 df = ak.stock_zh_a_daily(symbol=symbol, start_date=start_dt, end_date=end_dt, adjust="qfq")
                 
                 if df is None or df.empty:
                     raise HTTPException(status_code=404, detail="Symbol not found in both sources")
                 
                 latest = df.iloc[-1]
                 price = float(latest['close'])
                 date = str(latest['date'])
        else:
            frame = fetch_futures_data(symbol, period='daily', data_source=data_source)
            price = float(frame.Close.iloc[-1])
            date = str(frame.index[-1].date())

        return {
            "symbol": symbol,
            "price": price,
            "date": date
        }
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        raise internal_error('行情读取失败，请稍后重试') from None

def resolve_backtest_contract(request):
    if request.contract_month:
        scope = contract_scope(request.symbol, request.contract_month, request.market_type,
                               request.data_provider, request.data_source)
        return request.model_copy(update=scope)
    return request


batch_markets = BatchMarketRegistry()


class BatchMarketRequest(BaseModel):
    batch_id: UUID
    tasks: List[BacktestRequest] = Field(min_length=2, max_length=5000)


@app.post('/api/backtest/batch-market')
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


@app.post("/api/backtest")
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
        contract_month=request.contract_month, synthesize_60=request.synthesize_60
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


STRATEGY_CODE_MODULES = (
    ('strategy.py', '主策略模块 (strategy.py)'),
    ('strategy_dkx.py', 'DKX 多空线策略 (strategy_dkx.py)'),
    ('strategy_rr3.py', '20/55 ATR 盈亏比策略 (strategy_rr3.py)'),
    ('strategy_base.py', '策略基类 (strategy_base.py)'),
    ('ma5_55_cross.py', '5/55 均线交叉策略 (ma5_55_cross.py)'),
    ('ma20_60_cross.py', '20/60 均线交叉策略 (ma20_60_cross.py)'),
)
_STRATEGY_MODULE_FILES = {key for key, _ in STRATEGY_CODE_MODULES}


@app.get("/api/strategy/code")
def get_strategy_code(module: str = 'strategy.py'):
    if module not in _STRATEGY_MODULE_FILES:
        raise HTTPException(status_code=400, detail='不支持的策略模块')
    try:
        strategy_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "core", module)
        with open(strategy_path, "r", encoding="utf-8") as f:
            code = f.read()
        return {
            "module": module,
            "code": code,
            "modules": [{"key": key, "label": label} for key, label in STRATEGY_CODE_MODULES],
        }
    except Exception:
        raise internal_error('策略代码读取失败，请稍后重试') from None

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

@app.post("/api/backtest/save")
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

@app.get("/api/backtest/list")
def list_backtests(db: Session = Depends(get_db)):
    try:
        records = summary_query(db).order_by(desc(BacktestRecord.timestamp), desc(BacktestRecord.id)).all()
        return [summary(record) for record in records]
    except Exception:
        raise internal_error('历史记录读取失败，请稍后重试') from None

@app.get('/api/backtest/history')
def paged_backtests(cursor: Annotated[Optional[int], Query(gt=0)] = None,
                    limit: Annotated[int, Query(ge=1, le=500)] = 200,
                    db: Session = Depends(get_db)):
    return history_page(db, cursor=cursor, limit=limit)


@app.get('/api/backtest/archive')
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


@app.get("/api/backtest/{record_id}")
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

@app.delete("/api/backtest/{record_id}")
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

class BatchAnalyzeRequest(BaseModel):
    symbols: List[str]
    period: str
    market_type: str = "futures"
    strategy_params: Dict[str, Any]
    strategy_name: str = "TrendFollowingStrategy"
    data_provider: Literal['akshare', 'tqsdk', 'gm'] = 'akshare'
    data_source: Literal['main', 'weighted'] = 'main'
    synthesize_60: bool = False


@app.post("/api/strategy/batch-analyze")
def batch_analyze(request: BatchAnalyzeRequest):
    engine = BacktestEngine()
    results = engine.analyze_batch(
        symbols=request.symbols,
        period=request.period,
        strategy_params=request.strategy_params,
        strategy_name=request.strategy_name,
        market_type=request.market_type,
        data_provider=request.data_provider,
        data_source=request.data_source, synthesize_60=request.synthesize_60
    )
    return {"results": results}

class StrategyDetailRequest(BaseModel):
    symbol: str
    period: str
    strategy_name: str
    strategy_params: Dict[str, Any]
    market_type: Literal['futures', 'stock'] = 'futures'
    data_provider: Literal['akshare', 'tqsdk', 'gm'] = 'akshare'
    data_source: Literal['main', 'weighted'] = 'main'
    start_date: Optional[str] = None
    as_of: Optional[str] = None
    history_start: Optional[str] = None
    daily_history_start: Optional[str] = None
    synthesize_60: bool = False


@app.post('/api/strategy/detail')
def strategy_detail(request: StrategyDetailRequest):
    result = BacktestEngine().analyze_detail(**request.model_dump())
    if 'error' in result:
        raise HTTPException(status_code=400, detail=result['error'])
    return result


class ScanRequest(BaseModel):
    symbols: List[str] = Field(min_length=1)
    period: Literal['1', '5', '15', '30', '60', 'daily', 'weekly']
    scan_window: int = Field(ge=1, le=10000)
    market_type: Literal['futures', 'stock'] = 'futures'
    strategy_params: Dict[str, Any]
    strategy_name: str = "TrendFollowingStrategy"
    data_provider: Literal['akshare', 'tqsdk', 'gm'] = 'akshare'
    data_source: Literal['main', 'weighted'] = 'main'
    synthesize_60: bool = False

@app.post("/api/strategy/scan")
def scan_strategy(request: ScanRequest):
    return {"results": BacktestEngine().scan_signals(**request.model_dump())}


class AGradeBacktestRequest(BaseModel):
    symbol: str = Field(min_length=2, max_length=24, pattern=r'^[A-Za-z]+(?:0|\d{4})$')
    start_date: str = Field(default='2026-08-23', min_length=10, max_length=10)
    end_date: Optional[str] = Field(default=None, min_length=10, max_length=10)
    data_provider: Literal['akshare', 'tqsdk', 'gm'] = 'gm'
    min_score: int = Field(default=5, ge=4, le=6)
    require_oi_inflow: bool = False
    stop_multiplier: float = Field(default=1.2, ge=0.5, le=3.0, allow_inf_nan=False)
    wick_buffer: float = Field(default=4.0, ge=0.0, le=50.0, allow_inf_nan=False)
    be_r: float = Field(default=1.0, ge=0.5, le=3.0, allow_inf_nan=False)
    tp_r: float = Field(default=3.0, ge=1.5, le=8.0, allow_inf_nan=False)
    partial_tp_r: Optional[float] = Field(default=None, ge=1.0, le=5.0, allow_inf_nan=False)
    synthesize_60: bool = False
    require_risk_checks: bool = True
    round_trip_cost: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)


@app.post("/api/a-grade/backtest")
def a_grade_backtest(request: AGradeBacktestRequest):
    try:
        return run_a_grade_backtest(**request.model_dump())
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except Exception:
        raise internal_error('A级单回测计算失败，请稍后重试') from None


class KeepSimpleV2BacktestRequest(BaseModel):
    symbol: str = Field(min_length=2, max_length=24, pattern=r'^[A-Za-z]+(?:0|99)$')
    start_date: datetime.date | None = None
    end_date: datetime.date | None = None
    data_provider: Literal['tqsdk', 'gm'] = 'tqsdk'
    cooling_enabled: bool = False


@app.post("/api/a-grade/keep-simple-v2")
def keep_simple_v2_backtest(request: KeepSimpleV2BacktestRequest):
    try:
        return run_keep_simple_v2_backtest(**request.model_dump())
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except Exception:
        raise internal_error('Keep Simple v2.0 回测计算失败，请稍后重试') from None

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
