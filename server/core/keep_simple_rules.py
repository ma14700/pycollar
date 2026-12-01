"""Causal market alignment and entry gates for the two-track Keep Simple report."""
from dataclasses import dataclass
import math

import numpy as np
import pandas as pd

from .bar_clock import beijing_index, trading_days
from .keep_simple_v2 import aggregate_trading_hours, align_daily, daily_indicators, hourly_indicators, validate_market
from .synthetic_hour import NIGHT_1AM, NIGHT_230AM


CHECK_LABELS = {
    'c1': '合约与加权日线 DKX 同向，MA144 未近挡',
    'c2': '加权日线与合约 MA20/55、MACD 共振',
    'c3': '加权总持仓单日变化 ≥ 0%',
    'c4': '已收盘触发通过且 MACD 动量过关',
    'c5': '结构止损合规且下一日线阻撑有 ≥ 3R 空间',
    'c6': '已核实未来 48 小时无高危事件，流动性达标',
}
RED_LINES = {
    'oi': '加权总持仓单日下降超过 1.2%',
    'ma144': '逆撞加权日线 MA144 的 2.2% 区间',
    'stretch': '收盘距 MA20 超过 2.3 倍均波幅',
    'dead_water': 'MA20/55 粘合且近四根振幅收窄',
    'window': '距离日盘或夜盘闭市 10–25 分钟，或距 ★4 事件不足 15 分钟',
}
A_ONLY = {'SA', 'SH', 'FG'}


def local_time(value):
    return beijing_index([value])[0]


@dataclass(frozen=True)
class Calendar:
    start: pd.Timestamp | None
    end: pd.Timestamp | None
    events: tuple

    @classmethod
    def from_payload(cls, payload):
        if payload is None:
            return cls(None, None, ())
        start, end = (local_time(payload[key]) for key in ('covered_from', 'covered_to'))
        if pd.isna(start) or pd.isna(end) or start >= end:
            raise ValueError('宏观日历覆盖开始时间必须早于结束时间')
        events = []
        for row in payload['events']:
            when = local_time(row['time'])
            known = local_time(row['known_at']) if row.get('known_at') else start
            if not start <= when <= end or pd.isna(known) or known > when:
                raise ValueError('宏观事件必须在日历覆盖内，且公布计划的时间不能晚于事件时间')
            if row['importance'] == 4:
                events.append((when, known, row['title']))
        return cls(start, end, tuple(sorted(events)))

    def assess(self, time):
        covered = self.start is not None and self.start <= time and time + pd.Timedelta(hours=48) <= self.end
        next_event = next(((when, title) for when, known, title in self.events if known <= time <= when), None)
        minutes = (next_event[0] - time).total_seconds() / 60 if next_event else None
        return covered, minutes, next_event[1] if next_event else None


def session_close(time, product):
    day = time.normalize()
    if 9 <= time.hour <= 15:
        return day + pd.Timedelta(hours=15)
    if time.hour >= 21 or time.hour < 4:
        if time.hour < 4:
            day -= pd.Timedelta(days=1)
        hours = 26.5 if product in NIGHT_230AM else 25 if product in NIGHT_1AM else 23
        return day + pd.Timedelta(hours=hours)
    return None


def _daily(raw, name, cutoff):
    frame = raw.copy()
    frame.index = beijing_index(frame.index)
    if not frame.index.equals(frame.index.normalize()):
        raise ValueError(f'{name}日线须以交易日标记')
    frame = frame.loc[frame.index + pd.Timedelta(hours=15) <= cutoff]
    clean = validate_market(frame, name, require_oi=False)
    # Missing or zero OI cannot prove a funding change.
    clean['close_oi'] = clean.close_oi.where(np.isfinite(clean.close_oi) & (clean.close_oi > 0))
    clean['volume'] = pd.to_numeric(frame['volume'], errors='coerce').reindex(clean.index)
    return daily_indicators(clean)


def _hours(raw, product, cutoff, quarters=None):
    frame = raw.copy()
    frame.index = beijing_index(frame.index)
    clean = validate_market(frame, product + ' 15m', require_oi=False)
    clean = clean.loc[clean.index + pd.Timedelta(minutes=15) <= cutoff]
    if clean.empty:
        raise ValueError(f'{product} 缺少已完成 15m K 线')
    return aggregate_trading_hours(clean, product, cutoff, execution_quarters=quarters)


def prepare_tracks(weighted_daily, weighted_quarter, contract_daily, contract_quarter, product, start, cutoff):
    weighted = _daily(weighted_daily, '加权', cutoff)
    contract = _daily(contract_daily, '合约', cutoff)
    weighted_hours = _hours(weighted_quarter, product, cutoff)
    quarters = {}
    full_hourly = hourly_indicators(_hours(contract_quarter, product, cutoff, quarters))
    full_hourly['weighted_close'] = weighted_hours.close.reindex(full_hourly.index)
    full_hourly['previous_weighted_close'] = full_hourly.weighted_close.shift()
    full_hourly['previous_contract_close'] = full_hourly.close.shift()
    hourly = full_hourly.loc[full_hourly.index >= start].copy()
    if hourly.empty:
        raise ValueError('指定区间没有已收盘的合约 60m K 线')
    if not hourly.weighted_close.notna().any():
        raise ValueError('加权与合约的已收盘 60m 行情没有重叠，无法双轨核对')
    for daily, prefix in ((weighted, 'weighted'), (contract, 'contract')):
        indices = align_daily(hourly.index, daily.index)
        available = daily.iloc[indices.clip(min=0)].set_axis(hourly.index)
        available.loc[indices < 0] = np.nan
        hourly[f'{prefix}_date'] = daily.index.take(indices.clip(min=0)).where(indices >= 0)
        for column in ('close', 'dkx', 'madkx', 'ma144', 'w_oi_pct', 'volume'):
            hourly[f'{prefix}_{column if column != "close" else "daily_close"}'] = available[column]
    # Day-session observations independently establish which sessions actually traded.
    observed = full_hourly.index.union(weighted_hours.index)
    days = observed[(observed.hour >= 9) & (observed.hour <= 15)].normalize()
    calendar = days.union(contract.index).union(weighted.index).unique().sort_values()
    prior = align_daily(hourly.index, calendar)
    expected = calendar.take(prior.clip(min=0)).where(prior >= 0)
    # A night session itself proves its opening date was a trading day.
    night = (hourly.index.hour >= 21) | (hourly.index.hour < 4)
    night_start = hourly.index.normalize() - pd.to_timedelta((hourly.index.hour < 4).astype(int), unit='D')
    hourly['expected_daily_date'] = expected.where(~night, night_start)
    hourly['trade_day'] = trading_days(hourly.index, calendar)
    # Nearest separate support/resistance candidates from the last 20 completed contract days.
    for label, column in (('highs', 'high'), ('lows', 'low')):
        windows = [tuple(contract[column].iloc[max(0, i - 19):i + 1])
                   for i in align_daily(hourly.index, contract.index)]
        hourly[label] = windows
    info = {'daily_warmup': int((weighted.index < start).sum()),
            'contract_daily_warmup': int((contract.index < start).sum()),
            'hourly_warmup': int((full_hourly.index < start).sum()),
            'unmatched_hours': int(hourly.weighted_close.isna().sum()), 'source_minutes': 15}
    return hourly, quarters, weighted, contract, info


def _direction(price, dkx, signal):
    return 1 if price > dkx > signal else -1 if price < dkx < signal else 0


def _nearest_space(bar, side, price, weighted_ma144, weighted_close):
    if weighted_close <= 0:
        return None
    boundary = weighted_ma144 * price / weighted_close
    levels = (*(bar.highs if side == 1 else bar.lows), boundary)
    return min((side * (level - price) for level in levels if side * (level - price) > 0), default=None)


def assess(bar, product, calendar, *, fill_time=None, fill_price=None):
    """Evaluate one confirmed bar. Optional fill inputs recheck price risk and event windows."""
    time, price = fill_time or bar.Index, bar.close if fill_price is None else fill_price
    covered, macro_minutes, macro_title = calendar.assess(time)
    close_at = session_close(time, product)
    close_minutes = (close_at - time).total_seconds() / 60 if close_at is not None else None
    red = dict.fromkeys(RED_LINES, False)
    red['window'] = ((close_minutes is not None and 10 <= close_minutes <= 25)
                     or (macro_minutes is not None and 0 <= macro_minutes <= 15))
    if not red['window'] and not covered:
        red['window'] = None
    side = 1 if bar.ma20 > bar.ma55 else -1 if bar.ma20 < bar.ma55 else 0
    required = {'加权 60m': bar.weighted_close, '加权日线 MA144': bar.weighted_ma144,
                '加权总持仓变化': bar.weighted_w_oi_pct, '加权日线 DKX': bar.weighted_dkx,
                '加权日线 MADKX': bar.weighted_madkx, '合约日线 DKX': bar.contract_dkx,
                '合约日线 MADKX': bar.contract_madkx, '60m MA55': bar.ma55,
                '60m 近 20 根均波幅': bar.avg20_rng}
    missing = [label for label, value in required.items() if not math.isfinite(value)]
    unknown_volume = not math.isfinite(bar.contract_volume) or bar.contract_volume <= 0
    if unknown_volume:
        missing.append('合约已收盘日成交量')
    if not covered:
        missing.append('未来 48 小时完整宏观日历')
    blocked = any(label in missing for label in required)
    if bar.contract_date != bar.expected_daily_date or bar.weighted_date != bar.expected_daily_date:
        missing.append('应已收盘交易日的双轨日线')
        blocked = True
    avg = bar.avg20_rng
    if not math.isfinite(avg) or avg <= 0:
        blocked = True
        if '60m 近 20 根均波幅' not in missing:
            missing.append('60m 近 20 根均波幅')
    ma144 = bar.weighted_ma144
    distance = (bar.weighted_close / ma144 - 1) * 100 if ma144 > 0 else math.nan
    red['oi'] = bool(bar.weighted_w_oi_pct < -1.2 - 1e-10) if math.isfinite(bar.weighted_w_oi_pct) else None
    red['ma144'] = bool(side and -2.2 - 1e-10 <= side * distance <= 1e-10) if math.isfinite(distance) else None
    red['stretch'] = bool(abs(price - bar.ma20) / avg > 2.3) if avg > 0 else None
    red['dead_water'] = bool(bar.dead_water) if math.isfinite(bar.ma55) and avg > 0 else None
    span = bar.high - bar.low
    wick = min(bar.open, bar.close) - bar.low if side == 1 else bar.high - max(bar.open, bar.close)
    extreme = bar.low if side == 1 else bar.high
    rejection = bool(side and span > 0 and avg > 0 and
                     (side * (bar.close - bar.open) >= 0.4 * span or wick >= 0.4 * span) and
                     any(abs(extreme - ma) <= 0.55 * avg and side * (bar.close - ma) > 0 for ma in (bar.ma20, bar.ma55)))
    cross = bool(side and bar.ma_cross_age <= 1)
    breakout = bool(side and side * (bar.previous_weighted_close - ma144) <= 0 < side * (bar.weighted_close - ma144)
                    and side * (bar.close - bar.previous_contract_close) > 0)
    weighted_direction = _direction(bar.weighted_daily_close, bar.weighted_dkx, bar.weighted_madkx)
    contract_direction = _direction(bar.contract_daily_close, bar.contract_dkx, bar.contract_madkx)
    aligned = side != 0 and side == weighted_direction
    macd_ok = bool(side * bar.hist > 0 or (aligned and side * bar.dif > 0))
    triggered = bool((rejection or cross or breakout) and macd_ok)
    stop = (min(bar.low3 - 0.25 * avg, price - 1.25 * avg) if side == 1
            else max(bar.high3 + 0.25 * avg, price + 1.25 * avg)) if side and avg > 0 else None
    risk = side * (price - stop) if stop is not None else None
    space = _nearest_space(bar, side, price, ma144, bar.weighted_close) if side and not blocked else None
    low_volume = unknown_volume or bar.contract_volume < 50_000
    checks = dict(zip(CHECK_LABELS, map(bool, (
        aligned and side == contract_direction and not red['ma144'],
        aligned and side * bar.dif > 0 and side * bar.hist > 0,
        bar.weighted_w_oi_pct >= 0,
        triggered,
        risk is not None and risk > 0 and not red['stretch'] and space is not None and space >= 3 * risk,
        covered and (macro_minutes is None or macro_minutes > 48 * 60) and not low_volume,
    ))))
    score = sum(checks.values())
    grade = 'A' if score >= 5 else 'B' if score >= 3 else 'C'
    reason = ('关键数据不足' if blocked else '触发红线' if any(red.values()) else
              '未确认进场信号' if not triggered else '评分不足' if grade == 'C' else
              '当前交易时段已结束' if close_minutes == 0 else
              '该品种只做 A 级顺势单' if grade == 'B' and product in A_ONLY else None)
    if reason:
        grade = 'C'
    return dict(time=bar.Index, grade=grade, score=score, direction=side, reason=reason, checks=checks, red_lines=red,
                missing=missing, price=price, stop=stop, risk=risk, space=space, low_volume=low_volume,
                calendar_covered=covered, macro_minutes=macro_minutes, macro_title=macro_title, close_minutes=close_minutes,
                distance=distance, basis=bar.close - bar.weighted_close, weighted_ma144=ma144,
                trigger='+'.join(label for label, state in (('拒绝', rejection), ('交叉', cross), ('MA144突破', breakout)) if state),
                ma20=bar.ma20, ma55=bar.ma55, avg20_rng=avg, w_oi_pct=bar.weighted_w_oi_pct,
                contract_volume=bar.contract_volume)
