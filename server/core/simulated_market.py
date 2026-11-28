"""Provide completed historical candles for a manually controlled replay."""
import numpy as np
import pandas as pd
from .data_loader import fetch_data, fetch_futures_data
from .market_cache import is_contract
from .constants import get_multiplier
from .contract_backtest import contract_window
from .gm_provider import DAILY_HISTORY_DAYS
from .synthetic_hour import trading_hour_windows

WEIGHTED_REPLAY_HISTORY_WEEKS = 156
CONTRACT_DAILY_WARMUP_DAYS = 730


def _replay_scope(symbol, start_date, data_provider, data_source):
    if data_provider not in ('tqsdk', 'akshare', 'gm'):
        raise ValueError('不支持的行情供应商')
    if data_source not in ('main', 'weighted'):
        raise ValueError('不支持的合约口径')
    window = contract_window(symbol[-4:]) if is_contract(symbol) else None
    if window and data_provider == 'akshare':
        raise ValueError('模拟具体合约请使用天勤或掘金行情')
    if window and data_source != 'main':
        raise ValueError('具体合约不能使用加权指数口径')
    if data_provider == 'akshare' and data_source == 'weighted':
        raise ValueError('新浪来源暂不支持模拟加权指数，请选择天勤或掘金')
    if window and not start_date:
        start_date = window['start_date']
    try:
        if not start_date:
            raise ValueError
        start = pd.Timestamp(start_date)
        if pd.isna(start):
            raise ValueError
        if start.tzinfo is not None:
            start = start.tz_convert('Asia/Shanghai').tz_localize(None)
    except (ValueError, TypeError, OverflowError):
        raise ValueError('开始日期无效') from None
    if window and start.normalize() > pd.Timestamp(window['end_date']):
        raise ValueError(f"开始日期不能晚于合约窗口结束日期 {window['end_date']}")
    return start, window


def _replay_hour_slots(index, symbol, data_provider):
    # Sina marks the end of each 5-minute bar. Use its start only to assign the bar to a slot.
    starts = index - pd.Timedelta(minutes=5) if data_provider == 'akshare' else index
    slots = []
    for start, _, sections in trading_hour_windows(starts[0], starts[-1], symbol):
        ranges = []
        for left, right in sections:
            first, stop = starts.searchsorted([left, right]).tolist()
            if first < stop:
                ranges.append([first, stop])
        if ranges:
            slots.append({'date': start.strftime('%Y-%m-%d %H:%M:%S'), 'ranges': ranges})
    return slots


def load_replay_market(symbol, start_date=None, synthesize_60=False, data_provider='tqsdk', data_source='main', period='60'):
    if period not in ('5', '60'):
        raise ValueError('模拟回放仅支持5分钟或60分钟')
    synthesize_60 = synthesize_60 and period == '60'
    start, window = _replay_scope(symbol, start_date, data_provider, data_source)
    # GM's default rolling window is relative to today; request pre-start data
    # explicitly so historical replays retain the same indicator warmup.
    fetch_start = (start - pd.Timedelta(days=120)).strftime('%Y-%m-%d') if data_provider == 'gm' else None
    end_date = window['end_date'] if window else None
    if data_provider == 'akshare' and not synthesize_60 and not window:
        # Strict mode prevents a failed minute request silently becoming daily data.
        df = fetch_futures_data(symbol, period=period, data_source=data_source, strict=True)
    else:
        df = fetch_data(symbol, period=period, market_type='futures', data_provider=data_provider,
                        data_source=data_source, cache_contract=bool(window), start_date=fetch_start,
                        end_date=end_date, required_start_date=start.strftime('%Y-%m-%d'), synthesize_60=synthesize_60)
    if df is None or df.empty:
        raise ValueError(f'未获取到已完成的{period}分钟行情')
    df = df.copy()
    df.index = pd.DatetimeIndex(pd.to_datetime(df.index))
    if df.index.tz is not None:
        df.index = df.index.tz_convert('Asia/Shanghai').tz_localize(None)
    df = df.sort_index()
    # Sina's raw minute timestamps denote bar ends. Exclude an unfinished bar.
    if data_provider == 'akshare' and not synthesize_60:
        now = pd.Timestamp.now(tz='Asia/Shanghai').tz_localize(None)
        df = df.loc[df.index <= now].copy()
    if window:
        df = df.loc[df.index < pd.Timestamp(window['end_date']) + pd.Timedelta(days=1)].copy()
    if df.empty:
        raise ValueError(f'所选时间范围没有已完成的{period}分钟行情')
    if df.index.hasnans or df.index.has_duplicates:
        raise ValueError('行情时间缺失或重复，无法模拟')
    cols = ['Open','High','Low','Close']
    if any(col not in df for col in cols):
        raise ValueError('行情缺少开高低收价格')
    prices = df[cols].apply(pd.to_numeric, errors='coerce')
    if not np.isfinite(prices.to_numpy()).all() or (prices <= 0).any().any():
        raise ValueError('行情含有无效价格，无法模拟')
    if ((prices.High < prices[['Open','Close','Low']].max(axis=1)) | (prices.Low > prices[['Open','Close','High']].min(axis=1))).any():
        raise ValueError('行情高低价关系异常')
    first = int(df.index.searchsorted(start, side='left'))
    if first >= len(df):
        raise ValueError('开始日期之后没有已完成的行情，请选择更早的日期')
    info = df.attrs.get('data_info', {})
    if first == 0 and df.index[0] > start + pd.Timedelta(days=7) and not info.get('history_complete'):
        raise ValueError(f"行情未覆盖所选日期，最早可用时间为 {df.index[0]}；请改选日期或切换K线口径")
    close = prices.Close
    ma20 = close.rolling(20, min_periods=20).mean()
    ma55 = close.rolling(55, min_periods=55).mean()
    ma144 = close.rolling(144, min_periods=144).mean()
    dif = close.ewm(span=12, adjust=False, min_periods=12).mean() - close.ewm(span=26, adjust=False, min_periods=26).mean()
    dea = dif.ewm(span=9, adjust=False, min_periods=9).mean()
    macd = (dif-dea)*2
    def numbers(series):
        return [float(x) if pd.notna(x) and np.isfinite(x) else None for x in series]
    return {'symbol':symbol, 'start_index':first, 'multiplier':get_multiplier(symbol),
            'analysis_window': {'start': start.strftime('%Y-%m-%d'), 'end': window['end_date'], 'default_start': window['start_date']} if window else None,
            'dates':df.index.strftime('%Y-%m-%d %H:%M:%S').tolist(),
            'ohlc':prices[['Open','Close','Low','High']].to_numpy(dtype=float).tolist(),
            **({'hour_slots': _replay_hour_slots(df.index, symbol, data_provider)} if period == '5' else {}),
            'ma20':numbers(ma20), 'ma55':numbers(ma55), 'ma144':numbers(ma144),
            'dif':numbers(dif), 'dea':numbers(dea), 'macd':numbers(macd),
            'data_info':{**info, 'symbol':symbol, 'provider':data_provider, 'data_source':data_source, 'provider_name':info.get('provider_name') or {'tqsdk':'天勤 TqSdk 免费版','gm':'掘金量化','akshare':'新浪财经'}[data_provider], 'period':period, 'start':str(df.index.min()), 'end':str(df.index.max()), 'bars':len(df)}}


def load_replay_daily(symbol, start_date=None, data_provider='tqsdk', data_source='main'):
    """Daily reference candles and warmup for the synchronized weekly indicators."""
    start, window = _replay_scope(symbol, start_date, data_provider, data_source)
    end_date = window['end_date'] if window else None
    fetch_start = None
    if data_provider == 'gm':
        warmup_days = DAILY_HISTORY_DAYS
        if data_source == 'weighted':
            warmup_days = 7 * WEIGHTED_REPLAY_HISTORY_WEEKS
        elif window:
            warmup_days = CONTRACT_DAILY_WARMUP_DAYS
        fetch_start = (start - pd.Timedelta(days=warmup_days)).strftime('%Y-%m-%d')
    if data_provider == 'akshare' and not window:
        df = fetch_futures_data(symbol, period='daily', data_source=data_source, strict=True)
    else:
        df = fetch_data(symbol, period='daily', market_type='futures', data_provider=data_provider,
                        data_source=data_source, cache_contract=bool(window), start_date=fetch_start,
                        end_date=end_date, required_start_date=start.strftime('%Y-%m-%d'))
    if df is None or df.empty:
        raise ValueError('未获取到日线行情')
    df = df.copy()
    df.index = pd.DatetimeIndex(pd.to_datetime(df.index))
    if df.index.tz is not None:
        df.index = df.index.tz_convert('Asia/Shanghai').tz_localize(None)
    df = df.sort_index()
    if df.index.hasnans or df.index.has_duplicates or any(col not in df for col in ('Open','High','Low','Close')):
        raise ValueError('日线时间或价格不完整')
    # Do not use an unfinished daily bar as historical reference.
    now = pd.Timestamp.now(tz='Asia/Shanghai').tz_localize(None)
    df = df.loc[df.index.normalize() + pd.Timedelta(hours=15, minutes=15) <= now].copy()
    if window:
        df = df.loc[df.index < pd.Timestamp(window['end_date']) + pd.Timedelta(days=1)].copy()
    if df.empty:
        raise ValueError('没有已完成的日线行情')
    prices = df[['Open','Close','Low','High']].apply(pd.to_numeric, errors='coerce')
    if not np.isfinite(prices.to_numpy()).all() or (prices <= 0).any().any():
        raise ValueError('日线包含无效价格')
    if ((prices.High < prices[['Open','Close','Low']].max(axis=1)) | (prices.Low > prices[['Open','Close','High']].min(axis=1))).any():
        raise ValueError('日线高低价关系异常')
    dates = df.index.strftime('%Y-%m-%d').tolist()
    if len(dates) != len(set(dates)):
        raise ValueError('日线日期重复')
    return {'symbol':symbol,'dates':dates,'ohlc':prices.to_numpy(dtype=float).tolist()}
