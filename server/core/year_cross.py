"""Calendar-year MA crossings, timestamped at the Beijing close."""
import numpy as np
import pandas as pd

from .data_loader import fetch_data
from .synthetic_hour import synthesize_hour


def annual_bars(hourly, year):
    close = hourly.Close
    fast = close.rolling(20).mean()
    slow = close.rolling(55).mean()
    # Equal averages retain the previous side until a strict crossing.
    side = np.sign((fast - slow).round(9)).replace(0, np.nan).ffill()
    change = side.diff()
    selected = hourly.bar_end.dt.year == year
    if not selected.any():
        raise ValueError('该年份没有可用的完整小时线，请切换年份或行情源')
    rows = []
    for i in np.flatnonzero(selected):
        row = hourly.iloc[i]
        rows.append(dict(time=row.bar_end.strftime('%Y-%m-%d %H:%M'),
                         ohlc=[row.Open, row.Close, row.Low, row.High],
                         fast=None if pd.isna(fast.iloc[i]) else round(fast.iloc[i], 5),
                         slow=None if pd.isna(slow.iloc[i]) else round(slow.iloc[i], 5),
                         cross='金叉' if change.iloc[i] == 2 else '死叉' if change.iloc[i] == -2 else None))
    return dict(bars=rows, warm=bool(np.flatnonzero(selected)[0] >= 55))


def year_cross(symbol, year, provider):
    start = pd.Timestamp(year, 1, 1)
    today = pd.Timestamp.now(tz='Asia/Shanghai').tz_localize(None)
    end = min(pd.Timestamp(year, 12, 31), today)
    options = (dict(data_length=10000) if provider == 'tqsdk' else
               dict(start_date=(start - pd.Timedelta(days=45)).strftime('%Y-%m-%d'),
                    required_start_date=start.strftime('%Y-%m-%d')))
    source = fetch_data(symbol, period='15', data_source='weighted', data_provider=provider,
                        end_date=end.strftime('%Y-%m-%d'), **options)
    hourly = synthesize_hour(source, symbol, provider=provider, source_minutes=15)
    return annual_bars(hourly, year)
