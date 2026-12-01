"""Build the A-grade report from the continuous index and one explicit contract."""
from contextlib import nullcontext
import math
import re

import numpy as np
import pandas as pd

from .bar_clock import beijing_index
from .constants import DEFAULT_FIXED_LOTS, DEFAULT_INITIAL_CASH, get_multiplier
from .data_loader import fetch_data
from .gm_provider import gm_symbol
from .keep_simple_replay import replay_tracks
from .keep_simple_rules import CHECK_LABELS, RED_LINES, Calendar, prepare_tracks
from .keep_simple_v2 import TAKE_HALF_R, metrics
from .market_worker import market_worker_session
from .synthetic_hour import BONDS, FINANCIAL, trading_hour_windows
from .tdx_provider import tdx_symbol
from .tq_provider import tq_symbol

MARKET_FIELDS = {'Open': 'open', 'High': 'high', 'Low': 'low', 'Close': 'close',
                 'OpenInterest': 'close_oi', 'Volume': 'volume'}


def fmt_time(ts):
    return ts.strftime('%Y-%m-%d %H:%M')


def field_number(value):
    return float(value) if math.isfinite(value) else None


def chart(frame, fields, *, daily=False):
    return {
        'dates': frame.index.strftime('%Y-%m-%d' if daily else '%Y-%m-%d %H:%M').tolist(),
        'values': frame[['open', 'close', 'low', 'high']].to_numpy().tolist(),
        **{name: [field_number(value) for value in frame[name]] for name in fields},
    }


def _load(symbol, source, provider, start, end):
    selection = dict(symbol=symbol, end_date=end.date().isoformat(), market_type='futures',
                     data_provider=provider, data_source=source, cache_contract=source == 'main')
    frames = []
    for period, warmup in (('daily', 550), ('15', 35)):
        options = {'data_length': 600 if period == 'daily' else 10_000} if provider == 'tqsdk' else {}
        frame = fetch_data(**selection, period=period,
                           start_date=(start - pd.Timedelta(days=warmup)).date().isoformat(),
                           required_start_date=start.date().isoformat(), **options)
        if frame is None or frame.empty:
            raise ValueError(f'{symbol} 缺少 {period} 行情，无法核对双轨')
        required = set(MARKET_FIELDS) - {'OpenInterest', 'Volume'}
        if not required.issubset(frame.columns):
            raise ValueError(f'{symbol} 行情缺少开高低收')
        table = frame.reindex(columns=MARKET_FIELDS).rename(columns=MARKET_FIELDS)
        frames.append(table)
    return frames


def _trade(raw, index, identifier):
    side, risk, entry = (raw[key] for key in ('direction', 'risk', 'entry'))
    remaining, reason = raw['remaining_weight'], raw['reason']
    if reason == 'STOP' and raw['be_time'] is not None and abs(raw['exit'] - entry) < 1e-10:
        reason = 'PARTIAL+BE' if any(fill['reason'] == 'PARTIAL' for fill in raw['fills']) else 'BE'
    evaluation = _audit(raw['decision'])
    result = dict(
        id=identifier, direction='LONG' if side == 1 else 'SHORT', grade=raw['grade'], score=raw['score'],
        checks=evaluation['checks'], audit=evaluation, trigger=raw['decision']['trigger'],
        entry_time=fmt_time(raw['entry_time']), entry_bar_index=int(index.get_loc(raw['entry_bar'])),
        exit_time=fmt_time(raw['exit_time']), exit_bar_index=int(index.get_loc(raw['exit_bar'])),
        entry_price=entry, exit_price=raw['exit'], init_stop=raw['initial_sl'], current_stop=raw['stop'],
        be_price=entry + side * risk, partial_price=entry + side * risk * TAKE_HALF_R[raw['grade']],
        risk_pts=risk, daily_date=raw['daily_date'].date().isoformat(), weighted_oi_pct=evaluation['w_oi_pct'],
        weighted_ma144=evaluation['weighted_ma144'], max_r=raw['max_r'], r_mult=raw['pnl_r'], pnl_pts=raw['pnl_points'],
        pnl_cash=raw['pnl_cash'], risk_cash=raw['risk_cash'], risk_pct=raw['risk_pct'], lots=raw['initial_lots'],
        position_weight=raw['position_weight'], weighted_r=raw['weighted_r'], remaining_fraction=remaining,
        reason='OPEN' if reason == 'OPEN_MARK' else reason,
        add={**raw['add'], 'time': fmt_time(raw['add']['time'])} if raw['add'] else None,
        fills=[{**fill, 'time': fmt_time(fill['time'])} for fill in raw['fills']],
    )
    if result['reason'] == 'OPEN':
        partial_r = raw['realized_r']
        result['valuation'] = dict(remaining_fraction=remaining,
                                   partial_realized={'r': partial_r, 'points': partial_r * risk},
                                   remaining_unrealized={'r': raw['pnl_r'] - partial_r,
                                                         'points': raw['pnl_points'] - partial_r * risk},
                                   marked_total={'r': raw['pnl_r'], 'points': raw['pnl_points']})
    return result


def _audit(decision):
    return {key: fmt_time(value) if key == 'time' else field_number(value) if isinstance(value, (float, np.floating))
            else value.item() if isinstance(value, np.generic) else value for key, value in decision.items()}


def _partial_hour(quarter, product, cutoff):
    if quarter.empty:
        return None
    dates = beijing_index(quarter.index)
    for start, end, sections in trading_hour_windows(cutoff, cutoff, product):
        if start < cutoff < end and any(((dates >= left) & (dates < right)).any() for left, right in sections):
            return fmt_time(end)
    return None


def run_keep_simple_v2_backtest(symbol, contract_month, start_date=None, end_date=None, data_provider='tqsdk',
                                initial_cash=DEFAULT_INITIAL_CASH, planned_lots=DEFAULT_FIXED_LOTS,
                                scale_in=False, macro_calendar=None):
    match = re.fullmatch(r'([A-Z]+)(?:0|99)', symbol.strip().upper())
    if match is None or match[1] in FINANCIAL | BONDS:
        raise ValueError('Keep Simple v2.0 仅支持商品期货品种')
    if not re.fullmatch(r'\d{2}(0[1-9]|1[0-2])', contract_month or ''):
        raise ValueError('请选择明确的交易合约，例如 JM2701')
    product = match[1]
    base, concrete = product + '0', product + contract_month
    resolvers = {'tqsdk': tq_symbol, 'gm': gm_symbol, 'tdx': lambda symbol, mode: tdx_symbol(symbol, mode)[2]}
    if data_provider not in resolvers:
        raise ValueError('请选择可提供加权总持仓和具体合约的行情源')
    if not math.isfinite(initial_cash) or initial_cash <= 0 or planned_lots < 1:
        raise ValueError('初始资金与计划手数必须为正数')
    resolve = resolvers[data_provider]
    provider_symbol, resolved_contract = resolve(base, 'weighted'), resolve(concrete, 'main')
    now = pd.Timestamp.now(tz='Asia/Shanghai').tz_localize(None).as_unit('us')
    start = pd.Timestamp(start_date).normalize() if start_date else now.normalize().replace(month=1, day=1)
    end = min(pd.Timestamp(end_date).normalize(), now.normalize()) if end_date else now.normalize()
    if start > end:
        raise ValueError('开始日期必须不晚于结束日期')
    cutoff = min(now, end + pd.Timedelta(days=1, microseconds=-1))
    calendar = Calendar.from_payload(macro_calendar)
    with market_worker_session() if data_provider in ('tqsdk', 'gm') else nullcontext():
        weighted, weighted_quarter = _load(base, 'weighted', data_provider, start, end)
        contract, quarters = _load(concrete, 'main', data_provider, start, end)
    hourly, execution, daily_index, daily_contract, info = prepare_tracks(
        weighted, weighted_quarter, contract, quarters, product, start, cutoff)
    closed, mark, last, counts = replay_tracks(hourly, execution, product, calendar, initial_cash, planned_lots,
                                               get_multiplier(concrete), scale_in)
    raw = closed + ([mark] if mark else [])
    for entry in raw:
        entry['base_weight'] = entry['position_weight']
        entry['weighted_r'] = entry['pnl_r'] * entry['position_weight']
        entry['cooled_r'] = entry['weighted_r']
    summary = metrics(closed, mark)
    cash_profit = math.fsum(trade['pnl_cash'] for trade in closed)
    summary.update(active_weighted_r=summary['weighted_r'], pnl_cash=cash_profit, final_equity=initial_cash + cash_profit)
    ledger = [_trade(entry, hourly.index, i) for i, entry in enumerate(raw, 1)]
    curve = []
    cumulative = weighted_r = 0.0
    for entry in ledger[:len(closed)]:
        cumulative += entry['r_mult']
        weighted_r += entry['weighted_r']
        curve.append(dict(id=entry['id'], date=entry['exit_time'], score=entry['score'], r_mult=entry['r_mult'],
                          cum_r=cumulative, weighted_cum_r=weighted_r))

    def daily_view(frame):
        frame['ma20'] = frame.close.rolling(20).mean()
        frame['ma55'] = frame.close.rolling(55).mean()
        visible = frame.iloc[max(0, frame.index.searchsorted(start) - 30):]
        return chart(visible, ('ma20', 'ma55', 'ma144', 'dkx', 'madkx'), daily=True)

    return {
        'symbol': concrete, 'weighted_symbol': product + '99',
        'params': dict(start_date=start.date().isoformat(), end_date=end.date().isoformat(), data_provider=data_provider,
                       contract_month=contract_month, initial_cash=initial_cash, planned_lots=planned_lots, scale_in=scale_in),
        'data_info': dict(**info, provider_symbol=provider_symbol, contract_provider_symbol=resolved_contract,
                          first_bar=fmt_time(hourly.index[0]), last_bar=fmt_time(hourly.index[-1]),
                          partial_hour=_partial_hour(quarters, product, cutoff), macro_calendar=macro_calendar is not None),
        'check_labels': CHECK_LABELS, 'red_line_labels': RED_LINES, 'audit_counts': counts, 'latest': _audit(last),
        'summary': summary, 'trades': ledger, 'equity_curve': curve,
        'kline': {**chart(hourly, ('ma20', 'ma55', 'dif', 'dea', 'hist')),
                  'trading_dates': hourly.trade_day.dt.strftime('%Y-%m-%d').tolist()},
        'daily_kline': daily_view(daily_contract), 'weighted_daily_kline': daily_view(daily_index),
    }
