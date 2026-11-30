"""Causal alignment of a separate daily MACD onto the selected trading bars."""
import numpy as np
import pandas as pd
from .bar_clock import BAR_END, bar_ends, beijing_index, daily_available_at


def seeded_ema(series, period):
    result = pd.Series(np.nan, index=series.index)
    values = series.dropna()
    if len(values) < period:
        return result
    start = values.index[period - 1]
    tail = series.loc[start:].astype(float)
    tail.iloc[0] = values.iloc[:period].mean()
    result.loc[start:] = tail.ewm(span=period, adjust=False).mean()
    return result


def align_daily_macd(bars, daily, period, market_type='futures', history_start=None, *, data_provider=None):
    if daily is None or daily.empty or 'Close' not in daily:
        raise ValueError('日线MACD过滤需要独立日线行情，日线取数失败，已停止本项回测')
    daily = daily.copy().sort_index()
    daily.index = beijing_index(daily.index)
    if daily.index.has_duplicates:
        raise ValueError('日线MACD行情日期重复，无法确认过滤状态')
    if history_start:
        first = beijing_index([history_start])[0]
        if daily.index.min() > first or first not in daily.index:
            raise ValueError('分析时的日线历史起点已超出行情窗口，请重新分析')
        daily = daily.loc[daily.index >= first]
    info = bars.attrs.get('data_info', {})
    decisions = bar_ends(bars, period, data_provider, market_type).as_unit('us')
    if (data_provider or info.get('provider')) == 'gm' and 'cache_status' in info and period not in ('daily', 'weekly'):
        # Legacy rows without an exact end cannot prove the current daily close was observable.
        labels = beijing_index(bars.index)
        daily_boundary = daily_available_at(labels, market_type)
        unknown = bars[BAR_END].isna().to_numpy() if BAR_END in bars else np.ones(len(bars), dtype=bool)
        crosses_close = unknown & (labels < daily_boundary) & (decisions >= daily_boundary)
        decisions = decisions.where(~crosses_close, daily_boundary - pd.Timedelta(microseconds=1))
    available_at = daily_available_at(daily.index, market_type).as_unit('us')
    daily = daily.loc[available_at <= decisions.max()]
    available_at = available_at[available_at <= decisions.max()]
    close = pd.to_numeric(daily.Close, errors='coerce')
    if not np.isfinite(close.to_numpy()).all() or (close <= 0).any():
        raise ValueError('日线MACD行情包含无效收盘价，无法计算过滤状态')
    if len(daily) < 34:
        raise ValueError('日线MACD预热不足：至少需要34根已完成日线，请扩大日线历史范围')
    dif = seeded_ema(close, 12) - seeded_ema(close, 26)
    dea = seeded_ema(dif, 9)
    source = pd.DataFrame({'available_at': available_at, 'daily_dif': dif.to_numpy(), 'daily_dea': dea.to_numpy(),
                           'daily_macd_date': daily.index.strftime('%Y-%m-%d')})
    queries = pd.DataFrame({'decision': decisions}).sort_values('decision', kind='stable')
    matched = pd.merge_asof(queries, source, left_on='decision', right_on='available_at',
                            direction='backward').set_axis(queries.index).sort_index()
    if not matched.daily_dea.notna().any():
        raise ValueError('所选行情范围内无已完成且预热充分的日线MACD数据')
    result = bars.copy()
    result['daily_dif'] = matched.daily_dif.to_numpy()
    result['daily_dea'] = matched.daily_dea.to_numpy()
    result['daily_macd_date'] = matched.daily_macd_date.to_numpy()
    info = dict(result.attrs.get('data_info', {}))
    info.update(daily_macd_history_start=str(daily.index.min()), macd_period='daily')
    info['note'] = (info.get('note', '') + ' MACD过滤使用同合约独立日线，只关联信号时已完成的日线；日线预热不足的信号不开仓。').strip()
    result.attrs['data_info'] = info
    return result
