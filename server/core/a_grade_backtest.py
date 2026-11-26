"""No-lookahead A-Grade (6-Point Gate) swing backtest engine on Dual-Track (Contract + Weighted 99) data."""
from __future__ import annotations

import re
from datetime import timedelta
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from .constants import get_multiplier
from .data_loader import fetch_data


CHECK_LABELS = {
    "c1": "日线+加权DKX共振且无MA144挡路",
    "c2": "60m MA20/55双轨同频+MACD",
    "c3": "加权99持仓增量流入",
    "c4": "回踩MA20/MA144清晰拒绝信号",
    "c5": "初始止损与止盈空间合规",
    "c6": "盘面干净无极端跳空毛刺",
}


def _weighted_root_symbol(symbol: str) -> str:
    match = re.fullmatch(r"([A-Za-z]+)(\d+)", symbol.strip())
    if not match:
        raise ValueError(f"无效的期货合约代码: {symbol}")
    return f"{match.group(1).upper()}0"


def _add_daily_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy().sort_index()
    out["date"] = out.index.date
    out["ma20"] = out["Close"].rolling(20).mean()
    out["ma55"] = out["Close"].rolling(55).mean()
    out["ma144"] = out["Close"].rolling(144).mean()
    mid = (3.0 * out["Close"] + out["Low"] + out["Open"] + out["High"]) / 6.0
    out["dkx"] = sum((20 - lag) * mid.shift(lag) for lag in range(20)) / 210.0
    out["madkx"] = out["dkx"].rolling(10).mean()
    out["dkx_slope"] = out["dkx"].diff()
    oi = pd.to_numeric(out.get("OpenInterest", 0), errors="coerce").fillna(0.0)
    out["oi_chg_1d"] = oi.diff()
    out["oi_chg_3d"] = oi.diff(3)
    return out


def _add_60m_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy().sort_index()
    out["ma20"] = out["Close"].rolling(20).mean()
    out["ma55"] = out["Close"].rolling(55).mean()
    e12 = out["Close"].ewm(span=12, adjust=False).mean()
    e26 = out["Close"].ewm(span=26, adjust=False).mean()
    out["dif"] = e12 - e26
    out["dea"] = out["dif"].ewm(span=9, adjust=False).mean()
    out["hist"] = 2.0 * (out["dif"] - out["dea"])
    out["rng"] = out["High"] - out["Low"]
    out["avg_rng_20"] = out["rng"].rolling(20).mean()
    return out


def _infer_trade_date(ts: pd.Timestamp):
    d = ts.date()
    if ts.hour >= 20:
        d = d + timedelta(days=1)
        while d.weekday() >= 5:
            d = d + timedelta(days=1)
    elif ts.hour < 6:
        while d.weekday() >= 5:
            d = d + timedelta(days=1)
    return d


def _safe_float(val, ndigits: int = 2) -> Optional[float]:
    if val is None or pd.isna(val) or not np.isfinite(float(val)):
        return None
    return round(float(val), ndigits)


def _chart_prices(frame: pd.DataFrame) -> list[list[Optional[float]]]:
    return [
        [_safe_float(value) for value in row]
        for row in frame[["Open", "Close", "Low", "High"]].itertuples(index=False, name=None)
    ]


def _settle_trade(position, price, reason, timestamp, chart_index, multiplier, round_trip_cost):
    side = 1 if position["direction"] == "LONG" else -1
    risk = position["risk_pts"]
    gross_points = position["locked_pts"] + position["rem_weight"] * side * (price - position["entry_price"])
    net_points = gross_points - round_trip_cost / multiplier
    position.update(
        exit_time=timestamp.strftime("%Y-%m-%d %H:%M") + (" (持仓中)" if reason == "OPEN" else ""),
        exit_price=round(price, 2),
        exit_bar_index=chart_index,
        pnl_pts=round(net_points, 2),
        r_mult=round(net_points / risk, 2),
        pnl_per_lot=round(net_points * multiplier, 2),
        reason=reason,
    )


def _advance_stop(position, price, side):
    partial_price = position["partial_price"]
    if partial_price is not None and not position["partial_taken"] and side * (price - partial_price) >= 0:
        locked_pts = 0.5 * side * (partial_price - position["entry_price"])
        position.update(partial_taken=True, locked_pts=locked_pts, rem_weight=0.5)
    if not position["be_moved"] and (side * (price - position["be_price"]) >= 0 or position["partial_taken"]):
        position.update(be_moved=True, cur_stop=position["entry_price"] + side)


def _stop_reason(position):
    if position["partial_taken"]:
        return "PARTIAL+BE"
    return "BE" if position["be_moved"] else "STOP"


def _position_fill(position, bar, tp_r):
    side = 1 if position["direction"] == "LONG" else -1
    entry, risk = position["entry_price"], position["risk_pts"]
    opening = float(bar["Open"])
    adverse = float(bar["Low"] if side == 1 else bar["High"])
    favorable = float(bar["High"] if side == 1 else bar["Low"])
    target = position["target_price"]

    # The open is sequenced before both intrabar extremes. Stop gaps fill at the open.
    if side * (opening - position["cur_stop"]) <= 0:
        return opening, _stop_reason(position)
    _advance_stop(position, opening, side)
    if side * (opening - target) >= 0:
        return target, f"TP_{tp_r:g}R"
    if side * (adverse - position["cur_stop"]) <= 0:
        return position["cur_stop"], _stop_reason(position)

    # With OHLC only, movements of the stop triggered inside the bar apply from the next bar.
    _advance_stop(position, favorable, side)
    if side * (favorable - target) >= 0:
        return target, f"TP_{tp_r:g}R"
    profit_r = side * (favorable - entry) / risk
    position["max_r"] = round(max(position["max_r"], profit_r), 2)
    return None


def run_a_grade_backtest(
    symbol: str,
    start_date: str = "2026-08-23",
    end_date: Optional[str] = None,
    data_provider: str = "gm",
    min_score: int = 5,
    require_oi_inflow: bool = False,
    stop_multiplier: float = 1.2,
    wick_buffer: float = 4.0,
    be_r: float = 1.0,
    tp_r: float = 3.0,
    partial_tp_r: Optional[float] = None,
    synthesize_60: bool = False,
    require_risk_checks: bool = True,
    round_trip_cost: float = 0.0,
) -> Dict[str, Any]:
    """Run strict no-lookahead A-Grade 6-point backtest and return full K-line + trade payload."""
    clean_symbol = symbol.strip().upper()
    weighted_symbol = _weighted_root_symbol(clean_symbol)
    if partial_tp_r is not None and partial_tp_r >= tp_r:
        raise ValueError("分段止盈的最终目标必须高于减仓目标")
    start_ts = pd.Timestamp(start_date)
    end_ts = pd.Timestamp(end_date) if end_date else pd.Timestamp.now(tz="Asia/Shanghai").tz_localize(None)

    daily_warmup_start = (start_ts - pd.Timedelta(days=320)).strftime("%Y-%m-%d")
    h60_warmup_start = (start_ts - pd.Timedelta(days=60)).strftime("%Y-%m-%d")
    end_str = end_ts.strftime("%Y-%m-%d")

    dc_raw = fetch_data(
        clean_symbol,
        period="daily",
        market_type="futures",
        start_date=daily_warmup_start,
        end_date=end_str,
        data_source="main",
        data_provider=data_provider,
        cache_contract=False,
        required_start_date=start_date,
    )
    dw_raw = fetch_data(
        weighted_symbol,
        period="daily",
        market_type="futures",
        start_date=daily_warmup_start,
        end_date=end_str,
        data_source="weighted",
        data_provider=data_provider,
        required_start_date=start_date,
    )
    hc_raw = fetch_data(
        clean_symbol,
        period="60",
        market_type="futures",
        start_date=h60_warmup_start,
        end_date=end_str,
        data_source="main",
        data_provider=data_provider,
        cache_contract=False,
        required_start_date=start_date,
        synthesize_60=synthesize_60,
    )
    hw_raw = fetch_data(
        weighted_symbol,
        period="60",
        market_type="futures",
        start_date=h60_warmup_start,
        end_date=end_str,
        data_source="weighted",
        data_provider=data_provider,
        required_start_date=start_date,
        synthesize_60=synthesize_60,
    )

    if dc_raw is None or dc_raw.empty or hc_raw is None or hc_raw.empty:
        raise ValueError(f"无法获取合约 {clean_symbol} 的日线或60分钟历史K线")
    if dw_raw is None or dw_raw.empty or hw_raw is None or hw_raw.empty:
        raise ValueError(f"无法获取品种加权 {weighted_symbol} 的日线或60分钟历史K线")

    dc = _add_daily_indicators(dc_raw)
    dw = _add_daily_indicators(dw_raw)
    hc = _add_60m_indicators(hc_raw)
    hw = _add_60m_indicators(hw_raw)

    hw_map = hw.to_dict("index")
    dc_dates = list(dc["date"])
    dw_dates = list(dw["date"])
    dc_map = {row["date"]: row for _, row in dc.iterrows()}
    dw_map = {row["date"]: row for _, row in dw.iterrows()}

    def _prev_daily(d_map, d_list, tdate):
        prevs = [d for d in d_list if d < tdate]
        return d_map.get(prevs[-1]) if prevs else None

    multiplier = float(get_multiplier(clean_symbol) or 1.0)
    min_target_space_r = tp_r if require_risk_checks else 2.8
    trades: List[Dict[str, Any]] = []
    in_pos: Optional[Dict[str, Any]] = None
    last_exit_idx = -10

    # Prepare chart arrays strictly within [start_ts, end_ts + 1d)
    window_indices: List[int] = []
    trading_dates: list[str] = []
    daily_ma144_series: List[Optional[float]] = []
    daily_dkx_series: List[Optional[float]] = []
    weighted_ma144_series: List[Optional[float]] = []
    bar_idx_to_chart_pos: Dict[int, int] = {}

    for i in range(len(hc)):
        dt = hc.index[i]
        if dt < start_ts:
            continue
        if end_date and dt >= end_ts + pd.Timedelta(days=1):
            continue

        chart_pos = len(window_indices)
        bar_idx_to_chart_pos[i] = chart_pos
        window_indices.append(i)

        r = hc.iloc[i]
        tdate = _infer_trade_date(dt)
        trading_dates.append(tdate.isoformat())
        prev_dc = _prev_daily(dc_map, dc_dates, tdate)
        prev_dw = _prev_daily(dw_map, dw_dates, tdate)

        daily_ma144_series.append(_safe_float(prev_dc["ma144"], 2) if prev_dc is not None else None)
        daily_dkx_series.append(_safe_float(prev_dc["dkx"], 2) if prev_dc is not None else None)
        weighted_ma144_series.append(_safe_float(prev_dw["ma144"], 2) if prev_dw is not None else None)

        if in_pos is not None:
            fill = _position_fill(in_pos, r, tp_r)
            if fill is not None:
                price, reason = fill
                _settle_trade(in_pos, price, reason, dt, chart_pos, multiplier, round_trip_cost)
                trades.append(in_pos)
                in_pos = None
                last_exit_idx = i
            continue

        if i < 60 or i - last_exit_idx < 2:
            continue

        rw = hw_map.get(dt)
        if rw is None or pd.isna(r["ma55"]) or pd.isna(rw["ma55"]) or pd.isna(r["avg_rng_20"]):
            continue
        if prev_dc is None or prev_dw is None or pd.isna(prev_dc["dkx"]) or pd.isna(prev_dw["dkx"]):
            continue

        avg_rng = float(r["avg_rng_20"])
        stop_floor = max(stop_multiplier * avg_rng, 1.0)
        bar_rng = max(float(r["High"] - r["Low"]), 0.5)
        close_p = float(r["Close"])
        open_p = float(r["Open"])
        high_p = float(r["High"])
        low_p = float(r["Low"])
        prev_c = float(hc.iloc[i - 1]["Close"])

        c_ma144 = prev_dc["ma144"]
        w_ma144 = prev_dw["ma144"]
        has_c144 = not pd.isna(c_ma144)
        has_w144 = not pd.isna(w_ma144)
        w_close = float(rw["Close"])

        for direction in ("LONG", "SHORT"):
            if direction == "LONG":
                dkx_ok = (prev_dc["dkx"] > prev_dc["madkx"] or (prev_dc["dkx_slope"] > 0 and close_p > prev_dc["dkx"])) and (
                    prev_dw["dkx"] > prev_dw["madkx"] or (prev_dw["dkx_slope"] > 0 and w_close > prev_dw["dkx"])
                )
                ma144_clear = True
                if has_c144 and close_p < c_ma144 and (c_ma144 - close_p) < 2.2 * stop_floor:
                    ma144_clear = False
                if has_w144 and w_close < w_ma144 and (w_ma144 - w_close) < 1.8 * stop_floor:
                    ma144_clear = False
                c1 = bool(dkx_ok and ma144_clear)
                c2 = bool((r["ma20"] > r["ma55"]) and (rw["ma20"] > rw["ma55"]) and (r["dif"] > 0) and (r["hist"] > -1.0))
                c3 = bool((not pd.isna(prev_dw["oi_chg_1d"]) and prev_dw["oi_chg_1d"] > 0) or (not pd.isna(prev_dw["oi_chg_3d"]) and prev_dw["oi_chg_3d"] > 0))

                dist_ma20 = (close_p - r["ma20"]) / avg_rng
                near_ma20 = (-0.5 <= (low_p - r["ma20"]) / avg_rng <= 1.2) and (dist_ma20 <= 2.2)
                near_ma144 = has_c144 and (close_p >= c_ma144) and ((low_p - c_ma144) <= 1.0 * avg_rng) and (dist_ma20 <= 3.8)
                lower_wick = (min(open_p, close_p) - low_p) / bar_rng
                bull_rej = (close_p > open_p and (close_p - low_p) / bar_rng >= 0.55) or (
                    lower_wick >= 0.38 and close_p >= open_p - 0.15 * bar_rng
                )
                c4 = bool((near_ma20 or near_ma144) and bull_rej and (close_p > r["ma55"]))

                raw_stop = min(low_p - wick_buffer, close_p - stop_floor)
                risk = close_p - raw_stop
                c5 = bool((risk >= stop_floor * 0.98) and (risk / close_p <= 0.032))
                if has_c144 and close_p < c_ma144 and (c_ma144 - close_p) < min_target_space_r * risk:
                    c5 = False
                c6 = bool((abs(open_p - prev_c) / prev_c < 0.025) and (bar_rng / close_p < 0.038))
            else:
                dkx_ok = (prev_dc["dkx"] < prev_dc["madkx"] or (prev_dc["dkx_slope"] < 0 and close_p < prev_dc["dkx"])) and (
                    prev_dw["dkx"] < prev_dw["madkx"] or (prev_dw["dkx_slope"] < 0 and w_close < prev_dw["dkx"])
                )
                ma144_clear = True
                if has_c144 and close_p > c_ma144 and (close_p - c_ma144) < 2.2 * stop_floor:
                    ma144_clear = False
                if has_w144 and w_close > w_ma144 and (w_close - w_ma144) < 1.8 * stop_floor:
                    ma144_clear = False
                c1 = bool(dkx_ok and ma144_clear)
                c2 = bool((r["ma20"] < r["ma55"]) and (rw["ma20"] < rw["ma55"]) and (r["dif"] < 0) and (r["hist"] < 1.0))
                c3 = bool((not pd.isna(prev_dw["oi_chg_1d"]) and prev_dw["oi_chg_1d"] > 0) or (not pd.isna(prev_dw["oi_chg_3d"]) and prev_dw["oi_chg_3d"] > 0))

                dist_ma20 = (r["ma20"] - close_p) / avg_rng
                near_ma20 = (-0.5 <= (r["ma20"] - high_p) / avg_rng <= 1.2) and (dist_ma20 <= 2.2)
                near_ma144 = has_c144 and (close_p <= c_ma144) and ((c_ma144 - high_p) <= 1.0 * avg_rng) and (dist_ma20 <= 3.8)
                upper_wick = (high_p - max(open_p, close_p)) / bar_rng
                bear_rej = (close_p < open_p and (high_p - close_p) / bar_rng >= 0.55) or (
                    upper_wick >= 0.38 and close_p <= open_p + 0.15 * bar_rng
                )
                c4 = bool((near_ma20 or near_ma144) and bear_rej and (close_p < r["ma55"]))

                raw_stop = max(high_p + wick_buffer, close_p + stop_floor)
                risk = raw_stop - close_p
                c5 = bool((risk >= stop_floor * 0.98) and (risk / close_p <= 0.032))
                if has_c144 and close_p > c_ma144 and (close_p - c_ma144) < min_target_space_r * risk:
                    c5 = False
                c6 = bool((abs(open_p - prev_c) / prev_c < 0.025) and (bar_rng / close_p < 0.038))

            checks = {"c1": c1, "c2": c2, "c3": c3, "c4": c4, "c5": c5, "c6": c6}
            score = sum(checks.values())
            if require_risk_checks and not (c5 and c6):
                continue
            if score >= min_score and c1 and c2 and c4 and (not require_oi_inflow or c3):
                side = 1 if direction == "LONG" else -1
                target = close_p + side * tp_r * risk
                partial_p = close_p + side * partial_tp_r * risk if partial_tp_r else None
                be_price = close_p + side * max(be_r * risk, 1.0)
                in_pos = {
                    "id": len(trades) + 1,
                    "entry_time": dt.strftime("%Y-%m-%d %H:%M"),
                    "entry_bar_index": chart_pos,
                    "direction": direction,
                    "score": score,
                    "grade": "A+" if score == 6 else "A",
                    "checks": checks,
                    "entry_price": round(close_p, 2),
                    "init_stop": round(raw_stop, 2),
                    "cur_stop": round(raw_stop, 2),
                    "be_price": round(be_price, 2),
                    "partial_price": round(partial_p, 2) if partial_p is not None else None,
                    "target_price": round(target, 2),
                    "risk_pts": round(risk, 2),
                    "risk_per_lot": round(risk * multiplier, 2),
                    "ma20": _safe_float(r["ma20"], 2),
                    "ma55": _safe_float(r["ma55"], 2),
                    "daily_ma144": _safe_float(c_ma144, 2) if has_c144 else None,
                    "weighted_ma144": _safe_float(w_ma144, 2) if has_w144 else None,
                    "weighted_oi_1d": int(prev_dw["oi_chg_1d"]) if not pd.isna(prev_dw["oi_chg_1d"]) else 0,
                    "be_moved": False,
                    "partial_taken": False,
                    "locked_pts": 0.0,
                    "rem_weight": 1.0,
                    "max_r": 0.0,
                }
                break

    # Mark open trade if still active at end of window
    if in_pos is not None and window_indices:
        last_i = window_indices[-1]
        _settle_trade(
            in_pos, float(hc.iloc[last_i]["Close"]), "OPEN", hc.index[last_i],
            len(window_indices) - 1, multiplier, round_trip_cost,
        )
        trades.append(in_pos)

    # Compute cumulative equity R curves (All A-Grade vs Pure 6/6)
    cum_all = 0.0
    cum_6 = 0.0
    peak_all = 0.0
    max_dd_r = 0.0
    equity_curve = []
    for t in trades:
        cum_all = round(cum_all + t["r_mult"], 2)
        if t["score"] == 6:
            cum_6 = round(cum_6 + t["r_mult"], 2)
        if cum_all > peak_all:
            peak_all = cum_all
        max_dd_r = min(max_dd_r, round(cum_all - peak_all, 2))
        t["cum_r"] = cum_all
        t["cum_r_6of6"] = cum_6
        equity_curve.append({
            "id": t["id"],
            "date": t["entry_time"],
            "score": t["score"],
            "r_mult": t["r_mult"],
            "cum_r": cum_all,
            "cum_r_6of6": cum_6,
        })

    # Clean internal tracking fields
    for t in trades:
        for k in ("cur_stop", "locked_pts", "rem_weight"):
            t.pop(k, None)

    wins = [t for t in trades if t["r_mult"] > 0.2]
    bes = [t for t in trades if -0.2 <= t["r_mult"] <= 0.2]
    losses = [t for t in trades if t["r_mult"] < -0.2]
    t6 = [t for t in trades if t["score"] == 6]
    t5 = [t for t in trades if t["score"] == 5]

    gross_win = sum(t["r_mult"] for t in trades if t["r_mult"] > 0)
    gross_loss = abs(sum(t["r_mult"] for t in trades if t["r_mult"] < 0))
    avg_1r_pts = round(float(np.mean([t["risk_pts"] for t in trades])), 2) if trades else 0.0

    # Build K-line payload for window_indices
    win_df = hc.iloc[window_indices]
    kline = {
        "dates": [dt.strftime("%Y-%m-%d %H:%M") for dt in win_df.index],
        "trading_dates": trading_dates,
        "values": _chart_prices(win_df),
        "volumes": [int(r["Volume"]) for _, r in win_df.iterrows()],
        "ma20": [_safe_float(v, 2) for v in win_df["ma20"]],
        "ma55": [_safe_float(v, 2) for v in win_df["ma55"]],
        "daily_ma144": daily_ma144_series,
        "daily_dkx": daily_dkx_series,
        "weighted_ma144": weighted_ma144_series,
        "dif": [_safe_float(v, 2) for v in win_df["dif"]],
        "dea": [_safe_float(v, 2) for v in win_df["dea"]],
        "hist": [_safe_float(v, 2) for v in win_df["hist"]],
    }
    # Include preceding sessions for visual context. Scoring still uses prev_dc / prev_dw.
    daily_start = max(0, dc.index.searchsorted(start_ts.normalize()) - 30)
    daily_end = dc.index.searchsorted(end_ts.normalize() + pd.Timedelta(days=1))
    daily_frame = dc.iloc[daily_start:daily_end]
    daily_kline = {
        "dates": [day.isoformat() for day in daily_frame["date"]],
        "values": _chart_prices(daily_frame),
        **{name: [_safe_float(v) for v in daily_frame[name]] for name in ("ma20", "ma55", "ma144", "dkx", "madkx")},
    }

    return {
        "symbol": clean_symbol,
        "weighted_symbol": weighted_symbol,
        "multiplier": multiplier,
        "params": {
            "start_date": start_date,
            "end_date": end_str,
            "data_provider": data_provider,
            "min_score": min_score,
            "require_oi_inflow": require_oi_inflow,
            "stop_multiplier": stop_multiplier,
            "wick_buffer": wick_buffer,
            "be_r": be_r,
            "tp_r": tp_r,
            "partial_tp_r": partial_tp_r,
            "require_risk_checks": require_risk_checks,
            "round_trip_cost": round_trip_cost,
        },
        "check_labels": CHECK_LABELS,
        "data_info": {
            "contract": hc_raw.attrs.get("data_info", {}),
            "weighted": hw_raw.attrs.get("data_info", {}),
            "bars_60m": len(window_indices),
        },
        "summary": {
            "total_trades": len(trades),
            "count_6of6": len(t6),
            "count_5of6": len(t5),
            "wins": len(wins),
            "breakevens": len(bes),
            "losses": len(losses),
            "win_rate_pct": round((len(wins) / len(trades)) * 100.0, 1) if trades else 0.0,
            "non_loss_rate_pct": round(((len(wins) + len(bes)) / len(trades)) * 100.0, 1) if trades else 0.0,
            "net_r": round(cum_all, 2),
            "net_r_6of6": round(sum(t["r_mult"] for t in t6), 2),
            "net_r_5of6": round(sum(t["r_mult"] for t in t5), 2),
            "net_pts": round(sum(t["pnl_pts"] for t in trades), 2),
            "net_pnl_per_lot": round(sum(t["pnl_per_lot"] for t in trades), 2),
            "max_drawdown_r": round(max_dd_r, 2),
            "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else (99.0 if gross_win > 0 else 0.0),
            "avg_1r_pts": avg_1r_pts,
            "avg_1r_per_lot": round(avg_1r_pts * multiplier, 2),
        },
        "equity_curve": equity_curve,
        "trades": trades,
        "kline": kline,
        "daily_kline": daily_kline,
    }
