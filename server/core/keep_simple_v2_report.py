"""Expose the Keep Simple v2.0 replay in the A-grade report's chart and trade views."""
from __future__ import annotations

import math
import re

import pandas as pd

from .data_loader import fetch_data
from .gm_provider import gm_symbol
from .keep_simple_v2 import TAKE_HALF_R, apply_weights, daily_indicators, metrics, prepare, replay
from .synthetic_hour import BONDS, FINANCIAL
from .tdx_provider import tdx_symbol
from .tq_provider import tq_symbol

CHECK_LABELS = {
    "c1": "日线 DKX 同向",
    "c2": "日线与 60m MA20/55 同向",
    "c3": "加权总持仓未减仓",
    "c4": "60m 拒绝或近期交叉",
    "c5": "未悬空且未逆撞日线 MA144",
    "c6": "回测环境分",
}
MARKET_FIELDS = {
    "Open": "open", "High": "high", "Low": "low", "Close": "close", "OpenInterest": "close_oi",
}


def fmt_time(ts):
    return ts.strftime("%Y-%m-%d %H:%M")


def chart_candles(frame):
    return frame[["open", "close", "low", "high"]].to_numpy().tolist()


def chart_indicator(frame, column):
    return [float(value) if math.isfinite(value) else None for value in frame[column]]


def load_weighted_bars(symbol, product, provider, start, end):
    selection = {
        "symbol": symbol, "end_date": end.strftime("%Y-%m-%d"),
        "data_source": "weighted", "data_provider": provider, "market_type": "futures",
    }
    if provider == "tqsdk":
        daily = fetch_data(**selection, period="daily", data_length=600)
        quarter = fetch_data(**selection, period="15", data_length=10_000)
    else:
        required = start.strftime("%Y-%m-%d")
        daily = fetch_data(**selection, period="daily", required_start_date=required,
                           start_date=(start - pd.Timedelta(days=550)).strftime("%Y-%m-%d"))
        quarter = fetch_data(**selection, period="15", required_start_date=required,
                             start_date=(start - pd.Timedelta(days=90)).strftime("%Y-%m-%d"))
    if daily is None or quarter is None or daily.empty or quarter.empty:
        raise ValueError(f"{product} 缺少加权日线或 15 分钟行情")
    if not all(field in frame for frame in (daily, quarter) for field in MARKET_FIELDS):
        raise ValueError(f"{product} 的加权行情缺少开高低收或总持仓字段")
    return tuple(frame.rename(columns=MARKET_FIELDS) for frame in (daily, quarter))


def trade_report(raw, index, identifier, cooling_enabled):
    side, risk = raw["direction"], raw["risk"]
    remaining = raw["remaining_weight"]
    grade, entry = raw["grade"], raw["entry"]
    closed_reason = raw["reason"]
    trade = {
        "id": identifier,
        "direction": "LONG" if side == 1 else "SHORT",
        "grade": grade, "score": raw["score"],
        "checks": {key: bit == "1" for key, bit in zip(CHECK_LABELS, raw["score_bits"])},
        "trigger": raw["trigger"],
        "entry_time": fmt_time(raw["entry_time"]), "entry_bar_index": int(index.get_loc(raw["entry_time"])),
        "exit_time": fmt_time(raw["exit_time"]), "exit_bar_index": int(index.get_loc(raw["exit_time"])),
        "entry_price": entry, "exit_price": raw["exit"], "init_stop": raw["initial_sl"],
        "be_price": entry + side * risk, "partial_price": entry + side * risk * TAKE_HALF_R[grade],
        "risk_pts": risk, "daily_date": raw["daily_date"].date().isoformat(),
        "weighted_oi_pct": raw["w_oi_pct"], "max_r": raw["max_r"],
        "r_mult": raw["pnl_r"], "pnl_pts": raw["pnl_points"], "remaining_fraction": remaining,
        "position_weight": raw["cool_weight"] if cooling_enabled else raw["base_weight"],
        "weighted_r": raw["cooled_r"] if cooling_enabled else raw["weighted_r"],
        "reason": "OPEN" if closed_reason == "OPEN_MARK" else closed_reason,
    }
    if closed_reason == "STOP" and raw["be_time"] is not None:
        trade["reason"] = "PARTIAL+BE" if raw["partial_time"] is not None else "BE"
    if trade["reason"] == "OPEN":
        partial_r = raw["realized_r"]
        trade["valuation"] = {
            "remaining_fraction": remaining,
            "partial_realized": {"r": partial_r, "points": partial_r * risk},
            "remaining_unrealized": {"r": raw["pnl_r"] - partial_r,
                                     "points": (raw["pnl_r"] - partial_r) * risk},
            "marked_total": {"r": raw["pnl_r"], "points": raw["pnl_points"]},
        }
    return trade


def run_keep_simple_v2_backtest(symbol, start_date=None, end_date=None, data_provider="tqsdk", cooling_enabled=False):
    match = re.fullmatch(r"([A-Z]+)(?:0|99)", symbol.strip().upper())
    if match is None or match[1] in FINANCIAL | BONDS:
        raise ValueError("Keep Simple v2.0 需要商品期货品种加权指数，例如 JM0 或 JM99")
    product = match[1]
    if data_provider == "tqsdk":
        provider_symbol = tq_symbol(product + "0", "weighted")
    elif data_provider == "gm":
        provider_symbol = gm_symbol(product + "0", "weighted", "futures")
    elif data_provider == "tdx":
        provider_symbol = tdx_symbol(product + "0", "weighted")[2]
    else:
        raise ValueError("请选择可提供加权总持仓的行情源")
    now = pd.Timestamp.now(tz="Asia/Shanghai").tz_localize(None)
    start = pd.Timestamp(start_date).normalize() if start_date else now.normalize().replace(month=1, day=1)
    end = min(pd.Timestamp(end_date).normalize(), now.normalize()) if end_date else now.normalize()
    if start > end:
        raise ValueError("开始日期必须不晚于结束日期")
    cutoff = min(now, end + pd.Timedelta(days=1, nanoseconds=-1))
    daily, quarter = load_weighted_bars(product + "0", product, data_provider, start, end)
    hourly, market = prepare(daily, quarter, product, start, cutoff)
    closed, mark = replay(hourly)
    cooling = apply_weights(closed, mark, cooling_enabled=cooling_enabled)
    summary = metrics(closed, mark)
    summary["active_weighted_r"] = summary["cooled_weighted_r"] if cooling_enabled else summary["weighted_r"]
    summary["active_weighted_max_dd_r"] = (
        summary["cooled_weighted_max_dd_r"] if cooling_enabled else summary["weighted_max_dd_r"]
    )
    raw_trades = closed + ([mark] if mark is not None else [])
    ledger = [trade_report(raw, hourly.index, i, cooling_enabled) for i, raw in enumerate(raw_trades, 1)]
    for trade, raw in zip(ledger, raw_trades):
        trade["weighted_ma144"] = float(hourly.loc[raw["entry_time"], "daily_ma144"])

    curve = []
    cumulative = weighted = cooled = 0.0
    for i, trade in enumerate(closed, 1):
        cumulative += trade["pnl_r"]
        weighted += trade["weighted_r"]
        cooled += trade["cooled_r"]
        curve.append({"id": i, "date": fmt_time(trade["exit_time"]), "score": trade["score"],
                      "r_mult": trade["pnl_r"], "cum_r": cumulative,
                      "weighted_cum_r": weighted, "cooled_cum_r": cooled})

    daily = daily.loc[daily.index + pd.Timedelta(hours=15) <= cutoff].sort_index()
    chart_daily = daily_indicators(daily)
    chart_daily["ma20"] = chart_daily.close.rolling(20).mean()
    chart_daily["ma55"] = chart_daily.close.rolling(55).mean()
    chart_daily = chart_daily.iloc[max(0, daily.index.searchsorted(start) - 30):]
    report_symbol = product + "99"
    return {
        "symbol": report_symbol,
        "params": {"start_date": start.date().isoformat(), "end_date": end.date().isoformat(),
                   "data_provider": data_provider, "cooling_enabled": cooling_enabled},
        "data_info": {**market, "provider_symbol": provider_symbol, "first_bar": fmt_time(market["first_bar"]),
                      "last_bar": fmt_time(market["last_bar"])},
        "check_labels": CHECK_LABELS,
        "summary": summary, "cooling": cooling if cooling_enabled else None,
        "trades": ledger, "equity_curve": curve,
        "kline": {
            "dates": hourly.index.strftime("%Y-%m-%d %H:%M").tolist(),
            "trading_dates": hourly.trade_day.dt.strftime("%Y-%m-%d").tolist(),
            "values": chart_candles(hourly),
            **{field: chart_indicator(hourly, field) for field in ("ma20", "ma55", "dif", "dea", "hist")},
        },
        "daily_kline": {
            "dates": chart_daily.index.strftime("%Y-%m-%d").tolist(), "values": chart_candles(chart_daily),
            **{field: chart_indicator(chart_daily, field) for field in ("ma20", "ma55", "ma144", "dkx", "madkx")},
        },
    }
