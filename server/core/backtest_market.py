"""Prepare the inputs shared by strategy backtests and signal analysis."""

from dataclasses import dataclass

import pandas as pd

from .bar_clock import beijing_index, labels_bar_end, bar_ends
from .daily_macd import align_daily_macd
from .synthetic_hour import synthesize_hour


@dataclass(frozen=True)
class PreparedMarket:
    bars: pd.DataFrame
    warning: str | None = None
    execution_quarters: dict | None = None


class InsufficientMarketHistory(ValueError):
    pass


def warmup_start(start, period, params):
    if start is None:
        return None
    days = 432 if period == 'daily' else 150
    if params.get('slow_period') is not None:
        days = max(days, int(params['slow_period']) * 3)
    if period == 'weekly':
        days *= 7
    return (start - pd.Timedelta(days=days)).strftime('%Y-%m-%d')


def prepare_market(fetch, *, symbol, period, market_type, data_provider, data_source,
                   start_date, end_date, start, end, contract_info, params, required_bars=None,
                   as_of=None, history_start=None, max_history_bars=None,
                   synthesize_60=False, use_daily_macd=False, daily_history_start=None,
                   use_quarter_protection=False, use_dual90=False):
    options = {'synthesize_60': True} if synthesize_60 and period == '60' and not use_quarter_protection else {}
    execution_quarters = {} if use_quarter_protection else None
    source_period = '15' if use_quarter_protection else period
    source_end = end_date
    if use_quarter_protection and end_date and labels_bar_end(source_period, data_provider):
        source_end = (end + pd.Timedelta(days=1)).strftime('%Y-%m-%d')
    if max_history_bars is not None and data_provider == 'tqsdk' and not (start_date or history_start or as_of):
        source_ratio = 4 if use_quarter_protection else 5 if period == 'weekly' else 1
        options['data_length'] = min(10000, max_history_bars * source_ratio + 20)
    selection = dict(symbol=symbol, market_type=market_type, end_date=source_end, data_source=data_source,
                     data_provider=data_provider, cache_contract=True)
    bars = fetch(**selection, period=source_period, start_date=warmup_start(start, period, params),
                 required_start_date=start_date, **options)
    if bars is None or bars.empty:
        raise ValueError('未找到该品种的数据，请检查代码或日期范围')
    if use_quarter_protection:
        if source_end != end_date:
            bars = bars.loc[beijing_index(bars.index) <= pd.Timestamp(source_end)]
        bars = synthesize_hour(bars, symbol, market_type, data_provider, source_minutes=15,
                               execution_quarters=execution_quarters)
    bars = bars.copy(deep=False)
    bars.index = beijing_index(bars.index)
    bars = bars.sort_index()
    if bars.index.hasnans or bars.index.has_duplicates:
        raise ValueError('行情时间缺失或重复，无法回测')
    end_exclusive = end + pd.Timedelta(days=1) if end is not None else None
    if end_exclusive is not None:
        bars = bars.loc[bars.index < end_exclusive]
    if as_of:
        last_bar = beijing_index([as_of])[0]
        if last_bar not in bars.index:
            raise ValueError('分析时的最后一根 K 线已不在当前行情中，请重新分析')
        bars = bars.loc[:last_bar]
    if history_start and not bars.empty:
        first_bar = beijing_index([history_start])[0]
        if first_bar not in bars.index:
            raise ValueError('分析时的历史起点已超出当前行情窗口，请重新分析后查看详情')
        bars = bars.loc[first_bar:]
    elif max_history_bars is not None and start_date is None and len(bars) > max_history_bars:
        bars = bars.iloc[-max_history_bars:]
    if bars.empty:
        raise ValueError('未找到该品种的数据，请检查代码或日期范围')

    warning = None
    data_start = bars.index[0]
    if start is not None and data_start > start + pd.Timedelta(days=5):
        complete_contract = contract_info and bars.attrs.get('data_info', {}).get('history_complete')
        if data_provider in ('tqsdk', 'gm', 'tdx') and not complete_contract:
            label = {'tqsdk': '天勤免费滚动窗口', 'gm': '掘金可用行情', 'tdx': '通达信可用行情'}[data_provider]
            raise ValueError(f'{label}无法覆盖所选开始日期 {start_date}，当前最早数据为 {data_start}。请缩短范围或清空日期使用近期窗口。')
        if complete_contract:
            warning = f'【合约行情】{symbol} 的完整可用历史始于 {data_start:%Y-%m-%d}，所选月份范围按实际行情回测。'
        else:
            warning = f'【数据警告】数据源限制: 只能获取到 {data_start:%Y-%m-%d} 之后的数据 (请求开始: {start_date})。免费接口通常仅提供最近约1000根K线(分钟级)。'

    if start is not None and bars.index[-1] < start:
        raise ValueError(f'{symbol} 自 {start_date} 起尚无可用行情，无法回测')
    if required_bars is not None and len(bars) < required_bars:
        raise InsufficientMarketHistory(f'该策略至少需要 {required_bars} 根已完成 K 线用于均线与交叉确认，当前仅有 {len(bars)} 根，请扩大数据范围或更换周期')

    if use_daily_macd and period != 'daily':
        try:
            daily = fetch(**selection, period='daily', start_date=None)
            bars = align_daily_macd(bars, daily, period, market_type, daily_history_start, data_provider=data_provider)
        except ValueError as error:
            raise ValueError(f'日线MACD过滤数据获取或计算失败: {error}') from error
        except Exception as error:
            raise RuntimeError('日线MACD过滤数据获取或计算失败') from error

    if use_dual90:
        daily = fetch(**selection, period='daily', start_date=None)
        bars = align_dual90(bars, daily, data_provider)
    return PreparedMarket(bars, warning, execution_quarters)


def align_dual90(bars, daily, provider):
    """Commodity daily close becomes available at 15:00 Beijing, including the last hourly bar."""
    if daily is None or len(daily) < 56:
        raise InsufficientMarketHistory('双周期过滤至少需要56根日线')
    days = daily[['Close', 'Low', 'High']].copy()
    days.index = beijing_index(days.index).normalize() + pd.Timedelta(hours=15)
    if days.index.has_duplicates or days.index.hasnans:
        raise ValueError('日线日期缺失或重复')
    days = days.sort_index()
    # Sign of the change in SMA55 equals the sign of close[t] - close[t-55].
    days['Slope'] = days.Close.diff(55)
    aligned = days.reindex(bar_ends(bars, '60', provider), method='ffill')
    if aligned.Slope.isna().all():
        raise InsufficientMarketHistory('回测区间内没有足够的已收盘日线')
    return bars.assign(**{'Day' + key: aligned[key].values for key in days})
