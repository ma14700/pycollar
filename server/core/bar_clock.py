"""Separate chart labels from the time at which candle data becomes observable."""

import pandas as pd

BAR_END = 'bar_end'
BEIJING = 'Asia/Shanghai'


def beijing_index(values):
    index = pd.DatetimeIndex(values)
    if index.tz is not None:
        index = index.tz_convert(BEIJING).tz_localize(None)
    return index.as_unit('us')


def daily_available_at(days, market_type='futures'):
    # Keep a conservative daily boundary for products trading until 15:15.
    return beijing_index(days).normalize() + pd.Timedelta(hours=15, minutes=15 if market_type == 'futures' else 0)


def labels_bar_end(period, provider, hourly_mode=None):
    return period not in ('daily', 'weekly') and provider == 'akshare' and hourly_mode != 'trading_time'


def bar_ends(frame, period, data_provider=None, market_type='futures'):
    """Prefer recorded ends; legacy start-stamped bars use a nominal duration."""
    index = beijing_index(frame.index)
    if period in ('daily', 'weekly'):
        return daily_available_at(index, market_type)
    info = frame.attrs.get('data_info', {})
    provider = data_provider or info.get('provider')
    stamped_at_end = labels_bar_end(period, provider, info.get('hourly_mode'))
    fallback = index if stamped_at_end else index + pd.Timedelta(minutes=int(period))
    if BAR_END not in frame:
        return fallback
    ends = beijing_index(frame[BAR_END])
    if (ends.notna() & (ends < index)).any():
        raise ValueError('K 线结束时间早于行情时间标签')
    return ends.where(ends.notna(), fallback)


def trading_days(labels, calendar=(), market_type='futures'):
    """Map the night session to the next observed trading day, if available."""
    index = beijing_index(labels)
    if market_type != 'futures':
        return index.normalize()
    days = index.normalize()
    hours = index.hour
    night = (hours >= 21) | (hours < 4)
    if not night.any():
        return days
    base = days[night] - pd.to_timedelta((hours[night] < 4).astype(int), unit='D')
    observed = beijing_index(calendar).normalize().unique().sort_values()
    next_positions = observed.searchsorted(base, side='right')
    resolved = [observed[pos] if pos < len(observed) else day + pd.offsets.BDay(1)
                for day, pos in zip(base, next_positions)]
    result = days.to_numpy(copy=True)
    result[night] = pd.DatetimeIndex(resolved).to_numpy()
    return pd.DatetimeIndex(result)
