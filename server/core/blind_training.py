"""Offline snapshots for blind practice. All timestamps are local Shanghai time."""
import random
import numpy as np
import pandas as pd

from .synthetic_hour import synthesize_hour
from .tq_provider import fetch_tq_data, tq_symbol

WINDOW = 72
FORWARD = 6


def indicators(frame):
    d = frame[['Open', 'High', 'Low', 'Close', 'OpenInterest']].copy()
    c = d.Close
    for n in (20, 55, 144):
        d[f'ma{n}'] = c.rolling(n).mean()
    d['dif'] = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    d['dea'] = d.dif.ewm(span=9, adjust=False).mean()
    d['hist'] = 2 * (d.dif - d.dea)
    d['oiChange'] = d.OpenInterest.diff()
    return d


def classify(d, i, tolerance):
    """Scan only the closed prefix. Rejection of a recent level or a lookalike."""
    r = d.iloc[i]
    s = 1 if r.ma20 > r.ma55 else -1
    w = max(r.High - r.Low, 1e-9)
    lower = (min(r.Open, r.Close) - r.Low) / w
    upper = (r.High - max(r.Open, r.Close)) / w
    if max(lower, upper) < .4 - 1e-9:
        return None
    last = d.iloc[i-1]
    extreme = r.Low if s > 0 else -r.High
    hits = [k.upper() for k in ('ma20','ma55','ma144')
            if min(s*r.Close, s*last.Close) > s*last[k] >= extreme]
    for b in range(i-1, i-13, -1):
        zone = d.High.iloc[b-4:b] if s > 0 else -d.Low.iloc[b-4:b]
        edge = zone.max()
        if (zone.max()-zone.min() <= tolerance+1e-9 and abs(extreme-edge) <= tolerance+1e-9
                and (s*d.Close.iloc[b:i+1]).min() > edge):
            hits.append(f'平台 {s*edge:g}')
            break
    reasons = []
    if (last.ma20-last.ma55)*s <= 0 or r.ma20 == r.ma55:
        reasons.append('均线方向尚未连续确认')
    if (lower if s > 0 else upper) < .4-1e-9:
        reasons.append('顺势影线不足 40%')
    if not hits:
        reasons.append('未确认均线或平台回踩')
    if s*r['hist'] < s*last['hist'] < s*d['hist'].iat[i-2] < 0:
        reasons.append('反向 MACD 连续放大')
    return dict(signal='等' if reasons else ('多' if s > 0 else '空'),
                reason='，'.join(reasons) if reasons else '、'.join(hits)+' 试探后收回，顺势影线达标',
                upper=round(upper*100,1), lower=round(lower*100,1))


def candles(d):
    return d.round(5).to_dict('records')


def generate(symbol, count, used):
    code = symbol+'0'
    source = tq_symbol(code, 'weighted')
    raw = fetch_tq_data(code, '15', data_source='weighted', data_length=10000)
    days = fetch_tq_data(code, 'daily', data_source='weighted', data_length=900)
    hour = synthesize_hour(raw, code, source_minutes=15).set_index('bar_end')
    return build(symbol, source, hour, days, count, used)


def build(symbol, source, hour, days, count, used):
    h, d = indicators(hour), indicators(days.sort_index())
    spans = (h.High-h.Low).rolling(20).mean()
    ids = list(range(143+WINDOW-1, len(h)-FORWARD))
    random.shuffle(ids)
    buckets = {'等': [], '多': [], '空': []}
    for i in ids:
        t = h.index[i]
        if t in used:
            continue
        # Exclude the calendar day's bar until the evening session.
        j = d.index.searchsorted(t.normalize(), side='right' if t.hour >= 20 else 'left')
        if j < WINDOW+143:
            continue
        tolerance = 2.0 if symbol == 'JM' else round(float(spans.iat[i])*.15, 5)
        ref = classify(h, i, tolerance)
        if not ref or len(buckets[ref['signal']]) >= count:
            continue
        buckets[ref['signal']].append((i,j,ref,tolerance))
        if all(len(v) == count for v in buckets.values()):
            break
    samples = []
    while len(samples) < count and any(buckets.values()):
        options = [key for key, pool in buckets.items() if pool]
        key = random.choice(options)
        i,j,ref,tolerance = buckets[key].pop()
        past = h.iloc[i-WINDOW+1:i+1]
        daily = d.iloc[j-WINDOW:j]
        future = h.iloc[i+1:i+1+FORWARD]
        if any(not np.isfinite(f.to_numpy()).all() for f in (past,daily,future)):
            raise ValueError('行情含缺失值，无法生成可靠题目')
        samples.append((h.index[i].to_pydatetime(), dict(
            version=1, source=source, tolerance=tolerance,
            hour=candles(past), daily=candles(daily), future=candles(future), reference=ref,
            dates=[str(t)[:16] for t in h.index[i-WINDOW+1:i+1+FORWARD]],
            dailyDates=[str(t.date()) for t in daily.index])))
    return samples
