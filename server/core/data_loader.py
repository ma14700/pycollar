import akshare as ak
import pandas as pd
import datetime
import logging
import numpy as np
from .bar_clock import bar_ends, beijing_index, labels_bar_end

logger = logging.getLogger(__name__)
from .market_cache import MarketCache, is_contract

def fetch_stock_data(symbol='sh600000', period='daily', start_date=None, end_date=None, adjust='qfq'):
    """
    获取股票数据
    :param symbol: 股票代码，如 'sh600000'
    :param period: 周期，'daily' (日线), '1', '5', '15', '30', '60' 分钟
    :param adjust: 复权方式，'qfq' (前复权), 'hfq' (后复权), '' (不复权)
    """
    print(f"正在从 AkShare 获取股票({symbol}) {period} 数据...")
    
    df = None
    try:
        # 处理日线/周线/月线数据
        if period in ['daily', 'weekly', 'monthly']:
            # 优先尝试 AkShare 股票日线接口: stock_zh_a_hist (东方财富)
            # symbol 需要是 6 位代码，去掉前缀
            code = symbol[-6:]
            try:
                df = ak.stock_zh_a_hist(symbol=code, period=period, start_date="19900101", end_date="20500101", adjust=adjust)
                
                # 清洗 (东方财富返回中文列名)
                df.rename(columns={
                    '日期': 'date',
                    '开盘': 'Open',
                    '最高': 'High',
                    '最低': 'Low',
                    '收盘': 'Close',
                    '成交量': 'Volume'
                }, inplace=True)
            except Exception as e_hist:
                if period == 'daily':
                    print(f"东方财富接口(stock_zh_a_hist)调用失败，尝试新浪接口: {e_hist}")
                    # Fallback: AkShare 股票日线接口: stock_zh_a_daily (新浪)
                    # symbol 需要带前缀
                    df = ak.stock_zh_a_daily(symbol=symbol, start_date="19900101", end_date="20500101", adjust=adjust)

                    # 清洗 (新浪返回英文小写列名)
                    df.rename(columns={
                        'date': 'date',
                        'open': 'Open',
                        'high': 'High',
                        'low': 'Low',
                        'close': 'Close',
                        'volume': 'Volume'
                    }, inplace=True)
                else:
                    raise e_hist
            
            df['date'] = pd.to_datetime(df['date'])
            df.set_index('date', inplace=True)
            df['OpenInterest'] = 0 # 股票无持仓量
            
        else:
            # 处理分钟数据
            # AkShare 股票分钟接口: stock_zh_a_minute
            # symbol 需要带前缀
            df = ak.stock_zh_a_minute(symbol=symbol, period=period, adjust=adjust)
            
            # 清洗
            # 返回列: day, open, high, low, close, volume
            df.rename(columns={
                'day': 'datetime',
                'open': 'Open',
                'high': 'High',
                'low': 'Low',
                'close': 'Close',
                'volume': 'Volume'
            }, inplace=True)
            
            df['datetime'] = pd.to_datetime(df['datetime'])
            df.set_index('datetime', inplace=True)
            df['OpenInterest'] = 0

        # 确保数值类型
        cols = ['Open', 'High', 'Low', 'Close', 'Volume', 'OpenInterest']
        df[cols] = df[cols].apply(pd.to_numeric)
        
        print(f"成功获取 {len(df)} 条股票数据")

        # 日期过滤
        if df is not None and not df.empty:
            df.index = beijing_index(df.index)
            data_start = df.index.min()
            data_end = df.index.max()
            print(f"原始数据范围: {data_start} 到 {data_end}")

            if start_date:
                df = df[df.index >= beijing_index([start_date])[0]]
            if end_date:
                end_dt = beijing_index([end_date])[0] + pd.Timedelta(days=1)
                df = df[df.index < end_dt]
                
            if df.empty:
                error_msg = f"日期过滤后无数据。可用范围: {data_start} 至 {data_end}"
                print(f"错误: {error_msg}")
                raise ValueError(error_msg)

        return df

    except Exception as e:
        print(f"获取股票数据失败: {e}")
        import traceback
        traceback.print_exc()
        return None

def fetch_data(symbol, period='5', market_type='futures', start_date=None, end_date=None, data_source='main', data_provider='akshare',
               cache_contract=False, required_start_date=None, synthesize_60=False, data_length=None):
    if synthesize_60 and period == '60':
        from .synthetic_hour import synthesize_hour
        source_end = end_date
        if end_date and labels_bar_end('5', data_provider):
            source_end = (beijing_index([end_date])[0].normalize() + pd.Timedelta(days=1)).strftime('%Y-%m-%d')
        source = fetch_data(symbol, period='5', market_type=market_type, start_date=start_date,
                            end_date=source_end, data_source=data_source, data_provider=data_provider,
                            cache_contract=cache_contract, required_start_date=required_start_date,
                            **({'data_length': min(10000, int(data_length) * 12)} if data_length is not None else {}))
        required = required_start_date or start_date
        if required and source is not None and not source.empty:
            first = beijing_index(source.index).min()
            if first > beijing_index([required])[0] + pd.Timedelta(days=7) and not source.attrs.get('data_info', {}).get('history_complete'):
                raise ValueError(f'合成60分钟线的5分钟行情不足：需要覆盖 {required}，当前最早为 {first}。请缩短时间范围或切换原始60分钟线')
        if source_end != end_date and source is not None:
            midnight = beijing_index([source_end])[0]
            source = source.loc[beijing_index(source.index) <= midnight]
        return synthesize_hour(source, symbol, market_type, data_provider)
    use_cache = cache_contract and is_contract(symbol, market_type, data_source)
    if data_provider == 'tqsdk':
        if market_type != 'futures':
            raise ValueError('天勤免费版在本平台仅支持期货，请切换原有来源获取股票数据')
        from .tq_provider import fetch_tq_data
        extra = {'data_length': data_length} if data_length is not None else {}
        if use_cache:
            return fetch_tq_data(symbol, period, start_date, end_date, data_source,
                                 cache_contract=True, required_start_date=required_start_date, **extra)
        return fetch_tq_data(symbol, period, start_date, end_date, data_source, **extra)
    if data_provider == 'gm':
        from .gm_provider import fetch_gm_data
        if use_cache:
            from .tq_provider import completed_weekly_bars
            source_period = 'daily' if period == 'weekly' else period
            # Cache a complete response through the present. Restrict the returned
            # frame afterwards so a partial historical download cannot falsely
            # claim coverage through an expired contract's delivery date.
            def load_gm_contract():
                return fetch_gm_data(symbol, source_period, start_date, None, data_source, required_start_date)
            frame = MarketCache().candles('gm', symbol, source_period, load_gm_contract,
                start_date=start_date, end_date=end_date, required_start_date=required_start_date,
                full_series=period == 'weekly')
            info = frame.attrs.get('data_info', {}).copy()
            if period == 'weekly':
                frame = completed_weekly_bars(frame)
                if start_date:
                    frame = frame.loc[frame.index >= pd.Timestamp(start_date)]
                if end_date:
                    frame = frame.loc[frame.index < pd.Timestamp(end_date) + pd.Timedelta(days=1)]
            if frame.empty:
                raise ValueError('所选日期没有该合约的已完成行情')
            info.update(provider='gm', provider_name='掘金量化', symbol=symbol,
                        data_source=data_source, period=period, bars=len(frame),
                        start=str(frame.index.min()), end=str(frame.index.max()),
                        note='具体合约已完成行情按需保存到本地，仅在覆盖不足时请求掘金。' + info.get('note', ''))
            frame.attrs['data_info'] = info
            return frame
        return fetch_gm_data(symbol, period, start_date, end_date, data_source, required_start_date,
                             **({'market_type': market_type} if market_type != 'futures' else {}))
    if data_provider == 'tdx':
        if market_type != 'futures':
            raise ValueError('通达信直连在本平台当前仅支持期货，请切换原有来源获取股票数据')
        from .tdx_provider import fetch_tdx_data
        extra = {'data_length': data_length} if data_length is not None else {}
        if use_cache:
            return fetch_tdx_data(symbol, period, start_date, end_date, data_source,
                                  cache_contract=True, required_start_date=required_start_date, **extra)
        return fetch_tdx_data(symbol, period, start_date, end_date, data_source,
                              required_start_date=required_start_date, **extra)
    if data_provider != 'akshare':
        raise ValueError('不支持的行情供应商')
    if market_type == 'stock':
        return fetch_stock_data(symbol, period, start_date, end_date)
    elif use_cache:
        from .tq_provider import completed_weekly_bars
        source_period = 'daily' if period == 'weekly' else period
        def load():
            return fetch_futures_data(symbol, source_period, data_source=data_source, strict=True)
        df = MarketCache().candles('akshare', symbol, source_period, load, end_date=end_date,
                                   required_start_date=required_start_date or start_date, full_series=period == 'weekly')
        info = df.attrs['data_info'].copy()
        if period == 'weekly':
            df = completed_weekly_bars(df)
        available_start, available_end = df.index.min(), df.index.max()
        if start_date:
            df = df.loc[df.index >= beijing_index([start_date])[0]]
        if end_date:
            df = df.loc[df.index < beijing_index([end_date])[0] + pd.Timedelta(days=1)]
        if df.empty:
            raise ValueError('所选日期没有该合约的已完成行情')
        info.update(provider='akshare', provider_name='AkShare', symbol=symbol, resolved_symbol=symbol,
                    data_source=data_source, period=period, timezone='Asia/Shanghai', bars=len(df),
                    start=str(df.index.min()), end=str(df.index.max()),
                    available_start=str(available_start), available_end=str(available_end),
                    note='具体合约已完成行情按需保存到本地，仅在覆盖不足时请求第三方。')
        df.attrs['data_info'] = info
        return df
    else:
        return fetch_futures_data(symbol, period, start_date, end_date, data_source)

def fetch_futures_data(symbol='LH0', period='5', start_date=None, end_date=None, data_source='main', strict=False):
    """
    获取期货数据
    :param symbol: 合约代码
    :param period: 周期
    :param start_date: 开始日期
    :param end_date: 结束日期
    :param data_source: 数据来源 'main' (主力连续), 'weighted' (加权/指数)
    :return: DataFrame
    """
    if data_source not in ('main', 'weighted'):
        raise ValueError('不支持的期货行情口径')
    if data_source == 'weighted':
        raise ValueError('新浪行情无法确认加权指数口径，请切换天勤或掘金')
    if period == 'weekly':
        from .tq_provider import completed_weekly_bars
        daily = fetch_futures_data(symbol, 'daily', data_source=data_source, strict=strict)
        weekly = completed_weekly_bars(daily)
        if start_date:
            weekly = weekly.loc[weekly.index >= beijing_index([start_date])[0]]
        if end_date:
            weekly = weekly.loc[weekly.index < beijing_index([end_date])[0].normalize() + pd.Timedelta(days=1)]
        if weekly.empty:
            raise ValueError(f'新浪没有 {symbol} 在所选日期的已完成行情（周期 weekly）')
        weekly.attrs['data_info'] = {**daily.attrs.get('data_info', {}), 'period': 'weekly',
                                     'bars': len(weekly), 'start': str(weekly.index.min()), 'end': str(weekly.index.max())}
        return weekly
    try:
        daily = period == 'daily'
        minute_fn = getattr(ak, 'futures_zh_min_sina', None) or getattr(ak, 'futures_zh_minute_sina')
        frame = (ak.futures_zh_daily_sina(symbol=symbol) if daily
                 else minute_fn(symbol=symbol, period=period))
        if frame is None or frame.empty:
            raise ValueError('没有返回行情')
        frame = frame.copy()
        frame.index = beijing_index(pd.to_datetime(frame.pop('date' if daily else 'datetime')))
        frame = frame.rename(columns={'open': 'Open', 'high': 'High', 'low': 'Low', 'close': 'Close',
                                      'volume': 'Volume', 'hold': 'OpenInterest'}).sort_index()
        if 'OpenInterest' not in frame:
            frame['OpenInterest'] = 0
        columns = ['Open', 'High', 'Low', 'Close', 'Volume', 'OpenInterest']
        frame[columns] = frame[columns].apply(pd.to_numeric)
        if frame.index.hasnans or frame.index.has_duplicates or not np.isfinite(frame[columns].to_numpy()).all():
            raise ValueError('行情包含无效时间或价格')
    except Exception as error:
        logger.warning('Sina futures request failed for %s %s', symbol, period, exc_info=True)
        raise ValueError(f'新浪未返回 {symbol} 的有效行情（周期 {period}）；请检查连接或更换行情供应商') from error
    now = pd.Timestamp.now(tz='Asia/Shanghai').tz_localize(None)
    completed_at = bar_ends(frame, period, 'akshare')
    frame = frame.loc[completed_at <= now]
    if start_date:
        frame = frame.loc[frame.index >= beijing_index([start_date])[0]]
    if end_date:
        frame = frame.loc[frame.index < beijing_index([end_date])[0] + pd.Timedelta(days=1)]
    if frame.empty:
        raise ValueError(f'新浪没有 {symbol} 在所选日期的已完成行情（周期 {period}）')
    frame.attrs['data_info'] = {'provider': 'akshare', 'provider_name': '新浪财经', 'resolved_symbol': symbol,
                                'period': period, 'data_source': data_source}
    return frame


def fetch_lh_data(period='5', adjust='0'):
    return fetch_futures_data(symbol='LH0', period=period)


if __name__ == "__main__":
    # 测试获取数据
    df = fetch_lh_data(period='5')
    if df is not None:
        print(df.head())
        print(df.tail())
