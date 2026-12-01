"""Keep Simple 融合策略（适配焦煤 / 沪银 / 燃油）：交叉起爆 + 死水过滤 + 回踩补票 + 两段止盈状态机。"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import pandas as pd

from .keep_simple_v2 import EPSILON, max_drawdown

FUSION_MODES = {
    "s1": {
        "name": "S1.融合守盈版",
        "ma20_half_exit": True,
        "be_r": 1.0,
        "sl_mult": 1.25,
        "max_reentries": 1,
        "filter_dead_water": True,
    },
    "s2": {
        "name": "S2.融合奔跑版",
        "ma20_half_exit": False,
        "be_r": 1.0,
        "sl_mult": 1.25,
        "max_reentries": 1,
        "filter_dead_water": True,
    },
}
FUSION_MODES["s1-be"] = {
    **FUSION_MODES["s1"],
    "name": "S1-BE 保本后减半",
    "intrabar_breakeven": True,
    "half_requires_breakeven": True,
    "reentry_requires_stop": True,
}


@dataclass
class FusionPosition:
    """融合策略持仓状态。"""

    entry_time: pd.Timestamp
    entry_trading_day: pd.Timestamp
    daily_date: pd.Timestamp
    direction: int
    entry: float
    initial_sl: float
    stop: float
    risk: float
    avg20_rng: float
    trigger: str
    entry_lots: int | None = None
    remaining_lots: int | None = None
    realized_r: float = 0.0
    break20_count: int = 0
    half_cut_done: bool = False
    be_time: pd.Timestamp | None = None
    half_cut_time: pd.Timestamp | None = None
    half_cut_price: float | None = None
    max_r: float = 0.0

    @property
    def remaining_weight(self) -> float:
        if self.entry_lots is not None:
            return self.remaining_lots / self.entry_lots
        return 0.5 if self.half_cut_done else 1.0


def _detect_cross(bar, prev_bar) -> int:
    """判断 60m MA20 与 MA55 是否在当前 K 线发生金叉(1)或死叉(-1)。"""
    if prev_bar is None:
        return 0
    if bar.ma20 > bar.ma55 and prev_bar.ma20 <= prev_bar.ma55:
        return 1
    if bar.ma20 < bar.ma55 and prev_bar.ma20 >= prev_bar.ma55:
        return -1
    return 0


def _reentry_rejection_ok(bar, side: int) -> bool:
    """校验止损后同向回踩 MA20/MA55 拒绝信号与 MACD 动量配合。"""
    price, avg = bar.close, bar.avg20_rng
    if side * (bar.ma20 - bar.ma55) <= 0 or abs(price - bar.ma20) / avg > 2.3:
        return False
    candle_rng = max(0.001, bar.high - bar.low)
    lower_wick = min(bar.open, price) - bar.low
    upper_wick = bar.high - max(bar.open, price)
    if side == 1:
        rejected = (
            (bar.low <= bar.ma20 + 0.55 * avg and price > bar.ma20)
            or (bar.low <= bar.ma55 + 0.55 * avg and price > bar.ma55)
        ) and (price > bar.open or lower_wick >= 0.4 * candle_rng)
    else:
        rejected = (
            (bar.high >= bar.ma20 - 0.55 * avg and price < bar.ma20)
            or (bar.high >= bar.ma55 - 0.55 * avg and price < bar.ma55)
        ) and (price < bar.open or upper_wick >= 0.4 * candle_rng)
    macd_ok = side * bar.hist > 0 or side * bar.dif > 0
    return bool(rejected and macd_ok)


def _settle_fusion(pos: FusionPosition, ts: pd.Timestamp, bar, price: float, reason: str) -> dict:
    """按给定价格结算融合策略持仓并输出交易明细。"""
    pnl_r = pos.realized_r + pos.direction * (price - pos.entry) / pos.risk * pos.remaining_weight
    return {
        **asdict(pos),
        "remaining_weight": pos.remaining_weight,
        "half_exit_lots": pos.entry_lots - pos.remaining_lots if pos.entry_lots is not None else None,
        "final_exit_lots": (0 if reason == "OPEN_MARK" else pos.remaining_lots) if pos.entry_lots is not None else None,
        "exit_time": ts,
        "exit_trading_day": bar.trade_day,
        "exit_session_key": bar.daily_date,
        "exit": price,
        "reason": reason,
        "pnl_r": pnl_r,
        "pnl_points": pnl_r * pos.risk,
    }


def _open_position(ts: pd.Timestamp, bar, side: int, trigger: str, sl_mult: float,
                   entry_lots: int | None) -> FusionPosition:
    """按结构高低点外与均波幅地板构造初始硬止损并建仓。"""
    price, avg = bar.close, bar.avg20_rng
    if side == 1:
        stop = min(bar.low3 - 0.25 * avg, price - sl_mult * avg)
    else:
        stop = max(bar.high3 + 0.25 * avg, price + sl_mult * avg)
    return FusionPosition(
        entry_time=ts,
        entry_trading_day=bar.trade_day,
        daily_date=bar.daily_date,
        direction=side,
        entry=price,
        initial_sl=stop,
        stop=stop,
        risk=abs(price - stop),
        avg20_rng=avg,
        trigger=trigger,
        entry_lots=entry_lots,
        remaining_lots=entry_lots,
    )


@dataclass(frozen=True)
class QuarterProtection:
    stop_time: pd.Timestamp | None
    worst_price: float
    stop: float
    be_time: pd.Timestamp | None
    max_r: float
    gap_open: float | None = None


def quarter_protection(quarters, *, side, entry, risk, stop, be_r, be_time):
    """Resolve the active stop and breakeven in chronological 15m order."""
    adverse_price = min if side == 1 else max
    adverse_limit = max if side == 1 else min
    worst_price = math.inf if side == 1 else -math.inf
    max_r = 0.0
    duration = pd.Timedelta(minutes=15)
    for start, opening, high, low, close in quarters:
        end = start + duration
        if be_time is None and side * (opening - entry) >= be_r * risk:
            be_time, stop = start, entry
        worst_in_quarter = adverse_price(opening, low if side == 1 else high)
        # At an ambiguous OHLC touch, the already effective stop has priority.
        worst_price = adverse_price(worst_price, adverse_limit(worst_in_quarter, stop))
        if side * (opening - stop) <= 0:
            return QuarterProtection(start, worst_price, stop, be_time, max_r, opening)
        if side * (worst_in_quarter - stop) <= 0:
            return QuarterProtection(end, worst_price, stop, be_time, max_r)

        favorable_price = high if side == 1 else low
        favorable_r = side * (favorable_price - entry) / risk
        max_r = max(max_r, favorable_r)
        if be_time is None and favorable_r >= be_r:
            be_time, stop = end, entry
            # The 15m close can confirm a return through entry after +1R.
            if side * (close - entry) <= 0:
                return QuarterProtection(end, worst_price, stop, be_time, max_r)
    return QuarterProtection(None, worst_price, stop, be_time, max_r)


def replay_fusion(hourly: pd.DataFrame, mode: str = "s1", *,
                  entry_lots: int | None = None,
                  execution_quarters: dict | None = None) -> tuple[list[dict], dict | None, dict]:
    """在已对齐的 60m K 线序列上回放融合策略状态机，返回平仓记录、未平仓市值及盘中回撤轨迹。"""
    if mode not in FUSION_MODES:
        raise ValueError(f"不支持的融合模式: {mode}，可选 {list(FUSION_MODES)}")
    cfg = FUSION_MODES[mode]
    be_r = cfg["be_r"]
    sl_mult = cfg["sl_mult"]
    ma20_half_exit = cfg["ma20_half_exit"]
    max_reentries = cfg["max_reentries"]
    filter_dead_water = cfg["filter_dead_water"]
    stop_cooldown_bars = cfg.get("stop_cooldown_bars", 1)
    max_entry_risk_points = cfg.get("max_entry_risk_points", math.inf)
    intrabar_breakeven = cfg.get("intrabar_breakeven", False)
    half_requires_breakeven = cfg.get("half_requires_breakeven", False)
    reentry_requires_stop = cfg.get("reentry_requires_stop", False)
    if intrabar_breakeven and (execution_quarters is None or
                               any(not execution_quarters.get(end) for end in hourly.index)):
        raise ValueError("S1-BE 回测需要每根 60 分钟 K 线对应的原始 15 分钟行情")
    if entry_lots is None and intrabar_breakeven:
        entry_lots = 2
    if entry_lots is not None and (
        type(entry_lots) is not int or entry_lots < 1 or (ma20_half_exit and entry_lots % 2)
    ):
        raise ValueError("开仓手数须为正整数，S1 须使用偶数手以精确减半")

    pos: FusionPosition | None = None
    blocked_through = -1
    last_cross_dir = 0
    reentry_cnt = 0
    stopped_in_cycle = False
    closed: list[dict] = []

    realized_pts = 0.0
    peak_eq_pts = 0.0
    max_intraday_dd_pts = 0.0
    realized_r = 0.0
    peak_eq_r = 0.0
    max_intraday_dd_r = 0.0

    bars = list(hourly.itertuples())
    prev_bar = None
    for i, bar in enumerate(bars):
        cross_dir = _detect_cross(bar, prev_bar)
        if cross_dir != 0:
            last_cross_dir = cross_dir
            reentry_cnt = 0
            stopped_in_cycle = False

        # 持仓期间先记录当前 K 线盘中极端反向波动造成的实时最大回撤
        if pos is not None:
            d = pos.direction
            if intrabar_breakeven:
                protection = quarter_protection(execution_quarters[bar.Index], side=d,
                                                entry=pos.entry, risk=pos.risk, stop=pos.stop,
                                                be_r=be_r, be_time=pos.be_time)
                pos.stop, pos.be_time = protection.stop, protection.be_time
                pos.max_r = max(pos.max_r, protection.max_r)
                stop_time, worst_p = protection.stop_time, protection.worst_price
            else:
                adverse = bar.low if d == 1 else bar.high
                worst_p = max(adverse, pos.stop) if d == 1 else min(adverse, pos.stop)
                stop_time = bar.Index if d * (adverse - pos.stop) <= 0 else None
            intra_r = realized_r + pos.realized_r + d * (worst_p - pos.entry) / pos.risk * pos.remaining_weight
            intra_pts = realized_pts + pos.realized_r * pos.risk + d * (worst_p - pos.entry) * pos.remaining_weight
            max_intraday_dd_r = max(max_intraday_dd_r, peak_eq_r - intra_r)
            max_intraday_dd_pts = max(max_intraday_dd_pts, peak_eq_pts - intra_pts)

            # 1. 硬止损 / 保本止损触发检查（按当前已有止损线优先校验）
            if stop_time is not None:
                trade = _settle_fusion(pos, stop_time, bar, pos.stop, "STOP")
                closed.append(trade)
                realized_pts += trade["pnl_points"]
                realized_r += trade["pnl_r"]
                pos = None
                stopped_in_cycle = cross_dir == 0 and d == last_cross_dir
                blocked_through = i + stop_cooldown_bars
            else:
                if not intrabar_breakeven:
                    fav_r = ((bar.high - pos.entry) if d == 1 else (pos.entry - bar.low)) / pos.risk
                    pos.max_r = max(pos.max_r, fav_r)
                    if pos.be_time is None and fav_r >= be_r:
                        pos.stop = pos.entry
                        pos.be_time = bar.Index

                # 2. S1 两段止盈前半段：连续 2 根收盘破 MA20 先减半锁盈
                count_break = (not half_requires_breakeven or pos.be_time is not None) and d * (bar.close - bar.ma20) < 0
                pos.break20_count = pos.break20_count + 1 if count_break else 0
                if ma20_half_exit and not pos.half_cut_done and pos.break20_count >= 2:
                    previous_weight = pos.remaining_weight
                    if pos.remaining_lots is not None:
                        pos.remaining_lots //= 2
                    pos.half_cut_done = True
                    pos.half_cut_time = bar.Index
                    pos.half_cut_price = bar.close
                    closed_weight = previous_weight - pos.remaining_weight
                    pos.realized_r += d * (bar.close - pos.entry) / pos.risk * closed_weight

                # 3. 均线反向交叉全清，且若未过滤则允许当根直接反手
                if cross_dir == -d:
                    trade = _settle_fusion(pos, bar.Index, bar, bar.close, "REV_CROSS")
                    closed.append(trade)
                    realized_pts += trade["pnl_points"]
                    realized_r += trade["pnl_r"]
                    pos = None
                else:
                    mtm_pts = realized_pts + pos.realized_r * pos.risk + d * (bar.close - pos.entry) * pos.remaining_weight
                    mtm_r = realized_r + pos.realized_r + d * (bar.close - pos.entry) / pos.risk * pos.remaining_weight
                    peak_eq_pts = max(peak_eq_pts, mtm_pts)
                    peak_eq_r = max(peak_eq_r, mtm_r)
                    prev_bar = bar
                    continue

        peak_eq_pts = max(peak_eq_pts, realized_pts)
        peak_eq_r = max(peak_eq_r, realized_r)

        # 空仓入场逻辑：交叉点火 + 止损后同向回踩拒绝补票（每次交叉周期限补 1 次）
        if pos is None and i > blocked_through and not (filter_dead_water and bar.dead_water):
            side, trigger = cross_dir, "cross"
            reentry_allowed = (not reentry_requires_stop or stopped_in_cycle) and reentry_cnt < max_reentries
            if not side and reentry_allowed and last_cross_dir != 0:
                if _reentry_rejection_ok(bar, last_cross_dir):
                    side, trigger = last_cross_dir, "reentry_rej"
            if side:
                candidate = _open_position(bar.Index, bar, side, trigger, sl_mult, entry_lots)
                if candidate.risk <= max_entry_risk_points:
                    pos = candidate
                    if trigger == "reentry_rej":
                        reentry_cnt += 1

        prev_bar = bar

    open_mark = None
    if pos is not None:
        last = bars[-1]
        open_mark = _settle_fusion(pos, last.Index, last, last.close, "OPEN_MARK")

    trace = {
        "intraday_max_dd_points": float(max_intraday_dd_pts),
        "intraday_max_dd_r": float(max_intraday_dd_r),
    }
    return closed, open_mark, trace


def fusion_metrics(
    closed: list[dict],
    open_mark: dict | None,
    trace: dict,
    multiplier: float = 1.0,
) -> dict:
    """汇总融合策略绩效指标，兼容已平仓与期末持仓浮动盈亏。"""
    all_trades = closed + ([open_mark] if open_mark is not None else [])
    pts = [t["pnl_points"] for t in all_trades]
    rs = [t["pnl_r"] for t in all_trades]
    wins_pts = [v for v in pts if v > EPSILON]
    losses_pts = [v for v in pts if v < -EPSILON]
    flats = len(pts) - len(wins_pts) - len(losses_pts)
    net_pts = math.fsum(pts)
    net_r = math.fsum(rs)
    idd_pts = float(trace.get("intraday_max_dd_points", 0.0))
    idd_r = float(trace.get("intraday_max_dd_r", 0.0))
    return {
        "trades": len(all_trades),
        "closed_trades": len(closed),
        "cross_entries": sum(t["trigger"] == "cross" for t in all_trades),
        "reentry_entries": sum(t["trigger"] == "reentry_rej" for t in all_trades),
        "wins": len(wins_pts),
        "breakevens": flats,
        "losses": len(losses_pts),
        "win_rate_pct": round(100.0 * len(wins_pts) / len(all_trades), 2) if all_trades else None,
        "profit_factor": round(math.fsum(wins_pts) / -math.fsum(losses_pts), 2) if losses_pts else (999.0 if wins_pts else None),
        "net_r": round(net_r, 3),
        "net_points": round(net_pts, 2),
        "net_rmb": round(net_pts * multiplier, 2),
        "closed_max_dd_points": round(max_drawdown(pts), 2),
        "intraday_max_dd_points": round(idd_pts, 2),
        "intraday_max_dd_r": round(idd_r, 3),
        "intraday_max_dd_rmb": round(idd_pts * multiplier, 2),
        "return_dd_ratio": round(net_pts / idd_pts, 2) if idd_pts > EPSILON else None,
        "open_position": int(open_mark is not None),
        "open_direction": open_mark["direction"] if open_mark is not None else None,
        "open_entry": round(open_mark["entry"], 2) if open_mark is not None else None,
        "open_stop": round(open_mark["stop"], 2) if open_mark is not None else None,
        "open_be_locked": bool(open_mark["be_time"] is not None) if open_mark is not None else False,
        "open_half_taken": bool(open_mark["half_cut_done"]) if open_mark is not None else False,
        "open_unrealized_points": round(open_mark["pnl_points"], 2) if open_mark is not None else 0.0,
    }
