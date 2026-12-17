"""Latest confirmed daily crossovers and trading-hour context for one index."""
import logging

import numpy as np
import pandas as pd

from .data_loader import fetch_data
from .synthetic_hour import synthesize_hour

logger = logging.getLogger(__name__)


def crossover(diff, times, dif=None, dea=None):
    # A touch is not a new crossover. Ignore the first observable direction.
    side = np.sign(diff.round(9)).replace(0, np.nan).ffill()
    direction = int(side.iloc[-1]) if pd.notna(side.iloc[-1]) else 0
    changes = np.flatnonzero(side.diff().abs().eq(2))
    info = dict(side=direction, age=None, time=None)
    if len(changes):
        i = int(changes[-1])
        info.update(age=len(side)-1-i, time=times[i])
        if dif is not None:
            info['zone'] = ('零轴上' if min(dif.iloc[i], dea.iloc[i]) > 0 else
                            '零轴下' if max(dif.iloc[i], dea.iloc[i]) < 0 else '跨零轴')
    return info


def daily_state(frame):
    if frame is None or len(frame) < 65:
        raise ValueError('已收盘日线不足 65 根')
    frame = frame.sort_index()
    c = frame.Close
    times = frame.index.strftime('%Y-%m-%d').tolist()
    fast, slow = c.rolling(20).mean(), c.rolling(55).mean()
    dif = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    dea = dif.ewm(span=9, adjust=False).mean()
    macd = crossover((dif-dea).iloc[34:], times[34:], dif.iloc[34:], dea.iloc[34:])
    ma = crossover(fast-slow, times)
    high = frame.High.shift().rolling(20).max()
    low = frame.Low.shift().rolling(20).min()
    breakout = np.flatnonzero((c > high) | (c < low))
    channel = None
    if len(breakout):
        i = int(breakout[-1])
        channel = dict(time=times[i], age=len(c)-1-i, side=1 if c.iloc[i] > high.iloc[i] else -1)
    chart = pd.DataFrame(dict(open=frame.Open, close=c, low=frame.Low, high=frame.High,
                              fast=fast, slow=slow, dif=dif, dea=dea)).tail(90).round(5)
    chart['time'] = times[-len(chart):]
    return dict(day=times[-1], close=float(c.iloc[-1]), ma=ma, macd=macd, channel=channel,
                chart=chart.astype(object).where(chart.notna(), None).to_dict('records'))


def hour_state(frame):
    if len(frame) < 56:
        raise ValueError('完整小时线不足 56 根')
    c = frame.Close
    fast, slow = c.rolling(20).mean(), c.rolling(55).mean()
    times = frame.bar_end.dt.strftime('%Y-%m-%d %H:%M').tolist()
    info = crossover(fast-slow, times)
    side = info['side']
    extreme = frame.Low.iloc[-1] if side == 1 else frame.High.iloc[-1]
    touches = []
    for period, avg in [(20, fast), (55, slow)]:
        level = avg.iloc[-2]
        if (side*(c.iloc[-2]-level) > 0 and side*(extreme-level) <= 0
                and side*(c.iloc[-1]-level) > 0):
            touches.append(f'MA{period}')
    return dict(**info, end=times[-1], close=float(c.iloc[-1]), touches=touches,
                fast=round(float(fast.iloc[-1]), 4), slow=round(float(slow.iloc[-1]), 4))


def scan_index(symbol, provider):
    opts = dict(symbol=symbol, data_provider=provider, data_source='weighted')
    daily = fetch_data(**opts, period='daily', data_length=400)
    result = daily_state(daily)
    try:
        source = fetch_data(**opts, period='15', data_length=560)
        hourly = synthesize_hour(source, symbol, provider=provider, source_minutes=15)
        result['hour'] = hour_state(hourly)
    except (ValueError, ConnectionError) as exc:
        result['hourError'] = str(exc)
    except Exception:
        logger.exception('Hourly scan failed for %s', symbol)
        result['hourError'] = '小时行情暂不可用'
    return dict(symbol=symbol, **result)
