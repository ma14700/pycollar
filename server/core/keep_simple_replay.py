"""Execute confirmed Keep Simple decisions on chronological contract quarters."""
from collections import Counter
from dataclasses import dataclass, field
import math

import pandas as pd

from .keep_simple_rules import assess, session_close
from .keep_simple_v2 import EPSILON, TAKE_HALF_R


MARGIN_RATE = 0.10


@dataclass
class Position:
    decision: dict
    opened: pd.Timestamp
    entry_bar: pd.Timestamp
    daily_date: pd.Timestamp
    side: int
    entry: float
    initial_stop: float
    stop: float
    risk: float
    initial_lots: int
    limit: int
    lots: int
    lots_opened: int
    average: float
    equity_at_entry: float
    risk_cash: float
    multiplier: float
    realized: float = 0.0
    max_r: float = 0.0
    be_time: pd.Timestamp | None = None
    partial_time: pd.Timestamp | None = None
    break_count: int = 0
    add: dict | None = None
    exits: list = field(default_factory=list)

    def remaining_points(self, price):
        return self.side * (price - self.average) * self.lots

    def close_lots(self, stamp, price, lots, reason):
        self.realized += self.side * (price - self.average) * lots
        self.lots -= lots
        self.exits.append({'time': stamp, 'price': price, 'lots': lots, 'reason': reason})

    def target(self, r):
        return self.entry + self.side * self.risk * r


def open_position(decision, signal, stamp, bar_end, equity, plan_lots, multiplier, scale_in):
    grade, risk = decision['grade'], decision['risk']
    if grade == 'C' or not risk or equity <= 0:
        return None
    cap = 1.0 if grade == 'A' else 0.5
    if decision['low_volume']:
        cap = min(cap, 0.3)
    elif not decision['calendar_covered']:
        cap = min(cap, 0.5)
    max_lots = math.floor(cap * plan_lots)
    risk_fraction = 0.02 if grade == 'A' else 0.01
    margin_lots = math.floor(equity / (decision['price'] * multiplier * MARGIN_RATE))
    desired = min(max_lots, margin_lots, math.floor(equity * risk_fraction / (risk * multiplier)))
    if grade == 'A' and scale_in and cap > 0.5:
        desired = min(desired, max(1, math.floor(0.5 * plan_lots)))
    if desired < 1:
        return None
    entry, stop = decision['price'], decision['stop']
    return Position(decision, stamp, bar_end, signal.weighted_date, decision['direction'], entry, stop, stop,
                    risk, desired, max_lots, desired, desired, entry, equity, risk * desired * multiplier, multiplier)


def add_position(position, signal, stamp, opening, month_lots, product, calendar, daily_add_block):
    if (position.decision['grade'] != 'A' or position.add is not None or position.partial_time is not None
            or daily_add_block or position.lots >= position.limit):
        return
    decision = assess(signal, product, calendar, fill_time=stamp, fill_price=opening)
    if (decision['grade'] != 'A' or decision['direction'] != position.side or decision['low_volume']
            or not decision['calendar_covered'] or '拒绝' not in decision['trigger']):
        return
    side = position.side
    if position.remaining_points(opening) < position.risk * position.initial_lots:
        return
    structure = (signal.low3 - 0.25 * signal.avg20_rng if side == 1 else signal.high3 + 0.25 * signal.avg20_rng)
    stop = max(position.stop, structure) if side == 1 else min(position.stop, structure)
    per_new_lot = side * (opening - stop)
    if per_new_lot <= 0:
        return
    cushion = position.realized + position.remaining_points(stop)
    equity = position.equity_at_entry + (position.realized + position.remaining_points(opening)) * position.multiplier
    frozen = position.average * position.lots * position.multiplier * MARGIN_RATE
    affordable = math.floor((equity - frozen) / (opening * position.multiplier * MARGIN_RATE))
    lots = min(affordable, position.limit - position.lots, month_lots - position.lots_opened, math.floor(cushion / per_new_lot + EPSILON))
    if lots < 1:
        return
    total = position.lots + lots
    position.average = (position.average * position.lots + opening * lots) / total
    position.lots, position.lots_opened, position.stop = total, position.lots_opened + lots, stop
    position.add = {'time': stamp, 'price': opening, 'lots': lots, 'stop': stop}


def manage_quarter(position, stamp, opening, high, low, close):
    side = position.side
    favorable, adverse = (high, low) if side == 1 else (low, high)
    end = stamp + pd.Timedelta(minutes=15)
    # If the quarter gaps through the stop, use the first executable price.
    if side * (opening - position.stop) <= 0:
        return opening, stamp, 'STOP'
    position.max_r = max(position.max_r, side * (opening - position.entry) / position.risk)
    if position.be_time is None and side * (opening - position.entry) >= position.risk:
        if side * (position.entry - position.stop) > 0:
            position.stop = position.entry
        position.be_time = stamp
    target_r = TAKE_HALF_R[position.decision['grade']]
    target_price = position.target(target_r)
    if position.partial_time is None and side * (opening - target_price) >= 0:
        _take_half(position, stamp, target_price)
    # An existing stop wins when both extremes are possible within the same quarter.
    if side * (adverse - position.stop) <= 0:
        return position.stop, end, 'STOP'
    position.max_r = max(position.max_r, side * (favorable - position.entry) / position.risk)
    if position.be_time is None and position.max_r >= 1:
        if side * (position.entry - position.stop) > 0:
            position.stop = position.entry
        position.be_time = end
    if position.partial_time is None and position.max_r >= target_r:
        _take_half(position, end, target_price)
    # The close occurs after both extremes, including the excursion that armed breakeven.
    if side * (close - position.stop) <= 0:
        return position.stop, end, 'STOP'
    return None


def _take_half(position, stamp, target_price):
    lots = position.lots // 2
    if lots:
        position.close_lots(stamp, target_price, lots, 'PARTIAL')
    position.partial_time = stamp


def _session_exit(position, bar, product):
    if session_close(bar.Index, product) != bar.Index:
        return False
    friday = (bar.Index if bar.Index.hour >= 9 else bar.Index - pd.Timedelta(days=1)).weekday() == 4
    return (position.realized + position.remaining_points(position.stop) < -EPSILON
            or position.remaining_points(bar.close) <= 0
            or (friday and position.decision['grade'] == 'B'))


def trade_record(position, at, bar_end, price, reason, multiplier, plan_lots):
    remaining_points = position.remaining_points(price)
    total = position.realized + remaining_points
    return dict(
        decision=position.decision, entry_time=position.opened, entry_bar=position.entry_bar, daily_date=position.daily_date,
        exit_time=at, exit_bar=bar_end, direction=position.side, grade=position.decision['grade'], score=position.decision['score'],
        entry=position.entry, exit=price, initial_sl=position.initial_stop, stop=position.stop, risk=position.risk,
        max_r=position.max_r, be_time=position.be_time, partial_time=position.partial_time,
        reason=reason, pnl_r=total / (position.risk * position.initial_lots), pnl_points=total / position.initial_lots,
        pnl_cash=total * multiplier, position_weight=position.initial_lots / plan_lots, risk_cash=position.risk_cash,
        risk_pct=position.risk_cash / position.equity_at_entry * 100, initial_lots=position.initial_lots,
        remaining_weight=position.lots / position.lots_opened, remaining_lots=position.lots,
        realized_r=position.realized / (position.risk * position.initial_lots), add=position.add, fills=position.exits,
    )


def replay_tracks(hourly, quarters, product, calendar, capital, plan_lots, multiplier, scale_in):
    equity = capital
    position = signal = None
    pending_exit = False
    wait_until = pd.Timestamp.min
    losses = Counter()
    no_add = set()
    closed, audits = [], Counter()
    for bar in hourly.itertuples():
        end, day = bar.Index, bar.trade_day
        window = quarters[end]
        opening_time, opening, *_ = window[0]
        timely = signal is not None and pd.Timedelta(0) <= opening_time - signal.Index <= pd.Timedelta(minutes=15)
        ticket = assess(bar, product, calendar)
        if timely and not pending_exit:
            if position is not None and scale_in:
                if opening_time >= wait_until and position.side * (opening - position.stop) > 0:
                    add_position(position, signal, opening_time, opening, plan_lots, product, calendar, day in no_add)
            elif position is None and losses[day] < 2 and opening_time >= wait_until:
                decision = assess(signal, product, calendar, fill_time=opening_time, fill_price=opening)
                position = open_position(decision, signal, opening_time, end, equity, plan_lots, multiplier, scale_in)
                if position is None and decision['grade'] != 'C':
                    audits['size_blocked'] += 1
        signal = None

        if position is not None:
            closing = None
            if pending_exit:
                reason = 'STOP' if position.side * (opening - position.stop) <= 0 else 'MA20_2_CLOSES'
                closing = opening, opening_time, reason
            pending_exit = False
            if closing is None:
                for time, q_open, high, low, q_close in window:
                    closing = manage_quarter(position, time, q_open, high, low, q_close)
                    if closing is not None:
                        break
            if closing is None and _session_exit(position, bar, product):
                closing = bar.close, end, 'SESSION_EXIT'
            if closing is not None:
                price, time, reason = closing
                record = trade_record(position, time, end, price, reason, multiplier, plan_lots)
                closed.append(record)
                equity += record['pnl_cash']
                losses[day] = losses[day] + 1 if record['pnl_cash'] < -EPSILON else 0
                if reason == 'STOP':
                    wait_until = time + pd.Timedelta(minutes=60 if position.add else 15)
                    if position.add:
                        no_add.add(day)
                position = None
            else:
                below = position.side * (bar.close - bar.ma20) < 0
                position.break_count = position.break_count + 1 if below else 0
                pending_exit = position.break_count >= 2
        if position is None and losses[day] >= 2:
            ticket.update(grade='C', reason='同交易日两次连损熔断')
        elif position is None and end < wait_until:
            ticket.update(grade='C', reason='止损后冷却中')
        if ticket['grade'] != 'C' and not pending_exit:
            signal = bar
        audits[ticket['grade']] += 1
        for key, triggered in ticket['red_lines'].items():
            if triggered:
                audits[key] += 1
        if ticket['missing']:
            audits['missing'] += 1

    if position is None and ticket['grade'] != 'C':
        test_position = open_position(ticket, bar, end, end, equity, plan_lots, multiplier, scale_in)
        if test_position is None:
            ticket.update(grade='C', reason='保证金或风险额度不足一手')
        else:
            ticket.update(lots=test_position.initial_lots, weight=test_position.initial_lots / plan_lots,
                          risk_cash=test_position.risk_cash, risk_pct=test_position.risk_cash / equity * 100)
    if position is not None:
        ticket.update(holding=True, queued_exit=pending_exit, lots=position.lots, weight=position.lots / plan_lots)
        mark = trade_record(position, end, end, bar.close, 'OPEN_MARK', multiplier, plan_lots)
    else:
        mark = None
    return closed, mark, ticket, dict(audits)
