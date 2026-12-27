"""Wilder ATR seeded with the mean of the first period true ranges."""
import pandas as pd


def wilder_atr(bars, period):
    high, low = bars.High, bars.Low
    prev = bars.Close.shift()
    tr = pd.concat([high - low, (high - prev).abs(), (low - prev).abs()], axis=1).max(axis=1)
    seed = tr.iloc[period - 1:].copy()
    if len(seed):
        seed.iloc[0] = tr.iloc[:period].mean()
    return seed.ewm(alpha=1 / period, adjust=False).mean().reindex(bars.index)
