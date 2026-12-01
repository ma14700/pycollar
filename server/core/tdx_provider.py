"""TongDaXin (TDX) extended-market read-only futures data adapter."""
from __future__ import annotations

import importlib.util
import logging
import math
import re
import struct
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache

import numpy as np
import pandas as pd

from .bar_clock import BAR_END, beijing_index
from .contract_backtest import contract_choices
from .market_cache import MarketCache, is_contract
from .synthetic_hour import BONDS, FINANCIAL, NIGHT_230AM
from .tq_provider import EXCHANGES, completed_weekly_bars

logger = logging.getLogger(__name__)

# TDX 扩展市场编号映射（INE 能源中心品种在通达信归入 SH_FUTURES=30）
TDX_EXCHANGE_MARKET = {
    "CZCE": 28,
    "DCE": 29,
    "SHFE": 30,
    "INE": 30,
    "CFFEX": 47,
    "GFEX": 66,
}

# TDX K线周期编号（参见 opentdx.const.PERIOD）
PERIODS = {
    "1": 7,
    "5": 0,
    "15": 1,
    "30": 2,
    "60": 3,
    "daily": 4,
    "weekly": 4,
}
PAGE_SIZE = 700
DEFAULT_MAX_PAGES = 42


def _price_decimals_for_symbol(symbol: str) -> int:
    """根据期货品种根代码决定价格清洗精度（国债保留 3 位，其余商品/股指保留 2 位），消除 float32 尾差。"""
    match = re.match(r"^\s*([A-Za-z]+)", symbol)
    root = match.group(1).upper() if match else ""
    return 3 if root in BONDS else 2


def provider_status() -> dict:
    """返回通达信直连数据源状态（免账号/免 Token，安装 opentdx 即用）。"""
    installed = importlib.util.find_spec("opentdx") is not None
    return {
        "configured": installed,
        "installed": installed,
        "free": True,
        "page_size": PAGE_SIZE,
        "max_bars": PAGE_SIZE * DEFAULT_MAX_PAGES,
    }


def _resolve_exchange(product: str) -> tuple[str, int]:
    """根据品种根代码解析交易所名称与通达信扩展市场编号。"""
    exchange = next(
        (ex for ex, products in EXCHANGES.items() if product in products.split()),
        None,
    )
    if exchange is None or exchange not in TDX_EXCHANGE_MARKET:
        raise ValueError(f"通达信暂未配置品种 {product} 的交易所")
    return exchange, TDX_EXCHANGE_MARKET[exchange]


def tdx_symbol(symbol: str, data_source: str = "main") -> tuple[int, str, str]:
    """将项目统一代码转换为 (tdx_market_id, tdx_code, display_symbol)。"""
    if data_source not in ("main", "weighted"):
        raise ValueError("不支持的通达信合约口径")
    match = re.fullmatch(r"([A-Za-z]+)(\d+)", symbol.strip())
    if not match:
        raise ValueError("通达信合约格式无效，请选择期货品种或具体合约")
    product, suffix = match.group(1).upper(), match.group(2)
    exchange, market_id = _resolve_exchange(product)
    if suffix == "0":
        code = f"{product}{'L9' if data_source == 'weighted' else 'L8'}"
        return market_id, code, f"{exchange}.{code}"
    if data_source == "weighted":
        raise ValueError("加权指数请使用品种主连代码，如 JM0")
    if len(suffix) == 3 and exchange == "CZCE":
        # 通达信郑商所具体合约统一使用 4 位年月（如 MA2701），3 位年份自动补 2
        suffix = f"2{suffix}"
    if len(suffix) != 4:
        raise ValueError("通达信具体合约月份须为四位 YYMM，例如 JM2701")
    code = f"{product}{suffix}"
    return market_id, code, f"{exchange}.{code}"


def _decode_tdx_oi(amount_val) -> int:
    """解码通达信扩展行情 K 线 amount 字段中打包的 32 位整数持仓量。"""
    try:
        return int(struct.unpack("<I", struct.pack("<f", float(amount_val)))[0])
    except (ValueError, TypeError, struct.error, OverflowError):
        return 0


@lru_cache(maxsize=32)
def _day_bar_starts(minutes: int, session: str, long_night: bool) -> dict[int, int]:
    """将交易时段内的结束分钟映射到原生柱的开始分钟。负数指前一夜。"""
    if session == "financial":
        sessions = [(570, 690), (780, 900)]
    elif session == "bonds":
        sessions = [(570, 690), (780, 915)]
    else:
        sessions = [(540, 615), (630, 690), (810, 900)]
        if long_night:
            sessions.insert(0, (-180, 150))
    traded = [minute for first, last in sessions for minute in range(first, last)]
    starts = {}
    for offset in range(0, len(traded), minutes):
        last_minute = traded[min(offset + minutes, len(traded)) - 1]
        starts[last_minute + 1] = traded[offset]
    return starts


def _normalize_minute_rows(rows: list[dict], period: str, now: pd.Timestamp, symbol: str = "") -> pd.DataFrame:
    """还原通达信夜盘所属交易日标记为真实北京时间，并转为 bar_start 索引与 BAR_END 列。"""
    records = []
    prev_day_date = None
    night_date = None
    night_base = None
    product_match = re.search(r"(?:^|\.)([A-Za-z]+)\d", symbol)
    product = product_match[1].upper() if product_match else ""
    session = "bonds" if product in BONDS else "financial" if product in FINANCIAL else "commodity"
    minutes = int(period)
    for item in rows:
        dt = pd.Timestamp(item["date_time"])
        trading_date = dt.normalize()
        minute = dt.hour * 60 + dt.minute
        if 6 <= dt.hour < 16:
            real_end = dt
            long_hourly = product in NIGHT_230AM and period == "60"
            has_night = night_date == trading_date
            if long_hourly and minute == 570 and prev_day_date is None and not has_night:
                # The history window may begin inside a bar spanning the previous night.
                prev_day_date = trading_date
                continue
            start_minute = _day_bar_starts(minutes, session, long_hourly).get(minute, minute - minutes)
            start_day = trading_date
            if long_hourly and start_minute < 540:
                if has_night:
                    start_day = night_base
                else:
                    start_minute = 540
            start = start_day + pd.Timedelta(minutes=start_minute)
            prev_day_date = trading_date
        elif dt.hour >= 20 or dt.hour < 6:
            if night_date != trading_date:
                night_date = trading_date
                night_base = prev_day_date if prev_day_date is not None and prev_day_date < trading_date else trading_date - pd.offsets.BDay(1)
                # The virtual night calendar starts at midnight after the evening session.
                night_base += pd.Timedelta(days=1)
            night_minute = minute - 1440 if dt.hour >= 20 else minute
            # 00:00 can be in either branch, but uses the same midnight origin.
            real_end = night_base + pd.Timedelta(minutes=night_minute)
            start_minute = _day_bar_starts(minutes, session, True).get(night_minute, night_minute - minutes)
            start = night_base + pd.Timedelta(minutes=start_minute)
        else:
            real_end = dt
            start = dt - pd.Timedelta(minutes=minutes)

        if real_end > now:
            continue
        records.append({
            "timestamp": start,
            BAR_END: real_end,
            "Open": float(item["open"]),
            "High": float(item["high"]),
            "Low": float(item["low"]),
            "Close": float(item["close"]),
            "Volume": int(item.get("vol") or 0),
            "OpenInterest": _decode_tdx_oi(item.get("amount", 0)),
        })

    if not records:
        return pd.DataFrame()
    df = pd.DataFrame(records).drop_duplicates()
    if df["timestamp"].duplicated().any():
        raise ValueError("通达信返回的 K 线时间冲突，无法安全使用行情")
    df = df.set_index("timestamp").sort_index()
    df.index = beijing_index(df.index)
    return df


def _normalize_daily_rows(rows: list[dict], now: pd.Timestamp) -> pd.DataFrame:
    """清洗通达信日线并剔除当日未收盘柱。"""
    records = []
    for item in rows:
        day = pd.Timestamp(item["date_time"]).normalize()
        if day + pd.Timedelta(hours=15, minutes=15) > now:
            continue
        records.append({
            "timestamp": day,
            "Open": float(item["open"]),
            "High": float(item["high"]),
            "Low": float(item["low"]),
            "Close": float(item["close"]),
            "Volume": int(item.get("vol") or 0),
            "OpenInterest": _decode_tdx_oi(item.get("amount", 0)),
        })
    if not records:
        return pd.DataFrame()
    df = pd.DataFrame(records).drop_duplicates(subset=["timestamp"], keep="last").set_index("timestamp").sort_index()
    df.index = beijing_index(df.index)
    return df


def _validate_ohlc(df: pd.DataFrame, price_decimals: int = 2) -> pd.DataFrame:
    """清洗 float32 尾差并校验通达信数值与高低价关系，防止脏数据进入回测。"""
    columns = ["Open", "High", "Low", "Close", "Volume", "OpenInterest"]
    price_cols = ["Open", "High", "Low", "Close"]
    df[columns] = df[columns].apply(pd.to_numeric, errors="coerce")
    df = df.dropna(subset=columns)
    if df.empty:
        raise ValueError("通达信未返回有效 K 线")
    df[price_cols] = df[price_cols].round(price_decimals)
    if not np.isfinite(df[columns].to_numpy()).all() or (df[price_cols] <= 0).any().any():
        raise ValueError("通达信返回了无效价格，已停止回测")
    if (
        (df.High < df[["Open", "Close", "Low"]].max(axis=1))
        | (df.Low > df[["Open", "Close", "High"]].min(axis=1))
    ).any():
        raise ValueError("通达信返回的高低价关系异常，已停止回测")
    return df


@contextmanager
def _tdx_client():
    """为一次查询建立连接，登录或读取失败时也释放套接字。"""
    try:
        from opentdx.client import exQuotationClient
    except ImportError as error:
        raise ValueError("无法加载通达信依赖 opentdx，请运行项目启动脚本安装依赖") from error

    client = exQuotationClient(heartbeat=False, raise_exception=True)
    try:
        try:
            connected = client.connect(time_out=5) is not None and client.login()
        except Exception as error:
            raise ConnectionError("通达信连接或登录失败") from error
        if not connected:
            raise ConnectionError("通达信连接或登录失败")
        try:
            yield client
        except (ValueError, ConnectionError):
            raise
        except Exception as error:
            raise ConnectionError("通达信行情连接中断，请稍后重试") from error
    finally:
        try:
            client.disconnect()
        except Exception:
            logger.debug("关闭通达信连接失败", exc_info=True)


@dataclass
class KlinePages:
    rows: list[dict]
    stop_reason: str


def _fetch_kline_pages(market_id: int, code: str, period_id: int, target_start: pd.Timestamp | None, max_pages: int) -> KlinePages:
    """仅当服务端明确返回空页时，确认该服务器的可用历史已经读完。"""
    pages = []
    offset = 0
    stop_reason = "page_limit"
    with _tdx_client() as client:
        from opentdx.const import EX_MARKET, PERIOD

        for _ in range(max_pages):
            part = client.get_kline(EX_MARKET(market_id), code, PERIOD(period_id), offset, PAGE_SIZE)
            if part is None:
                raise ConnectionError("通达信 K 线查询未收到响应")
            if not part:
                stop_reason = "provider_exhausted"
                break
            if pages and part[0]["date_time"] == pages[-1][0]["date_time"]:
                raise ValueError("通达信重复返回同一页行情，请稍后重试")
            pages.append(part)
            offset += len(part)
            # 给分页边界的夜盘还原预留前一交易日。
            if target_start is not None and pd.Timestamp(part[0]["date_time"]).normalize() <= target_start - pd.Timedelta(days=5):
                stop_reason = "requested_start"
                break
    return KlinePages([row for page in reversed(pages) for row in page], stop_reason)


def fetch_tdx_data(
    symbol: str,
    period: str = "daily",
    start_date: str | None = None,
    end_date: str | None = None,
    data_source: str = "main",
    cache_contract: bool = False,
    required_start_date: str | None = None,
    data_length: int | None = None,
    market_type: str = "futures",
) -> pd.DataFrame:
    """从通达信扩展行情读取国内期货日线/周线/分钟线，支持主连/加权/具体合约与本地缓存。"""
    if market_type != "futures":
        raise ValueError("通达信直连在本平台当前仅支持期货行情")
    if period not in PERIODS:
        raise ValueError("通达信支持周线、日线及 1/5/15/30/60 分钟线")

    market_id, code, resolved_symbol = tdx_symbol(symbol, data_source)
    source_period = "daily" if period == "weekly" else period
    cached = cache_contract and is_contract(symbol, data_source=data_source)
    if data_length is not None and (not isinstance(data_length, int) or data_length < 1):
        raise ValueError("通达信 K 线数量须为正整数")

    def load() -> pd.DataFrame:
        now = pd.Timestamp.now(tz="Asia/Shanghai").tz_localize(None)
        requested = [beijing_index([date])[0].normalize() for date in (start_date, required_start_date) if date]
        target_ts = min(requested, default=None)
        if data_length is not None and not cached and target_ts is None and not end_date:
            # Include incomplete/ambiguous edge bars before clipping completed output.
            count = (data_length + 1) * 5 if period == "weekly" else data_length + 2
            max_pages = min(DEFAULT_MAX_PAGES, math.ceil(count / PAGE_SIZE))
        elif target_ts is None and not end_date:
            max_pages = 3 if source_period == "daily" else 15
        else:
            max_pages = DEFAULT_MAX_PAGES
        pages = _fetch_kline_pages(market_id, code, PERIODS[source_period], target_ts, max_pages)
        if not pages.rows:
            raise ValueError(f"通达信未返回 {resolved_symbol} 的行情数据")
        if source_period == "daily":
            df = _normalize_daily_rows(pages.rows, now)
        else:
            df = _normalize_minute_rows(pages.rows, source_period, now, symbol=symbol)
        if df.empty:
            raise ValueError(f"通达信没有 {resolved_symbol} 的已完成 K 线")
        df = _validate_ohlc(df, price_decimals=_price_decimals_for_symbol(symbol))
        df.attrs["data_info"] = {
            "provider": "tdx",
            "provider_name": "通达信直连",
            "resolved_symbol": resolved_symbol,
            "history_complete": pages.stop_reason == "provider_exhausted",
            "pagination_stop": pages.stop_reason,
        }
        return df

    if cached:
        df = MarketCache().candles(
            "tdx",
            symbol,
            source_period,
            load,
            start_date=start_date,
            end_date=end_date,
            required_start_date=required_start_date or start_date,
            full_series=period == "weekly",
        )
    else:
        df = load()

    cache_info = df.attrs.get("data_info", {}).copy()
    if period == "weekly":
        df = completed_weekly_bars(df)
    if start_date:
        df = df.loc[df.index >= beijing_index([start_date])[0]]
    if end_date:
        df = df.loc[df.index < beijing_index([end_date])[0] + pd.Timedelta(days=1)]
    if data_length is not None and len(df) > data_length:
        df = df.iloc[-data_length:]
        cache_info["history_complete"] = False
    if df.empty:
        raise ValueError(f"通达信没有 {resolved_symbol} 在所选日期的已完成行情")

    cache_info.update(
        provider="tdx",
        provider_name="通达信直连",
        symbol=symbol,
        resolved_symbol=resolved_symbol,
        data_source=data_source,
        period=period,
        timezone="Asia/Shanghai",
        bars=len(df),
        start=str(df.index.min()),
        end=str(df.index.max()),
    )
    df.attrs["data_info"] = cache_info
    return df


def _quote_date(row: dict) -> str | None:
    value = row.get("date")
    # opentdx uses 1900-01-01 for rows without a valid source date.
    return value.isoformat() if isinstance(value, date) and value.year > 1900 else None


def _quote_interest(row: dict) -> int | None:
    value = row.get("hold_position")
    return int(value) if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0 else None


def fetch_tdx_quote(symbol: str, data_source: str = "main") -> dict:
    """查询通达信最新报价与持仓量，保留行情日期及查询时间。"""

    market_id, code, resolved_symbol = tdx_symbol(symbol, data_source)
    with _tdx_client() as client:
        from opentdx.const import EX_MARKET

        quotes = client.get_quotes(EX_MARKET(market_id), code)
        if quotes is None:
            raise ConnectionError("通达信报价查询未收到响应")
    if quotes:
        q = quotes[0]
        price = q.get("price") or q.get("close")
        if isinstance(price, (int, float)) and math.isfinite(price) and price > 0:
            return {
                "symbol": symbol,
                "resolved_symbol": resolved_symbol,
                "price": round(price, _price_decimals_for_symbol(symbol)),
                "open_interest": _quote_interest(q),
                "date": _quote_date(q),
                "queried_at": pd.Timestamp.now(tz="Asia/Shanghai").isoformat(timespec="seconds"),
                "quote_kind": "latest_quote",
            }
    df = fetch_tdx_data(symbol, period="daily", data_source=data_source, data_length=5)
    return {
        "symbol": symbol,
        "resolved_symbol": resolved_symbol,
        "price": float(df.Close.iloc[-1]),
        "open_interest": int(df.OpenInterest.iloc[-1]),
        "date": str(df.index[-1].date()),
        "queried_at": pd.Timestamp.now(tz="Asia/Shanghai").isoformat(timespec="seconds"),
        "quote_kind": "daily_close",
    }


def fetch_tdx_contracts(symbol: str) -> list[dict]:
    """列出指定品种在通达信扩展市场中可查的活跃具体合约。"""
    match = re.fullmatch(r"([A-Za-z]+)0", symbol.strip())
    if not match:
        raise ValueError("请选择一个期货品种后查询具体合约")
    product = match.group(1).upper()
    exchange, market_id = _resolve_exchange(product)
    instruments = {}
    with _tdx_client() as client:
        from opentdx.const import EX_MARKET

        for offset in range(0, 560, 80):
            part = client.get_quotes_list(EX_MARKET(market_id), offset, 80)
            if part is None:
                raise ConnectionError("通达信合约列表查询未收到响应")
            for item in part:
                code = str(item.get("code") or "").upper()
                if re.fullmatch(rf"{product}\d{{3,4}}", code):
                    instruments[f"{exchange}.{code}"] = item
            if len(part) < 80:
                break
    choices = contract_choices(f"{product}0", instruments)
    for item in choices:
        quote = instruments[item["resolved_symbol"]]
        item.update(open_interest=_quote_interest(quote), quote_date=_quote_date(quote))
    return choices
