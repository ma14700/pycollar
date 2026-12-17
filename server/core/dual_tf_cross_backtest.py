"""Configurable 60m-trend + 15m-trigger golden/death cross statistics and backtest on weighted futures."""
from __future__ import annotations

import math
import re
from typing import Literal

import numpy as np
import pandas as pd

from .bar_clock import beijing_index, trading_days
from .constants import FUTURES_MULTIPLIERS, FUTURES_NAMES
from .data_loader import fetch_data
from .gm_provider import gm_symbol
from .keep_simple_rules import session_close
from .keep_simple_v2 import MARKET_COLUMNS, aggregate_trading_hours, validate_market
from .synthetic_hour import BONDS, COMMODITY_DAY, FINANCIAL
from .tdx_provider import tdx_symbol
from .tq_provider import tq_symbol

MARKET_FIELDS = {
    "Open": "open",
    "High": "high",
    "Low": "low",
    "Close": "close",
    "OpenInterest": "close_oi",
}
QUARTER = pd.Timedelta(minutes=15)
ENTRY_TAIL = pd.Timedelta(minutes=30)
MAX_LOTS = 1000


def _fmt_time(ts: pd.Timestamp) -> str:
    return ts.strftime("%Y-%m-%d %H:%M")


def _clean_series(series: pd.Series) -> list[float | None]:
    return [round(float(v), 4) if math.isfinite(v) else None for v in series]


def _chart_candles(frame: pd.DataFrame, ends: pd.DatetimeIndex) -> dict:
    return {
        "dates": ends.strftime("%Y-%m-%d %H:%M").tolist(),
        "values": frame[["open", "close", "low", "high"]].round(4).to_numpy().tolist(),
        **{key: _clean_series(frame[key]) for key in ("ma_fast", "ma_slow", "ma_trend", "dif", "dea", "hist")},
    }


def _max_drawdown(values: list[float]) -> float:
    if not values:
        return 0.0
    equity = np.cumsum([0.0, *values])
    return float(np.max(np.maximum.accumulate(equity) - equity))


def _add_indicators(df: pd.DataFrame, fast_ma: int, slow_ma: int, trend_ma: int) -> pd.DataFrame:
    out = df.copy()
    out["ma_fast"] = out["close"].rolling(fast_ma).mean()
    out["ma_slow"] = out["close"].rolling(slow_ma).mean()
    out["ma_trend"] = out["close"].rolling(trend_ma).mean()
    ema12 = out["close"].ewm(span=12, adjust=False).mean()
    ema26 = out["close"].ewm(span=26, adjust=False).mean()
    out["dif"] = ema12 - ema26
    out["dea"] = out["dif"].ewm(span=9, adjust=False).mean()
    out["hist"] = 2.0 * (out["dif"] - out["dea"])
    out["avg20_rng"] = (out["high"] - out["low"]).rolling(20).mean()
    diff = out["ma_fast"] - out["ma_slow"]
    # A tie retains the previous direction and cannot produce another same-side cross.
    side = np.sign(diff.where(diff.abs() > 1e-9)).ffill().fillna(0).astype(np.int8)
    previous_side = side.shift().fillna(0)
    out["trend_side"] = side
    out["golden_cross"] = (previous_side < 0) & (side > 0)
    out["death_cross"] = (previous_side > 0) & (side < 0)
    return out


def _align_trend(hourly: pd.DataFrame, quarter_ends: pd.DatetimeIndex):
    positions = hourly.index.searchsorted(quarter_ends, side="right") - 1
    available = positions >= 0
    rows = hourly.iloc[positions.clip(min=0)]
    side = np.where(available, rows["trend_side"], 0)
    smooth = (side * rows["hist"].to_numpy() > 0) | (side * rows["dif"].to_numpy() > 0)
    return side, smooth


def _validate_coverage(daily, quarter, hourly, start, cutoff, slow_ma, product):
    days = daily.index[(daily.index >= start) & (daily.index + pd.Timedelta(hours=15) <= cutoff)]
    expected_ends = pd.DatetimeIndex([
        day + pd.Timedelta(hours=int(end[:2]), minutes=int(end[3:]))
        for day in days for _, end, _ in COMMODITY_DAY
    ])
    missing = expected_ends.difference(hourly.index)
    if len(missing):
        raise ValueError(f"{product} 缺少日盘 60m 行情 {missing[0]}，请缩短日期范围或切换行情源")
    night_bars = quarter.index[(quarter.index >= start) & ((quarter.index.hour >= 21) | (quarter.index.hour < 4))]
    night_dates = (night_bars - pd.Timedelta(hours=4)).normalize().unique()
    for night in night_dates:
        opening = night + pd.Timedelta(hours=21)
        closing = session_close(opening, product)
        if closing <= cutoff and closing not in hourly.index:
            raise ValueError(f"{product} 缺少夜盘收盘行情 {closing}，无法核实日内清仓")
    if (hourly.index <= start).sum() < slow_ma or (quarter.index < start).sum() < max(slow_ma, 20):
        raise ValueError(f"{product} 回测开始前的行情预热不足，请推迟开始日期或切换行情源")


def _load_weighted_15m(
    symbol: str,
    product: str,
    provider: str,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    selection = {
        "symbol": symbol,
        "end_date": end.strftime("%Y-%m-%d"),
        "data_source": "weighted",
        "data_provider": provider,
        "market_type": "futures",
    }
    if provider == "tqsdk":
        daily = fetch_data(**selection, period="daily", data_length=600)
        quarter = fetch_data(**selection, period="15", data_length=10_000)
    else:
        required = start.strftime("%Y-%m-%d")
        daily = fetch_data(
            **selection,
            period="daily",
            required_start_date=required,
            start_date=(start - pd.Timedelta(days=360)).strftime("%Y-%m-%d"),
        )
        quarter = fetch_data(
            **selection,
            period="15",
            required_start_date=required,
            start_date=(start - pd.Timedelta(days=120)).strftime("%Y-%m-%d"),
        )
    if daily is None or quarter is None or daily.empty or quarter.empty:
        raise ValueError(f"{product} 缺少加权日线或 15 分钟行情")
    if not all(field in frame for frame in (daily, quarter) for field in list(MARKET_FIELDS)[:4]):
        raise ValueError(f"{product} 的加权行情缺少开高低收字段")
    return tuple(
        frame.rename(columns=MARKET_FIELDS).reindex(columns=MARKET_COLUMNS, fill_value=0)
        for frame in (daily, quarter)
    )


def _backtest_pure_cross(df: pd.DataFrame, label: str, multiplier: float, lots: int, initial_cash: float) -> dict:
    """Always-in reversal on MA fast/slow golden & death crosses."""
    trades: list[dict] = []
    pos: tuple[int, float] | None = None
    cross_rows = df.loc[df["golden_cross"] | df["death_cross"], ["golden_cross", "close"]]
    for row in cross_rows.itertuples(index=False):
        if pos is not None:
            pts = pos[0] * (row.close - pos[1])
            trades.append({"side": pos[0], "pts": pts})
        pos = (1 if row.golden_cross else -1, row.close)

    open_pts = pos[0] * (float(df["close"].iloc[-1]) - pos[1]) if pos is not None else 0.0
    pts_list = [t["pts"] for t in trades]
    wins = [p for p in pts_list if p > 1e-9]
    losses = [p for p in pts_list if p < -1e-9]
    longs = [t["pts"] for t in trades if t["side"] == 1]
    shorts = [t["pts"] for t in trades if t["side"] == -1]
    net_pts = float(math.fsum(pts_list))
    net_rmb = net_pts * multiplier * lots
    dd_pts = _max_drawdown(pts_list)
    dd_rmb = dd_pts * multiplier * lots
    pf = round(math.fsum(wins) / -math.fsum(losses), 2) if losses else None
    return {
        "key": label,
        "label": label,
        "trades": len(trades),
        "wins": len(wins),
        "bes": len(trades) - len(wins) - len(losses),
        "losses": len(losses),
        "win_rate_pct": round(100.0 * len(wins) / len(trades), 1) if trades else 0.0,
        "non_loss_pct": round(100.0 * (len(trades) - len(losses)) / len(trades), 1) if trades else 0.0,
        "pf": pf,
        "net_r": None,
        "net_pts": round(net_pts, 1),
        "net_rmb": round(net_rmb, 2),
        "roi_pct": round(100.0 * net_rmb / initial_cash, 1) if initial_cash > 0 else 0.0,
        "max_dd_rmb": round(dd_rmb, 2),
        "max_dd_pct": round(100.0 * dd_rmb / initial_cash, 1) if initial_cash > 0 else 0.0,
        "long_count": len(longs),
        "long_pts": round(math.fsum(longs), 1),
        "short_count": len(shorts),
        "short_pts": round(math.fsum(shorts), 1),
        "open_unrealized_pts": round(open_pts, 1),
    }


def _exit_on_quarter(position, bar, bar_end, session_end, intraday, be_r, rr_target):
    side = position["side"]
    entry = position["entry"]
    risk = position["risk"]
    stop = position["stop"]
    target = entry + side * rr_target * risk
    reason = "BE" if position["be"] else "SL"
    target_reason = f"TP_{rr_target:g}R"
    if side * (bar.open - stop) <= 0:
        gap_reason = "BE_GAP" if position["be"] and bar.open != stop else reason
        return bar.open, bar.Index, gap_reason
    if intraday and side * (bar.open - target) >= 0:
        return target, bar.Index, target_reason

    if not position["be"] and be_r > 0 and side * (bar.open - entry) >= be_r * risk:
        stop = position["stop"] = entry
        position["be"] = True
        reason = "BE"

    adverse = bar.low if side == 1 else bar.high
    favorable = bar.high if side == 1 else bar.low
    # With unknown intrabar ordering, an already active stop takes precedence.
    if side * (adverse - stop) <= 0:
        return stop, bar_end, reason
    if intraday and side * (favorable - target) >= 0:
        return target, bar_end, target_reason
    if not position["be"] and be_r > 0 and side * (favorable - entry) >= be_r * risk:
        position["stop"] = entry
        position["be"] = True
        # The close is observed after the excursion that armed the stop.
        if side * (bar.close - entry) <= 0:
            return entry, bar_end, "BE"
    if intraday and bar_end == session_end:
        return bar.close, bar_end, "EOD_FLAT"
    if not intraday and bar.h60_side == -side:
        return bar.close, bar_end, "H60_FLIP"
    return None


def _trade_entry(position, trade_id, lots):
    return {
        "id": trade_id,
        "direction": "LONG" if position["side"] == 1 else "SHORT",
        "trigger": position["trigger"],
        "entry_time": _fmt_time(position["entry_ts"]),
        "entry_price": round(position["entry"], 4),
        "stop_price": round(position["init_stop"], 4),
        "risk_pts": round(position["risk"], 4),
        "lots": lots,
        "entry_h60_idx": position["entry_h60_idx"],
        "entry_m15_idx": position["entry_m15_idx"],
    }


def _simulate_closed_loop(
    m15_df: pd.DataFrame,
    h60_index: pd.DatetimeIndex,
    *,
    product: str,
    exit_mode: Literal["intraday", "swing_60m"],
    multiplier: float,
    initial_cash: float,
    lots: int,
    auto_size: bool,
    risk_pct: float,
    stop_loss_pts: float,
    be_r: float,
    rr_target: float,
    require_60m_macd: bool,
    require_15m_macd: bool,
    include_pullback: bool,
    max_dist_ma20_mult: float,
    cooldown_bars: int,
    max_entries_per_day: int,
    daily_loss_limit_pct: float,
    avoid_tail_minutes: bool,
) -> tuple[dict, list[dict], list[dict], dict | None]:
    trades: list[dict] = []
    pos: dict | None = None
    last_entry_i = -999
    entries_today: dict = {}
    daily_loss_rmb: dict = {}
    daily_loss_cap = initial_cash * (daily_loss_limit_pct / 100.0)
    intraday = exit_mode == "intraday"
    risk = stop_loss_pts
    budget = initial_cash * (risk_pct / 100.0)
    trade_lots = math.floor(min(MAX_LOTS, budget / (risk * multiplier))) if auto_size else lots
    # Plot against the containing candle, independently of the completed trend bar.
    chart_indices = h60_index.searchsorted(m15_df.index, side="right")

    for i, (r, chart_idx) in enumerate(zip(m15_df.itertuples(), chart_indices, strict=True)):
        ts = r.Index
        bar_end = ts + QUARTER
        tday = r.trade_day
        session_end = session_close(ts, product) if intraday else None
        chart_bar = int(chart_idx) if chart_idx < len(h60_index) else None

        if pos is not None:
            fill = _exit_on_quarter(pos, r, bar_end, session_end, intraday, be_r, rr_target)
            if fill is not None:
                exit_price, exit_time, reason = fill
                side = pos["side"]
                pts = side * (exit_price - pos["entry"])
                pnl_rmb = round(pts * multiplier * trade_lots, 2)
                trades.append({
                    **_trade_entry(pos, len(trades) + 1, trade_lots),
                    "exit_time": _fmt_time(exit_time),
                    "exit_price": round(exit_price, 4),
                    "pts": round(pts, 4),
                    "r": round(pts / risk, 4),
                    "pnl_rmb": pnl_rmb,
                    "reason": reason,
                    "exit_h60_idx": chart_bar,
                    "exit_m15_idx": i,
                })
                if pnl_rmb < 0:
                    daily_loss_rmb[tday] = daily_loss_rmb.get(tday, 0.0) - pnl_rmb
                pos = None
            continue

        # Entry gates
        if trade_lots < 1 or i - last_entry_i < cooldown_bars:
            continue
        if entries_today.get(tday, 0) >= max_entries_per_day:
            continue
        if daily_loss_cap > 0 and daily_loss_rmb.get(tday, 0.0) >= daily_loss_cap:
            continue
        if session_end is not None and (bar_end >= session_end or (
            avoid_tail_minutes and session_end - bar_end <= ENTRY_TAIL
        )):
            continue
        if pd.isna(r.avg20_rng) or r.avg20_rng <= 0 or pd.isna(r.ma_fast) or pd.isna(r.ma_slow):
            continue
        if require_60m_macd and not r.h60_smooth:
            continue

        side = int(r.h60_side)
        if side == 0:
            continue

        cross_trig = (side == 1 and bool(r.golden_cross)) or (side == -1 and bool(r.death_cross))
        macd15_ok = (not require_15m_macd) or (side * r.hist > 0)
        not_chased = abs(r.close - r.ma_fast) <= max_dist_ma20_mult * r.avg20_rng

        pb_trig = False
        if include_pullback:
            candle_rng = max(0.001, r.high - r.low)
            lw = min(r.open, r.close) - r.low
            uw = r.high - max(r.open, r.close)
            has_trend = not pd.isna(r.ma_trend)
            if side == 1:
                pb_trig = (
                    (r.ma_fast > r.ma_slow)
                    and (
                        (r.low <= r.ma_fast + 0.3 * r.avg20_rng and r.close > r.ma_fast)
                        or (has_trend and r.low <= r.ma_trend + 0.3 * r.avg20_rng and r.close > r.ma_trend)
                    )
                    and (r.close > r.open and lw >= 0.25 * candle_rng)
                )
            else:
                pb_trig = (
                    (r.ma_fast < r.ma_slow)
                    and (
                        (r.high >= r.ma_fast - 0.3 * r.avg20_rng and r.close < r.ma_fast)
                        or (has_trend and r.high >= r.ma_trend - 0.3 * r.avg20_rng and r.close < r.ma_trend)
                    )
                    and (r.close < r.open and uw >= 0.25 * candle_rng)
                )

        if not ((cross_trig or pb_trig) and macd15_ok and not_chased):
            continue

        entry_px = float(r.close)
        init_stop = entry_px - side * risk
        trig_name = "15m交叉起爆" if cross_trig else "15m回踩起爆"
        pos = {
            "side": side,
            "entry_ts": bar_end,
            "entry": entry_px,
            "init_stop": init_stop,
            "stop": init_stop,
            "risk": risk,
            "be": False,
            "trigger": trig_name,
            "entry_h60_idx": chart_bar,
            "entry_m15_idx": i,
        }
        last_entry_i = i
        entries_today[tday] = entries_today.get(tday, 0) + 1

    open_unrealized_pts = 0.0
    open_unrealized_rmb = 0.0
    open_trade = None
    if pos is not None:
        last_close = float(m15_df["close"].iloc[-1])
        open_points = pos["side"] * (last_close - pos["entry"])
        open_unrealized_pts = round(open_points, 4)
        open_unrealized_rmb = round(open_points * multiplier * trade_lots, 2)
        open_trade = {
            **_trade_entry(pos, len(trades) + 1, trade_lots),
            "pts": open_unrealized_pts,
            "r": round(open_points / risk, 4),
            "pnl_rmb": open_unrealized_rmb,
            "reason": "OPEN",
        }

    rmb_list = [t["pnl_rmb"] for t in trades]
    pts_list = [t["pts"] for t in trades]
    r_list = [t["r"] for t in trades]
    wins = [x for x in rmb_list if x > 1e-6]
    losses = [x for x in rmb_list if x < -1e-6]
    bes = len(rmb_list) - len(wins) - len(losses)
    net_rmb = float(math.fsum(rmb_list))
    dd_rmb = _max_drawdown(rmb_list)
    pf = round(math.fsum(wins) / -math.fsum(losses), 2) if losses else None

    equity_curve = []
    cum_r = 0.0
    cum_rmb = 0.0
    for t in trades:
        cum_r += t["r"]
        cum_rmb += t["pnl_rmb"]
        equity_curve.append({
            "id": t["id"],
            "date": t["exit_time"],
            "r": t["r"],
            "cum_r": round(cum_r, 2),
            "pnl_rmb": t["pnl_rmb"],
            "cum_rmb": round(cum_rmb, 2),
            "equity": round(initial_cash + cum_rmb, 2),
        })

    label_text = "标签 A · 日内脉冲" if exit_mode == "intraday" else "标签 B · 共振趋势"
    summary = {
        "key": exit_mode,
        "label": label_text,
        "trades": len(trades),
        "wins": len(wins),
        "bes": bes,
        "losses": len(losses),
        "win_rate_pct": round(100.0 * len(wins) / len(trades), 1) if trades else 0.0,
        "non_loss_pct": round(100.0 * (len(wins) + bes) / len(trades), 1) if trades else 0.0,
        "pf": pf,
        "net_r": round(math.fsum(r_list), 2),
        "net_pts": round(math.fsum(pts_list), 1),
        "net_rmb": round(net_rmb, 2),
        "roi_pct": round(100.0 * net_rmb / initial_cash, 1) if initial_cash > 0 else 0.0,
        "final_equity": round(initial_cash + net_rmb, 2),
        "max_dd_rmb": round(dd_rmb, 2),
        "max_dd_pct": round(100.0 * dd_rmb / initial_cash, 1) if initial_cash > 0 else 0.0,
        "open_unrealized_pts": open_unrealized_pts,
        "open_unrealized_rmb": open_unrealized_rmb,
        "open_lots": trade_lots if pos is not None else 0,
    }
    return summary, trades, equity_curve, open_trade


def run_dual_tf_cross_backtest(
    *,
    symbol: str = "JM0",
    start_date: str | None = None,
    end_date: str | None = None,
    data_provider: Literal["tdx", "tqsdk", "gm"] = "tdx",
    fast_ma: int = 20,
    slow_ma: int = 55,
    trend_ma: int = 144,
    exit_mode: Literal["intraday", "swing_60m"] = "swing_60m",
    initial_cash: float = 50000.0,
    lots: int = 1,
    auto_size: bool = False,
    risk_pct: float = 1.2,
    stop_loss_pts: float = 10.0,
    be_r: float = 1.0,
    rr_target: float = 2.5,
    require_60m_macd: bool = True,
    require_15m_macd: bool = True,
    include_pullback: bool = False,
    max_dist_ma20_mult: float = 1.5,
    cooldown_bars: int = 2,
    max_entries_per_day: int = 2,
    daily_loss_limit_pct: float = 3.0,
    avoid_tail_minutes: bool = True,
) -> dict:
    match = re.fullmatch(r"([A-Za-z]+)(?:0|99)", symbol.strip().upper())
    if match is None or match[1] in FINANCIAL | BONDS or match[1] not in FUTURES_MULTIPLIERS:
        raise ValueError("请输入商品期货加权代码，例如 JM0、FU0、MA0、SA0、SH0")
    if fast_ma >= slow_ma:
        raise ValueError("快均线周期必须小于慢均线周期")

    product = match[1]
    if data_provider == "tqsdk":
        provider_symbol = tq_symbol(product + "0", "weighted")
    elif data_provider == "gm":
        provider_symbol = gm_symbol(product + "0", "weighted", "futures")
    elif data_provider == "tdx":
        provider_symbol = tdx_symbol(product + "0", "weighted")[2]
    else:
        raise ValueError("请选择支持加权指数的行情源")

    now = pd.Timestamp.now(tz="Asia/Shanghai").tz_localize(None)
    start = pd.Timestamp(start_date).normalize() if start_date else now.normalize().replace(month=1, day=1)
    end = min(pd.Timestamp(end_date).normalize(), now.normalize()) if end_date else now.normalize()
    if start > end:
        raise ValueError("开始日期必须不晚于结束日期")
    cutoff = min(now, end + pd.Timedelta(days=1))

    daily, quarter = _load_weighted_15m(product + "0", product, data_provider, start, end)
    daily.index = beijing_index(daily.index).normalize()
    quarter.index = beijing_index(quarter.index)
    daily = validate_market(daily, f"{product} 日线", require_oi=False)
    quarter = validate_market(quarter, f"{product} 15m", require_oi=False)
    quarter = quarter.loc[quarter.index + QUARTER <= cutoff]
    if quarter.empty:
        raise ValueError(f"{product} 区间内无已完成 15m K 线")
    h60_all = aggregate_trading_hours(quarter, product, cutoff)
    if h60_all.empty:
        raise ValueError(f"{product} 区间内无完整 60m K 线")
    _validate_coverage(daily, quarter, h60_all, start, cutoff, slow_ma, product)

    h60_ind = _add_indicators(h60_all, fast_ma, slow_ma, trend_ma)
    m15_ind = _add_indicators(quarter, fast_ma, slow_ma, trend_ma)

    h60_win = h60_ind.loc[h60_ind.index > start]
    m15_win = m15_ind.loc[m15_ind.index >= start].copy()
    if h60_win.empty or m15_win.empty:
        raise ValueError(f"{product} 在 {start.date()} ~ {end.date()} 内无有效行情")

    # Zero-lookahead alignment: map latest completed 60m bar (bar_end <= 15m bar_end) onto each 15m bar
    m15_win["h60_side"], m15_win["h60_smooth"] = _align_trend(h60_ind, m15_win.index + QUARTER)
    day_session = quarter.index[(quarter.index.hour >= 9) & (quarter.index.hour < 15)]
    m15_win["trade_day"] = trading_days(m15_win.index, daily.index.union(day_session.normalize()))

    # Cross counts
    c60_gold = int(h60_win["golden_cross"].sum())
    c60_dead = int(h60_win["death_cross"].sum())
    c15_gold = int(m15_win["golden_cross"].sum())
    c15_dead = int(m15_win["death_cross"].sum())
    c15_align_gold = int((m15_win["golden_cross"] & (m15_win["h60_side"] == 1)).sum())
    c15_align_dead = int((m15_win["death_cross"] & (m15_win["h60_side"] == -1)).sum())
    c15_smooth_gold = int((m15_win["golden_cross"] & (m15_win["h60_side"] == 1) & m15_win["h60_smooth"]).sum())
    c15_smooth_dead = int((m15_win["death_cross"] & (m15_win["h60_side"] == -1) & m15_win["h60_smooth"]).sum())

    # Monthly cross table
    m15_win["aligned_gold"] = m15_win["golden_cross"] & (m15_win["h60_side"] == 1)
    m15_win["aligned_dead"] = m15_win["death_cross"] & (m15_win["h60_side"] == -1)
    g60 = h60_win.groupby(h60_win.index.strftime("%Y-%m")).agg(
        h60_gold=("golden_cross", "sum"), h60_dead=("death_cross", "sum")
    )
    g15 = m15_win.groupby(m15_win.index.strftime("%Y-%m")).agg(
        m15_gold=("golden_cross", "sum"),
        m15_dead=("death_cross", "sum"),
        m15_aligned_gold=("aligned_gold", "sum"),
        m15_aligned_dead=("aligned_dead", "sum"),
    )
    monthly_df = g15.join(g60, how="outer").fillna(0).astype(int).sort_index()
    monthly_crosses = [
        {"month": month, **{col: int(row[col]) for col in monthly_df.columns}}
        for month, row in monthly_df.iterrows()
    ]

    # 60m cross event list
    cross_events = []
    h60_cross_rows = h60_win.loc[h60_win["golden_cross"] | h60_win["death_cross"]]
    following_close = h60_cross_rows["close"].shift(-1)
    for idx_i, (r, next_close) in enumerate(zip(h60_cross_rows.itertuples(), following_close, strict=True)):
        ts = r.Index
        is_gold = bool(r.golden_cross)
        swing_pts = (next_close - r.close) * (1 if is_gold else -1)
        cross_events.append({
            "id": idx_i + 1,
            "time": _fmt_time(ts),
            "bar_index": int(h60_win.index.get_loc(ts)),
            "type": "GOLDEN" if is_gold else "DEATH",
            "price": round(float(r.close), 2),
            "ma_fast": round(float(r.ma_fast), 2),
            "ma_slow": round(float(r.ma_slow), 2),
            "ma_trend": round(float(r.ma_trend), 2) if math.isfinite(r.ma_trend) else None,
            "hist": round(float(r.hist), 2),
            "swing_pts": round(swing_pts, 1) if math.isfinite(swing_pts) else None,
        })

    multiplier = float(FUTURES_MULTIPLIERS[product])
    bench_lots = max(1, int(lots))
    pure_15m = _backtest_pure_cross(m15_win, "纯 15m 见叉反手", multiplier, bench_lots, initial_cash)
    pure_60m = _backtest_pure_cross(h60_win, "纯 60m 见叉反手", multiplier, bench_lots, initial_cash)

    common_kwargs = dict(
        product=product,
        multiplier=multiplier,
        initial_cash=initial_cash,
        lots=lots,
        auto_size=auto_size,
        risk_pct=risk_pct,
        stop_loss_pts=stop_loss_pts,
        be_r=be_r,
        rr_target=rr_target,
        require_60m_macd=require_60m_macd,
        require_15m_macd=require_15m_macd,
        include_pullback=include_pullback,
        max_dist_ma20_mult=max_dist_ma20_mult,
        cooldown_bars=cooldown_bars,
        max_entries_per_day=max_entries_per_day,
        daily_loss_limit_pct=daily_loss_limit_pct,
        avoid_tail_minutes=avoid_tail_minutes,
    )
    intraday = _simulate_closed_loop(
        m15_win, h60_win.index, exit_mode="intraday", **common_kwargs
    )
    swing = _simulate_closed_loop(
        m15_win, h60_win.index, exit_mode="swing_60m", **common_kwargs
    )

    active_summary, active_trades, active_eq, open_trade = intraday if exit_mode == "intraday" else swing

    return {
        "symbol": product + "99",
        "product": product,
        "name": FUTURES_NAMES.get(product, product),
        "multiplier": multiplier,
        "params": {
            "symbol": product + "0",
            "start_date": start.date().isoformat(),
            "end_date": end.date().isoformat(),
            "data_provider": data_provider,
            "fast_ma": fast_ma,
            "slow_ma": slow_ma,
            "trend_ma": trend_ma,
            "exit_mode": exit_mode,
            "initial_cash": initial_cash,
            "lots": lots,
            "auto_size": auto_size,
            "risk_pct": risk_pct,
            "stop_loss_pts": stop_loss_pts,
            "be_r": be_r,
            "rr_target": rr_target,
            "require_60m_macd": require_60m_macd,
            "require_15m_macd": require_15m_macd,
            "include_pullback": include_pullback,
            "max_dist_ma20_mult": max_dist_ma20_mult,
            "cooldown_bars": cooldown_bars,
            "max_entries_per_day": max_entries_per_day,
            "daily_loss_limit_pct": daily_loss_limit_pct,
            "avoid_tail_minutes": avoid_tail_minutes,
        },
        "data_info": {
            "provider_symbol": provider_symbol,
            "first_bar": _fmt_time(m15_win.index[0]),
            "last_bar": _fmt_time(m15_win.index[-1] + QUARTER),
            "trading_days": m15_win["trade_day"].nunique(),
            "h60_bars": len(h60_win),
            "m15_bars": len(m15_win),
            "start_price": round(float(m15_win["open"].iloc[0]), 2),
            "end_price": round(float(m15_win["close"].iloc[-1]), 2),
        },
        "cross_counts": {
            "h60_golden_cross": c60_gold,
            "h60_death_cross": c60_dead,
            "h60_total": c60_gold + c60_dead,
            "m15_golden_cross": c15_gold,
            "m15_death_cross": c15_dead,
            "m15_total": c15_gold + c15_dead,
            "m15_aligned_60m_gold": c15_align_gold,
            "m15_aligned_60m_dead": c15_align_dead,
            "m15_aligned_60m_total": c15_align_gold + c15_align_dead,
            "m15_smooth_60m_gold": c15_smooth_gold,
            "m15_smooth_60m_dead": c15_smooth_dead,
            "m15_smooth_60m_total": c15_smooth_gold + c15_smooth_dead,
        },
        "monthly_crosses": monthly_crosses,
        "benchmarks": [pure_15m, pure_60m, intraday[0], swing[0]],
        "summary": active_summary,
        "trades": active_trades,
        "open_trade": open_trade,
        "equity_curve": active_eq,
        "cross_events": cross_events,
        "kline_60m": _chart_candles(h60_win, h60_win.index),
        "kline_15m": _chart_candles(m15_win, m15_win.index + QUARTER),
    }
