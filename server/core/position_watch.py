"""Read-only monitoring for a manually recorded futures fill, in Beijing time."""
from math import ceil
from hashlib import sha256
import pandas as pd

from .atr import wilder_atr
from .bar_clock import beijing_index, trading_days
from .constants import FUTURES_MULTIPLIERS
from .data_loader import fetch_data
from .market_cache import MarketCache, COLUMNS
from .synthetic_hour import synthesize_hour, trading_hour_windows
from .strategy_stage_guard import (guard_update, VirtualGuard, MA20MA55StageGuardStrategy, MA20MA55StageGuardCStrategy,
                                   MA20MA55StageGuardC1Strategy, MA20MA55StageGuardC2Strategy,
                                   MA20MA55StageGuardCATRBalancedStrategy)

WATCH_DEFAULTS = {
    'C1+': MA20MA55StageGuardC1Strategy.params, 'C2+': MA20MA55StageGuardC2Strategy.params,
    'C-ATR均衡': MA20MA55StageGuardCATRBalancedStrategy.params,
    'A': MA20MA55StageGuardStrategy.params, 'C': MA20MA55StageGuardCStrategy.params,
    'C1': MA20MA55StageGuardC1Strategy.params, 'C2': MA20MA55StageGuardC2Strategy.params,
}



def load_minutes(symbol, provider, start, required, local_only=False):
    if local_only:
        return MarketCache().latest_minutes(provider, symbol, start), True
    try:
        return fetch_data(symbol, period='5', data_provider=provider, data_source='main',
                          start_date=start, cache_contract=True, required_start_date=required), False
    except Exception:
        cached = MarketCache().latest_minutes(provider, symbol, start)
        if cached is None:
            raise
        return cached, True


def chart_start(symbol, now):
    end = min(now, pd.Timestamp('20'+symbol[-4:]+'01'))
    return str((end-pd.Timedelta(days=240)).date())


def watch_hours(raw, symbol, provider, now):
    # Include corrections to historical prices, even when the last timestamp is unchanged.
    raw = raw.copy()
    raw.index = beijing_index(raw.index)
    raw = raw.loc[raw.index + pd.Timedelta(minutes=5) <= now]
    if raw.empty:
        raise ValueError('没有已完成的5分钟线')
    digest = sha256(raw.index.as_unit('ns').asi8.tobytes())
    digest.update(raw[COLUMNS].to_numpy(dtype='float64').tobytes())

    def build():
        bars = synthesize_hour(raw, symbol, 'futures', provider, now)
        return [bars.index.as_unit('ns').asi8.tolist(), bars.bar_end.array.as_unit('ns').asi8.tolist(), bars[COLUMNS].values.tolist()]

    starts, ends, values = MarketCache().derived(
        f'watch-hour-v1:{provider}:{symbol}', digest.hexdigest(), build)
    bars = pd.DataFrame(values, columns=COLUMNS, index=pd.to_datetime(starts, unit='ns'))
    bars['bar_end'] = pd.to_datetime(ends, unit='ns')
    return bars


def macd(close):
    dif = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    return dif, dif.ewm(span=9, adjust=False).mean()


def last_scheduled_close(symbol, now):
    """Last scheduled five-minute close, excluding weekends (not holiday-adjusted)."""
    closes = []
    for start, _, sections in trading_hour_windows(now-pd.Timedelta(days=4), now, symbol):
        day = start - pd.Timedelta(hours=3)
        if day.weekday() >= 5:
            continue
        for left, right in sections:
            end = min(right, now.floor('5min'))
            if end > left:
                closes.append(end)
    return max(closes)


def trading_hour_start(time, symbol):
    return next((start for start, _, sections in trading_hour_windows(time, time, symbol)
                 if any(a <= time < b for a, b in sections)), None)


def daily_prefix(symbol, provider, before, local_only=True):
    """Completed contract days strictly before the first selectable trading day."""
    cutoff = pd.Timestamp(before).normalize()
    start = str((cutoff-pd.Timedelta(days=400)).date())
    if local_only:
        daily = MarketCache().latest_candles(provider, symbol, start, 'daily')
    else:
        daily = fetch_data(symbol, period='daily', data_provider=provider, data_source='main',
                           start_date=start, end_date=str(cutoff.date()), cache_contract=True)
    if daily is None or daily.empty:
        return []
    daily = daily.copy()
    daily.index = beijing_index(daily.index).normalize()
    past = daily.loc[daily.index < cutoff].sort_index().tail(200)
    return [[t.strftime('%Y-%m-%d'), *values] for t, values in
            zip(past.index, past[['Open','Close','Low','High']].values.tolist())]


def watch_chart(symbol, provider, local_only=False, *, saved_until=None, entry_time=None, live=False):
    now = pd.Timestamp(saved_until) if saved_until else pd.Timestamp.now(tz='Asia/Shanghai').tz_localize(None)
    # Rolling feeds may have fewer than 240 days. Only require recent coverage;
    # validate actual indicator warmup separately below.
    end = min(now, pd.Timestamp('20'+symbol[-4:]+'01'))
    required = str((end - pd.Timedelta(days=10)).date())
    start = chart_start(symbol, now)
    if entry_time:
        start = min(start, str((pd.Timestamp(entry_time)-pd.Timedelta(days=165)).date()))
    raw, cached = load_minutes(symbol, provider, start, required, local_only)
    if raw is None:
        if saved_until:
            raise ValueError('本地行情缺少开仓时段，请先刷新原合约行情')
        return None
    if saved_until or live:
        raw = raw.copy()
        raw.index = beijing_index(raw.index)
        raw = raw.loc[raw.index+pd.Timedelta(minutes=5) <= now].sort_index()
        if saved_until and (raw.empty or raw.index[-1]+pd.Timedelta(minutes=5) < now):
            raise ValueError('本地行情未覆盖保存时刻，请先刷新原合约行情')
    try:
        bars = watch_hours(raw, symbol, provider, now)
    except ValueError:
        if local_only and not saved_until:
            return None
        raise
    confirmed = bars.bar_end.iloc[-1] if len(bars) else None
    if (saved_until or live) and confirmed is not None and confirmed < now:
        # A saved five-minute stop can fall inside an unfinished hour. Draw only
        # its observed portion and never attach that fill to the preceding hour.
        last = raw.index[-1]
        if last >= confirmed:
            opening = trading_hour_start(last, symbol)
            if opening is None or opening not in raw.index:
                raise ValueError('未完成小时线缺少起始行情，无法回看')
            tail = raw.loc[opening:]
            bars.loc[opening, ['Open','Close','Low','High','bar_end']] = [
                tail.Open.iloc[0], tail.Close.iloc[-1], tail.Low.min(), tail.High.max(), last+pd.Timedelta(minutes=5)]
    if len(bars) <= 145:
        if local_only and not saved_until:
            return None
        raise ValueError('合约历史不足146根小时线，请换合约或行情源')
    if entry_time:
        entry = pd.Timestamp(entry_time)
        opening = trading_hour_start(entry, symbol)
        if opening not in bars.index[145:] or entry >= bars.at[opening, 'bar_end']:
            raise ValueError('本地行情缺少开仓时段，请先刷新原合约行情')
    dif, dea = macd(bars.Close)
    averages = [bars.Close.rolling(n).mean() for n in (20,55,144)]
    indicators = pd.concat([*averages, dif, dea, 2*(dif-dea), wilder_atr(bars, 14)], axis=1)
    rows = pd.concat([bars[['Open','Close','Low','High']], indicators.round(4)], axis=1).iloc[145:]
    latest = beijing_index(raw.index) + pd.Timedelta(minutes=5)
    updated = latest[latest <= now].max()
    # Include the warmup prefix so the first visible hours already have daily context.
    daytime = bars.index[(bars.index.hour >= 9) & (bars.index.hour < 16)]
    days = trading_days(bars.index, daytime)
    return dict(cached=cached, updated=updated.strftime('%Y-%m-%d %H:%M'),
                symbol=symbol, provider=provider, daily_prefix=daily_prefix(symbol, provider, days[145]),
                trading_dates=days.strftime('%Y-%m-%d').tolist(),
                hour_ends=bars.bar_end.dt.strftime('%Y-%m-%d %H:%M').tolist(),
                warmup=bars[['Open','Close','Low','High']].iloc[:145].values.tolist(),
                current=bool(updated >= last_scheduled_close(symbol, now)),
                confirmed=confirmed.strftime('%Y-%m-%d %H:%M'),
                bars=[[t, *values] for t, values in zip(rows.index.strftime('%Y-%m-%d %H:%M'), rows.values.tolist())])


class FillMismatch(ValueError):
    """A manually entered fill cannot be reconciled with the recorded quotes."""


def check_fill(raw, entry, price, now, symbol):
    """Resolve a chart's hour label without changing a precise manual timestamp."""
    start = entry.floor('5min')
    end = start + pd.Timedelta(minutes=5)
    if now < end:
        return
    index = beijing_index(raw.index)
    if start not in index:
        raise ValueError('尚无成交时段的5分钟行情，请刷新行情后再核对。')
    row = raw.iloc[index.get_loc(start)]
    if row.Low <= price <= row.High:
        return start if entry == start and row.Open != price else None
    # Restrict inference to the selected trading hour, including split sessions.
    for opening, _, sections in trading_hour_windows(entry, entry, symbol):
        if opening != entry:
            continue
        for left, right in sections:
            matches = index[(index >= left) & (index < right)
                            & (index + pd.Timedelta(minutes=5) <= now)
                            & (raw.Low.to_numpy() <= price) & (raw.High.to_numpy() >= price)]
            if len(matches):
                return matches.min()
        break
    raise FillMismatch(
        f'成交价 {price:g} 不在 {start:%Y-%m-%d %H:%M}–{end:%H:%M} 的行情范围'
        f' {row.Low:g}–{row.High:g} 内。请核对成交时间和价格，行情更新后会自动重算。')


def watch_position(symbol, provider, entry_time, price, side, lots, strategy, tick, reentered=False, local_only=False, live=False):
    now = pd.Timestamp.now(tz='Asia/Shanghai').tz_localize(None)
    entry = pd.Timestamp(entry_time)
    if entry > now:
        raise ValueError('开仓时间不能晚于北京时间当前时刻')
    start = min(chart_start(symbol, now), str((entry-pd.Timedelta(days=165)).date()))
    raw, cached = load_minutes(symbol, provider, start, str(entry.date()), local_only)
    if raw is None or raw.empty:
        raise ValueError('本地尚无该合约行情')
    estimate = check_fill(raw, entry, price, now, symbol) if live and trading_hour_start(entry, symbol) is not None else None
    bars = watch_hours(raw, symbol, provider, now)
    if estimate is not None:
        # Only the move from fill to close is known to be post-fill. Keep the
        # original hourly bars for ATR and indicator calculations.
        raw = raw.copy()
        raw.index = beijing_index(raw.index)
        close = raw.at[estimate, 'Close']
        raw.loc[estimate, ['Open','High','Low']] = [price,max(price,close),min(price,close)]
        entry = estimate
    result = replay(raw, symbol, provider, entry, price, side, lots, strategy, tick, reentered, now, bars,
                    estimated=estimate is not None)
    if live:
        result['cached'] = cached
        result['current'] = pd.Timestamp(result['updated']) >= last_scheduled_close(symbol, now)
    if estimate is not None:
        result['estimated_fill'] = dict(start=estimate.strftime('%Y-%m-%d %H:%M'),
                                        end=(estimate+pd.Timedelta(minutes=5)).strftime('%Y-%m-%d %H:%M'))
        result['events'][0]['detail'] += ' 按首次覆盖成交价的5分钟线估算，该段只核对成交价至收盘价的变动。'
    if cached and not local_only:
        result['notes'].insert(0, '行情源更新失败，以下仅为本地缓存回放。')
    return result


def replay(raw, symbol, provider, entry, price, side, lots, strategy, tick, reentered, now, bars=None, *, estimated=False):
    params = WATCH_DEFAULTS[strategy]
    scaled = hasattr(params, "guard_atr")
    product = symbol.rstrip('0123456789')
    if product not in FUTURES_MULTIPLIERS:
        raise ValueError('未知合约乘数，请核对品种')
    if raw is None or raw.empty:
        raise ValueError('没有可用的合约行情')
    raw = raw.copy()
    raw.index = beijing_index(raw.index)
    raw = raw.sort_index().loc[lambda df: df.index + pd.Timedelta(minutes=5) <= now]
    first = trading_hour_start(entry, symbol)
    if first is None or (first.weekday() >= 5 and first.hour >= 9):
        raise ValueError('开仓时间不在该合约交易时段，请按北京时间填写实际成交时间')
    if bars is None:
        bars = synthesize_hour(raw, symbol, 'futures', provider, now)
    j = bars.index.searchsorted(first)
    if j < 145:
        raise ValueError('开仓前不足145根完整60分钟线，请切换行情源或核对合约')
    if (j < len(bars) and bars.index[j] != first) or (first not in raw.index and now >= first + pd.Timedelta(minutes=5)):
        raise ValueError('找不到开仓时段行情，请核对合约、日期和夜盘所属自然日')
    atr_series = wilder_atr(bars, params.atr_period)
    atr = float(atr_series.iloc[j-1])
    if not atr > 0:
        raise ValueError('信号 ATR 无效')
    distance = ceil(params.sl_atr*atr/tick)*tick
    guard_pct = params.guard_atr * atr / price * 100 if scaled else params.guard_pct
    trail_pct = params.trail_atr * atr / price * 100 if scaled else params.trail_activate_pct
    guard_fraction, activation = guard_pct / 100, trail_pct / 100
    guard_label = f'{params.guard_atr:g} ATR' if scaled else f'{guard_pct:g}%'
    trail_label = f'{params.trail_atr:g} ATR' if scaled else f'{trail_pct:g}%'
    big_label = f'{params.big_atr:g} × 当根ATR' if scaled else f'{params.big_candle_pct:g}%'
    initial = round(price-side*distance, 8)
    level, best, big = side*initial, 0., float('-inf')
    close = bars.Close
    dif, dea = macd(close)
    hist = (dif-dea).values
    fast = close.rolling(20).mean()
    gap = fast-close.rolling(55).mean()

    def cross(diff):
        prior = diff.where(diff != 0).ffill().shift()
        return ((diff > 0) & (prior < 0)).astype(int) - ((diff < 0) & (prior > 0)).astype(int)

    main, retry = cross(gap).values, cross(fast-close.rolling(144).mean()).values
    stamp = lambda dt: dt.strftime('%Y-%m-%d %H:%M')
    bound = '低' if side > 0 else '高'
    source = ''
    source_time = None
    events = [dict(time=stamp(entry), action='开仓 · 初始止损', price=initial,
                   detail=f'开{("多" if side > 0 else "空")} {price:g}，前一根 ATR14 {atr:.4f}，按最小价位 {tick:g} 向上取整为 {distance:g} 点。')]
    notes = []
    # A five-minute candle overlapping a manual fill cannot order its extremes.
    cut = entry.ceil('5min')
    if cut != entry:
        notes.append('成交所在的5分钟线无法区分成交前后，已跳过该段触价和浮盈，请人工核对。')
    if first != entry:
        notes.append('盘中开仓按上一根完整小时线取 ATR。首根大K线和指标仍按整根计算。')
    if main[j-1] != side and not reentered:
        notes.append('开仓前一根没有同向 MA20/55 新交叉，按手动成交跟踪。')
    if reentered and (retry[j-1] != side or side*gap.iloc[j-1] <= 0):
        notes.append('开仓前未确认同向 MA144 重入信号，按手动成交跟踪。')
    if len(raw) and last_scheduled_close(symbol, now)-raw.index[-1] > pd.Timedelta(minutes=20):
        notes.append('行情落后常规交易时段超过15分钟，可能节假日休市或数据延迟。请核对行情截止时间。')
    reason, status = '初始止损', '持仓'
    wait_at = None
    pending_at = pending_reason = None
    trail = []
    exit_info = None
    adverse = bars.Low if side > 0 else bars.High
    direction = '多' if side > 0 else '空'
    virtual = None
    virtual_time = None
    actual_level = level
    virtual_active = False
    for i in range(j, len(bars)+1):
        partial = i == len(bars)
        start = bars.index[i] if not partial else max(first, bars.bar_end.iloc[-1])
        if wait_at is not None:
            if partial:
                break
            if main[i]:
                status = '原方向结束，等待新开仓'
            elif i > wait_at and retry[i] == side and side*gap.iloc[i] > 0:
                status = '出现重入信号 · 下一根开盘' + direction
                pending_at = bars.bar_end.iloc[i]
            else:
                continue
            events.append(dict(time=stamp(bars.bar_end.iloc[i]), action=status, price=None,
                               detail='MA20/55 已反叉，取消原方向重入。' if main[i] else 'MA20/55 仍同向，MA20/144 新交叉，允许重入一次。'))
            break
        if exit_info is not None:
            break
        if strategy in ('C1+', 'C2+') and i > j and main[i-1] == side and virtual is None:
            # Never apply a new guard to earlier extremes of its own signal bar.
            signal_bar = stamp(bars.index[i-1])
            virtual_time = stamp(bars.bar_end.iloc[i-1])
            signal_close = float(close.iloc[i-1])
            virtual = VirtualGuard(side, signal_close, float(atr_series.iloc[i-1]), tick)
            if virtual.level > level:
                level, reason, virtual_active = virtual.level, virtual.reason, True
            events.append(dict(time=virtual_time, action=f'{strategy} 同向交叉 · 双重保护生效',
                               price=round(side*level, 8), kind='guard', bar_time=signal_bar,
                               detail=f'{signal_bar} 起的60分钟线收盘确认，按收盘价虚拟开仓 {signal_close:g}，下根起检查触价。信号 ATR14 {atr_series.iloc[i-1]:.4f}，'
                                      f'虚拟保护 {side*virtual.level:g}，原单保护 {side*actual_level:g}。不加仓。'))
        stop = round(side*level, 8)
        if not partial:
            trail.append([stamp(start), stop])
        if partial or (i == j and (entry != first or estimated)):
            part = raw.loc[max(start, cut):]
            if not partial:
                part = part.loc[part.index < bars.bar_end.iloc[i]]
            if part.empty:
                if partial:
                    break
                # No complete post-fill 5m candle. Only the hour close is known.
                hit_low = hit_high = None
            else:
                hit_low, hit_high = part.Low.min(), part.High.max()
        else:
            hit_low, hit_high = bars.Low.iloc[i], bars.High.iloc[i]
        if hit_low is not None and (hit_low <= stop if side > 0 else hit_high >= stop):
            part = raw.loc[max(start, cut):]
            hit = part.loc[part.Low <= stop if side > 0 else part.High >= stop].index[0]
            fill = side * min(side*stop, side*float(raw.at[hit,'Open']))
            exit_info = dict(time=stamp(hit), price=fill, reason=('虚拟'+reason if virtual_active else reason))
            hit_price = raw.at[hit, 'Low' if side > 0 else 'High']
            mode = '跳空越线，按开盘价' if fill != stop else '按保护价'
            events.append(dict(time=stamp(hit), action=exit_info['reason']+'触线 · 核对平仓', price=fill,
                               detail=f'5分钟线最{bound} {hit_price:g}，触及保护价 {stop:g}，{mode}模拟平仓 {fill:g}。'))
            status = '已触线，等待新交叉'
            if params.reenter_after_stop and not reentered and reason in ('成本保护', '结构止盈'):
                status, wait_at = '等待重入', i
            if partial:
                break
        if partial:
            break
        at = stamp(bars.bar_end.iloc[i])
        if main[i] == -side:
            if exit_info is None:
                pending_at, pending_reason = bars.bar_end.iloc[i], '均线反叉'
                status = '反叉 · 下一根开盘平仓并反手'
            else:
                status = '已离场 · 出现反向交叉'
            events.append(dict(time=at, action=status, price=None, detail='60分钟 MA20/55 收盘确认反向交叉。'))
            break
        if exit_info is not None:
            continue
        row = bars.iloc[i]
        before = best
        previous = close.iloc[i-1]
        big_pct = params.big_atr * atr_series.iloc[i] / previous * 100 if scaled else params.big_candle_pct
        qualified = side*(row.Close-previous) >= previous*(big_pct/100)
        if qualified:
            source_time = stamp(start)
            source = (f'{stamp(start)} 起的60分钟线，前收 {previous:g} → 本收 {row.Close:g}，'
                      f'含跳空 {100*(row.Close-previous)/previous:+.2f}%，取最{bound} {adverse.iloc[i]:g}')
        best, big, actual_level, change = guard_update(
            side, price, actual_level, best, big, (row.Open, row.High, row.Low, row.Close),
            hist[i], hist[i-1], adverse.iloc[i-3:i], previous_close=close.iloc[i-1],
            favorable_price=row.Close if hit_low is None else (hit_high if side > 0 else hit_low),
            guard_pct=guard_pct, trail_activate_pct=trail_pct, big_candle_pct=big_pct)
        if virtual:
            virtual.advance((row.Open, row.High, row.Low, row.Close), hist[i], hist[i-1],
                            adverse.iloc[i-3:i], previous_close=previous,
                            trail_activate_pct=params.trail_activate_pct, big_candle_pct=params.big_candle_pct)
        target = max(actual_level, virtual.level) if virtual else actual_level
        if target <= level:
            change = None
        else:
            virtual_active = bool(target > actual_level)
            if virtual_active:
                change = virtual.reason
            level = target
        for fraction, label in ((guard_fraction, f'达到{guard_label} · 停止新增MACD保护'), (activation, f'达到{trail_label} · 启动结构跟踪')):
            if before < price*fraction <= best:
                threshold = price+side*ceil(price*fraction/tick)*tick
                detail = f'触发价 {threshold:g}，持仓最有利价 {price+side*best:g}，浮盈 {best/price:.2%}。'
                if fraction == activation and not source:
                    detail += '尚无合格同向大K线，等待收盘确认。'
                events.append(dict(time=at, action=label, price=round(threshold, 8), detail=detail,
                                   kind='activation' if fraction == activation else 'breakeven', bar_time=stamp(start)))
        if best >= price*activation and source and (qualified or before < price*activation) and change != '结构止盈':
            events.append(dict(time=at, action='结构价未收紧', price=round(side*level, 8),
                               detail=source+'，未优于现有保护价，保持不变。'))
        if change:
            reason = change
            basis = {'结构止盈': source, '成本保护': '达到保本条件，取开仓价',
                     'MACD保护': f'MACD 反叉，取此前三根60分钟线的最{bound}价'}[change]
            effective = stamp(bars.index[i+1])+' 起' if i+1 < len(bars) else '下一根开盘起'
            if virtual_active:
                basis = f'虚拟开仓 {virtual.entry:g}，虚拟{change}收紧保护'
            events.append(dict(time=at, action=('虚拟' if virtual_active else '')+change+' · 下根生效', price=round(side*level, 8),
                               kind='trail' if change == '结构止盈' else 'guard', bar_time=stamp(start),
                               source_time=source_time if change == '结构止盈' else None,
                               detail=f'{basis}。保护价 {stop:g} → {side*level:g}，{effective}生效。'))
            if side*row.Close <= level:
                pending_at, pending_reason = bars.bar_end.iloc[i], reason
                status = '收盘已越过新保护价 · 下一根开盘平仓'
                events.append(dict(time=at, action=status, price=None, detail=f'本收 {row.Close:g} 已越过保护价 {side*level:g}。'))
                break
    if pending_at is not None and raw.index[-1] >= pending_at:
        if pending_reason is not None:
            following = raw.loc[pending_at:]
            why = pending_reason
            exit_info = dict(time=stamp(following.index[0]), price=float(following.Open.iloc[0]), reason=why)
            events.append(dict(time=exit_info['time'], price=exit_info['price'], action=why+' · 开盘平仓',
                               detail='按信号确认后的首根5分钟线开盘价模拟平仓。'))
        status = '历史信号已出现 · 请核对成交记录'
    last = raw.iloc[-1]
    return dict(status=status, reason=reason, exit=exit_info, stop=round(side*level, 8) if exit_info is None and pending_at is None else None,
                dual=dict(time=virtual_time, signal_bar=signal_bar, entry=virtual.entry, actual=side*actual_level,
                          virtual=side*virtual.level, active=virtual_active) if virtual else None,
                last_protection=round(side*level, 8), reference5=round(price+side*ceil(price*.05/tick)*tick, 8),
                initial=initial, atr=atr, best=best, events=events, notes=notes, multiplier=FUTURES_MULTIPLIERS[product],
                last=float(last.Close), updated=stamp(raw.index[-1]+pd.Timedelta(minutes=5)),
                confirmed=stamp(bars.bar_end.iloc[-1]), signal=stamp(bars.bar_end.iloc[j-1]),
                guard=round(price+side*ceil(price*guard_fraction/tick)*tick, 8),
                trail_activate_pct=trail_pct, big_candle_pct=None if scaled else params.big_candle_pct,
                guard_label=guard_label, trail_label=trail_label, big_label=big_label,
                trail=round(price+side*ceil(price*activation/tick)*tick, 8),
                bars=[[stamp(t), r.Open, r.Close, r.Low, r.High] for t,r in bars.iloc[j-24:].iterrows()],
                stops=trail)
