"""Keep Simple v2.0 indicators, trading-time alignment, and 60-minute state machine."""
from __future__ import annotations

import math
from collections import deque
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from .bar_clock import trading_days
from .synthetic_hour import trading_hour_windows

MARKET_COLUMNS = ["open", "high", "low", "close", "close_oi"]
DAILY_WARMUP = 160
HOURLY_WARMUP = 60
EPSILON = 1e-10
TAKE_HALF_R = {"A": 3.0, "B": 2.0}


def validate_market(frame: pd.DataFrame, label: str, *, require_oi: bool = True) -> pd.DataFrame:
    frame = frame[MARKET_COLUMNS].apply(pd.to_numeric).sort_index()
    if frame.empty or frame.index.has_duplicates or frame.index.hasnans:
        raise ValueError(f"{label}有空行情、无效时间或重复时间")
    required = frame if require_oi else frame[MARKET_COLUMNS[:4]]
    if not np.isfinite(required.to_numpy()).all() or (required <= 0).any().any():
        raise ValueError(f"{label}有无效价格或持仓量")
    if (frame.high < frame[["open", "close", "low"]].max(axis=1)).any() or (
        frame.low > frame[["open", "close", "high"]].min(axis=1)
    ).any():
        raise ValueError(f"{label}的开高低收关系异常")
    return frame


def aggregate_trading_hours(quarter: pd.DataFrame, product: str, cutoff: pd.Timestamp, *,
                            execution_quarters: dict | None = None) -> pd.DataFrame:
    """Use the project's trading-hour boundaries with 15-minute source bars."""
    timestamps = quarter.index
    first, last = timestamps[0], timestamps[-1]
    values = quarter.to_numpy()
    covered = np.zeros(len(quarter), dtype=bool)
    records = []
    for start, end, sections in trading_hour_windows(first, last, product):
        if end > cutoff:
            # Complete source quarters in the live hour can exist before the hour itself closes.
            for section_start, section_end in sections:
                left, right = timestamps.searchsorted([section_start, section_end])
                covered[left:right] = True
            continue
        wanted = pd.DatetimeIndex(np.concatenate([
            pd.date_range(a, b, freq="15min", inclusive="left").to_numpy() for a, b in sections
        ]))
        locations = timestamps.get_indexer(wanted)
        arrived = locations >= 0
        if not arrived.any():
            continue
        covered[locations[arrived]] = True
        if not arrived.all():
            if wanted[0] < first:
                continue
            raise ValueError(f"{product} 在 {start} 的交易小时内存在 15m 数据缺口")
        window = values[locations]
        if execution_quarters is not None:
            execution_quarters[end] = tuple(
                (timestamps[location], *values[location, :4]) for location in locations
            )
        records.append((end, window[0, 0], window[:, 1].max(), window[:, 2].min(),
                        window[-1, 3], window[-1, 4]))
    if not covered.all():
        raise ValueError(f"{product} 存在交易时段定义外的 15m 行情 {timestamps[~covered][0]}")
    return pd.DataFrame(records, columns=["timestamp", *MARKET_COLUMNS]).set_index("timestamp").sort_index()


def daily_indicators(daily: pd.DataFrame) -> pd.DataFrame:
    out = daily.copy()
    out["ma144"] = out.close.rolling(144).mean()
    mid = (3 * out.close + out.low + out.open + out.high) / 6.0
    weights = np.arange(1, 21)
    out["dkx"] = mid.rolling(20).apply(lambda window: np.dot(weights, window) / 210.0, raw=True)
    out["madkx"] = out.dkx.rolling(10).mean()
    previous_oi = out.close_oi.shift()
    out["w_oi_pct"] = (out.close_oi - previous_oi) / previous_oi * 100.0
    return out


def hourly_indicators(hourly: pd.DataFrame) -> pd.DataFrame:
    out = hourly.copy()
    out["ma20"] = out.close.rolling(20).mean()
    out["ma55"] = out.close.rolling(55).mean()
    out["dif"] = out.close.ewm(span=12, adjust=False).mean() - out.close.ewm(span=26, adjust=False).mean()
    out["dea"] = out.dif.ewm(span=9, adjust=False).mean()
    out["hist"] = 2 * (out.dif - out.dea)
    out["avg20_rng"] = (out.high - out.low).rolling(20).mean()

    spread = out.ma20 - out.ma55
    previous = spread.shift()
    crossed = ((spread > 0) & (previous <= 0)) | ((spread < 0) & (previous >= 0))
    ordinal = pd.Series(np.arange(len(out)), index=out.index)
    out["ma_cross_age"] = ordinal - ordinal.where(crossed).ffill()

    out["low3"] = out.low.rolling(3).min()
    out["high3"] = out.high.rolling(3).max()
    out["dead_water"] = (
        (spread.abs() <= 0.30 * out.avg20_rng)
        & ((out.ma20 - out.ma20.shift(3)).abs() <= 0.45 * out.avg20_rng)
        & ((out.high.rolling(4).max() - out.low.rolling(4).min()) <= 1.3 * out.avg20_rng)
    )
    return out


def align_daily(hour_ends: pd.DatetimeIndex, daily_dates: pd.DatetimeIndex) -> np.ndarray:
    calendar_dates = hour_ends.normalize()
    return np.where(
        hour_ends.hour >= 20,
        daily_dates.searchsorted(calendar_dates, side="right") - 1,
        daily_dates.searchsorted(calendar_dates, side="left") - 1,
    )


def prepare(
    daily_raw: pd.DataFrame, quarter_raw: pd.DataFrame, product: str,
    start: pd.Timestamp, cutoff: pd.Timestamp,
    *, strict_oi_match: bool = True,
    execution_quarters: dict | None = None,
) -> tuple[pd.DataFrame, dict]:
    daily = validate_market(daily_raw, f"{product} 日线")
    if not daily.index.equals(daily.index.normalize()):
        raise ValueError(f"{product} 日线索引必须标记交易日的 00:00")
    daily = daily.loc[daily.index + pd.Timedelta(hours=15) <= cutoff]
    quarter = validate_market(quarter_raw, f"{product} 15m")
    quarter = quarter.loc[quarter.index + pd.Timedelta(minutes=15) <= cutoff]
    hourly = aggregate_trading_hours(quarter, product, cutoff, execution_quarters=execution_quarters)
    sample = hourly.index >= start
    if not sample.any():
        raise ValueError(f"{product} 回测区间内无已完成 60m K 线")
    daily_indices = align_daily(hourly.index, daily.index)
    hourly_warmup = int((~sample).sum())
    daily_warmup = int((daily.index < start.normalize()).sum())
    if hourly_warmup < HOURLY_WARMUP or daily_warmup < DAILY_WARMUP:
        raise ValueError(f"{product} 预热不足 {daily_warmup} 根日线、{hourly_warmup} 根 60m")
    if daily_indices[sample].min() < DAILY_WARMUP - 1:
        raise ValueError(f"{product} 缺少信号时点所需的已收盘日线")

    # Verify that the aggregation reconstructs all sample day-session bars and matches day-close data.
    sample_daily = daily.loc[daily.index >= start.normalize()]
    required_day_ends = pd.DatetimeIndex([
        day + pd.Timedelta(hours=hour, minutes=minute)
        for day in sample_daily.index for hour, minute in [(10, 0), (11, 15), (14, 15), (15, 0)]
    ])
    if not required_day_ends.isin(hourly.index).all():
        missing = required_day_ends[~required_day_ends.isin(hourly.index)]
        raise ValueError(f"{product} 缺少日盘 60m 行情 {missing[0]}")
    reconstructed_close = hourly.reindex(sample_daily.index + pd.Timedelta(hours=15))
    close_tol = 1e-8 if strict_oi_match else 0.02
    if not np.allclose(reconstructed_close["close"], sample_daily["close"], rtol=0, atol=close_tol):
        raise ValueError(f"{product} 的日线收盘价与聚合后的日盘收盘不一致")
    if strict_oi_match and not np.allclose(reconstructed_close["close_oi"], sample_daily["close_oi"], rtol=0, atol=1e-8):
        raise ValueError(f"{product} 的日线收盘价/持仓与聚合后的日盘收盘不一致")

    hourly = hourly_indicators(hourly).loc[sample]
    available_daily = daily_indicators(daily).iloc[daily_indices[sample]]
    hourly["daily_date"] = available_daily.index.to_numpy()
    for column in ("close", "ma144", "dkx", "madkx"):
        hourly["daily_" + column] = available_daily[column].to_numpy()
    hourly["w_oi_pct"] = available_daily.w_oi_pct.to_numpy()
    hourly["trade_day"] = trading_days(hourly.index, daily.index)
    if (hourly.avg20_rng <= 0).any():
        raise ValueError(f"{product} 的 60m 平均波幅为零，无法计算入场阈值")
    info = {
        "first_bar": hourly.index[0], "last_bar": hourly.index[-1],
        "daily_warmup": daily_warmup, "hourly_warmup": hourly_warmup,
        "sample_daily_bars": len(sample_daily), "sample_hourly_bars": len(hourly),
    }
    return hourly, info


@dataclass
class Position:
    entry_time: pd.Timestamp
    entry_trading_day: pd.Timestamp
    daily_date: pd.Timestamp
    direction: int
    score: int
    grade: str
    entry: float
    initial_sl: float
    stop: float
    risk: float
    avg20_rng: float
    w_oi_pct: float
    ma144_dist_pct: float
    cross_age: float | None
    score_bits: str
    trigger: str
    realized_r: float = 0.0
    remaining_weight: float = 1.0
    break_count: int = 0
    be_time: pd.Timestamp | None = None
    partial_time: pd.Timestamp | None = None
    max_r: float = 0.0


def enter_on_close(ts: pd.Timestamp, bar) -> Position | None:
    price, avg = bar.close, bar.avg20_rng
    if bar.w_oi_pct < -1.2 or abs(price - bar.ma20) / avg > 2.3 or bar.dead_water:
        return None
    ma144_dist = (price - bar.daily_ma144) / bar.daily_ma144 * 100.0
    candle_range = max(0.001, bar.high - bar.low)
    lower_wick, upper_wick = min(bar.open, price) - bar.low, bar.high - max(bar.open, price)
    options = []
    for side in (1, -1):
        if side * ma144_dist <= 0 and side * ma144_dist >= -2.2:
            continue
        ma_aligned = side * (bar.ma20 - bar.ma55) > 0
        if not ma_aligned:
            continue
        if side == 1:
            rejection = (
                ((bar.low <= bar.ma20 + 0.55 * avg and price > bar.ma20)
                 or (bar.low <= bar.ma55 + 0.55 * avg and price > bar.ma55))
                and (price > bar.open or lower_wick >= 0.4 * candle_range)
            )
        else:
            rejection = (
                ((bar.high >= bar.ma20 - 0.55 * avg and price < bar.ma20)
                 or (bar.high >= bar.ma55 - 0.55 * avg and price < bar.ma55))
                and (price < bar.open or upper_wick >= 0.4 * candle_range)
            )
        recent_cross = bar.ma_cross_age <= 1
        if not (rejection or recent_cross):
            continue
        d_aligned = side * (bar.daily_dkx - bar.daily_madkx) > 0 and side * (bar.daily_close - bar.daily_dkx) > 0
        macd_ok = side * bar.hist > 0 or (d_aligned and side * bar.dif > 0)
        if not macd_ok:
            continue
        bits = (int(d_aligned), int(d_aligned and ma_aligned), int(bar.w_oi_pct >= 0), 1, 1, 1)
        score = sum(bits)
        grade = "A" if score >= 5 else "B" if score >= 3 else "C"
        if grade == "C":
            continue
        stop = min(bar.low3 - 0.25 * avg, price - 1.25 * avg) if side == 1 else max(
            bar.high3 + 0.25 * avg, price + 1.25 * avg
        )
        options.append(Position(
            ts, bar.trade_day, bar.daily_date, side, score, grade, price, stop, stop,
            side * (price - stop), avg, bar.w_oi_pct, ma144_dist,
            float(bar.ma_cross_age) if pd.notna(bar.ma_cross_age) else None,
            "".join(str(point) for point in bits),
            "+".join(trigger for trigger, enabled in (("rejection", rejection), ("cross", recent_cross)) if enabled),
        ))
    return max(options, key=lambda pos: pos.score, default=None)


def manage_position(pos: Position, ts: pd.Timestamp, bar) -> tuple[float, str] | None:
    # The old stop is checked first. A stop raised during this bar is used from the next bar.
    if (pos.direction == 1 and bar.low <= pos.stop) or (pos.direction == -1 and bar.high >= pos.stop):
        return pos.stop, "STOP"
    favorable_r = ((bar.high - pos.entry) if pos.direction == 1 else (pos.entry - bar.low)) / pos.risk
    pos.max_r = max(pos.max_r, favorable_r)
    if pos.be_time is None and favorable_r >= 1.0:
        pos.stop, pos.be_time = pos.entry, ts
    target = TAKE_HALF_R[pos.grade]
    if pos.partial_time is None and favorable_r >= target:
        pos.realized_r += 0.5 * target
        pos.remaining_weight, pos.partial_time = 0.5, ts
    pos.break_count = pos.break_count + 1 if pos.direction * (bar.close - bar.ma20) < 0 else 0
    if pos.break_count >= 2:
        return bar.close, "MA20_2_CLOSES"
    return None


def settlement(pos: Position, ts: pd.Timestamp, bar, price: float, reason: str) -> dict:
    raw_r = pos.realized_r + pos.direction * (price - pos.entry) / pos.risk * pos.remaining_weight
    return {
        **asdict(pos), "exit_time": ts, "exit_trading_day": bar.trade_day,
        # The latest available daily date identifies the session from night open to day close.
        "exit_session_key": bar.daily_date, "exit": price,
        "reason": reason, "pnl_r": raw_r, "pnl_points": raw_r * pos.risk,
    }


def replay(hourly: pd.DataFrame) -> tuple[list[dict], dict | None]:
    pos = None
    blocked_through = -1
    closed = []
    for i, bar in enumerate(hourly.itertuples()):
        if pos is not None:
            closing = manage_position(pos, bar.Index, bar)
            if closing is not None:
                price, reason = closing
                closed.append(settlement(pos, bar.Index, bar, price, reason))
                pos = None
                if reason == "STOP":
                    blocked_through = i + 1
            # A bar that began with a position is reserved for managing it.
            continue
        if i > blocked_through:
            pos = enter_on_close(bar.Index, bar)
    if pos is None:
        return closed, None
    last = hourly.iloc[-1]
    return closed, settlement(pos, hourly.index[-1], last, last.close, "OPEN_MARK")


def apply_weights(closed: list[dict], open_mark: dict | None, *, cooling_enabled: bool = False) -> dict:
    """Replay position-size changes on the same chronological trade sequence."""
    losses = deque(maxlen=3)
    cooled = False
    activations = recoveries = 0
    ordered = closed + ([open_mark] if open_mark is not None else [])
    for trade in ordered:
        trade["base_weight"] = 1.0 if trade["grade"] == "A" else 0.4
        trade["cool_weight"] = 0.5 if cooled and trade["grade"] == "A" else trade["base_weight"]
        trade["weighted_r"] = trade["pnl_r"] * trade["base_weight"]
        trade["cooled_r"] = trade["pnl_r"] * trade["cool_weight"]
        if not cooling_enabled or trade["reason"] == "OPEN_MARK":
            continue
        pnl_r = trade["pnl_r"]
        if cooled and pnl_r >= 2.0:
            cooled = False
            losses.clear()
            recoveries += 1
        elif pnl_r < -EPSILON:
            losses.append(trade["exit_session_key"])
            if not cooled and len(losses) == 3 and len(set(losses)) >= 2:
                cooled = True
                activations += 1
        else:
            losses.clear()
    return {"cooling_activations": activations, "cooling_recoveries": recoveries,
            "half_weight_a": sum(trade["cool_weight"] == 0.5 for trade in closed),
            "cooling_active_at_end": cooled}


def max_drawdown(values: list[float]) -> float:
    equity = np.cumsum([0.0, *values])
    return float(np.max(np.maximum.accumulate(equity) - equity))


def metrics(closed: list[dict], open_mark: dict | None) -> dict:
    pnl = [trade["pnl_r"] for trade in closed]
    normal = [trade["weighted_r"] for trade in closed]
    cooled = [trade["cooled_r"] for trade in closed]
    wins = [value for value in pnl if value > EPSILON]
    losses = [value for value in pnl if value < -EPSILON]
    flats = len(pnl) - len(wins) - len(losses)
    dd, cooled_dd = max_drawdown(normal), max_drawdown(cooled)
    return {
        "trades": len(pnl), "a_count": sum(trade["grade"] == "A" for trade in closed),
        "b_count": sum(trade["grade"] == "B" for trade in closed),
        "wins": len(wins), "breakevens": flats, "losses": len(losses),
        "win_rate_pct": 100 * len(wins) / len(pnl) if pnl else None,
        "non_loss_rate_pct": 100 * (len(wins) + flats) / len(pnl) if pnl else None,
        "equal_r": math.fsum(pnl),
        "a_r": math.fsum(trade["pnl_r"] for trade in closed if trade["grade"] == "A"),
        "b_r": math.fsum(trade["pnl_r"] for trade in closed if trade["grade"] == "B"),
        "weighted_r": math.fsum(normal), "points": math.fsum(trade["pnl_points"] for trade in closed),
        "weighted_points": math.fsum(trade["base_weight"] * trade["pnl_points"] for trade in closed),
        "profit_factor": math.fsum(wins) / -math.fsum(losses) if losses else "inf" if wins else None,
        "equal_max_dd_r": max_drawdown(pnl), "weighted_max_dd_r": dd,
        "cooled_weighted_r": math.fsum(cooled), "cooled_weighted_max_dd_r": cooled_dd,
        "weighted_dd_reduction_r": dd - cooled_dd,
        "weighted_dd_reduction_pct": 100 * (dd - cooled_dd) / dd if dd else None,
        "open_positions": int(open_mark is not None),
        "open_mark_equal_r": open_mark["pnl_r"] if open_mark is not None else 0.0,
        "open_mark_weighted_r": open_mark["weighted_r"] if open_mark is not None else 0.0,
        "open_mark_cooled_r": open_mark["cooled_r"] if open_mark is not None else 0.0,
    }
