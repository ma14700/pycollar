"""60-minute crossover entries with fixed point risk and 15-minute protection."""
from dataclasses import dataclass, field
from datetime import date, timedelta
import math

import backtrader as bt
import pandas as pd

from .strategy_base import BaseStrategy


@dataclass
class CrossSetup:
    direction: int
    time: pd.Timestamp
    close: float
    filled_triggers: set[str] = field(default_factory=set)
    reentry_after_bar: int | None = None


class MA20MA55FixedRiskStrategy(BaseStrategy):
    intrabar_breakeven = True
    params = (
        ('fast_period', 20), ('slow_period', 55), ('stop_loss_points', 20.0),
        ('max_cross_stop_distance', 20.0), ('be_r', 1.0), ('risk_reward_ratio', 3.0),
        ('reenter_after_stop', False), ('reentry_stop_loss_points', 10.0),
    )

    @classmethod
    def required_bars(cls, params):
        for key in ('fast_period', 'slow_period', 'fixed_size'):
            value = params[key]
            if type(value) not in (int, float) or not math.isfinite(value) or value < 1 or value != int(value):
                raise ValueError('均线周期和固定手数必须为正整数')
        if params['fast_period'] >= params['slow_period']:
            raise ValueError('快均线周期必须小于慢均线周期')
        for key in ('stop_loss_points', 'reentry_stop_loss_points', 'max_cross_stop_distance', 'be_r', 'risk_reward_ratio'):
            value = params[key]
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError('止损点数、止损价距交叉价上限及盈亏倍数须大于 0')
        if params['be_r'] >= params['risk_reward_ratio']:
            raise ValueError('推保本倍数须小于止盈倍数')
        if params['size_mode'] != 'fixed':
            raise ValueError('固定点数策略使用固定手数')
        if not isinstance(params['reenter_after_stop'], bool):
            raise ValueError('止损后回补必须为布尔值')
        return int(params['slow_period']) + 1

    def __init__(self):
        super().__init__()
        self.required_bars(dict(self.p._getkwargs()))
        self.ma_fast = bt.ind.SMA(period=int(self.p.fast_period))
        self.ma_slow = bt.ind.SMA(period=int(self.p.slow_period))
        self.crossover = bt.ind.CrossOver(self.ma_fast, self.ma_slow)
        self.first_date = date.fromisoformat(str(self.p.start_date)[:10]) if self.p.start_date else None
        self.setup = None
        self.entry_order = None
        self.protection_order = None
        self.trade_plan = None
        self._trade_id = 0
        self._settled_plans = {}
        self.risk_reward_trades = []
        self.risk_reward_drawdown_points = 0.0
        self._point_value = float(self.p.fixed_size) * self.p.contract_multiplier
        self._realized_points = self._peak_points = self._entry_fee_points = 0.0

    def _current_quarters(self):
        start = pd.Timestamp(self.data.datetime.datetime(0)).round('s')
        return self.data.execution_quarters[start]

    def _mark(self, open_points=0.0):
        equity = self._realized_points + open_points
        self._peak_points = max(self._peak_points, equity)
        self.risk_reward_drawdown_points = max(self.risk_reward_drawdown_points, self._peak_points - equity)

    def accepts_entry_price(self, order, price):
        if order.info['entry_trigger'] != 'cross':
            return True
        return self._within_cross_stop_distance(price, order.info['cross_direction'], order.info['cross_price'])

    def _within_cross_stop_distance(self, price, direction, cross_price):
        stop = price - direction * self.p.stop_loss_points
        return abs(stop - cross_price) <= self.p.max_cross_stop_distance

    def _entry_trigger(self):
        setup = self.setup
        if 'cross' not in setup.filled_triggers:
            if self._within_cross_stop_distance(self.data.close[0], setup.direction, setup.close):
                return 'cross'
            return None
        if setup.reentry_after_bar is None or len(self.data) <= setup.reentry_after_bar:
            return None
        for trigger, average in (('fast_touch', self.ma_fast[0]), ('slow_touch', self.ma_slow[0])):
            if trigger not in setup.filled_triggers and self.data.low[0] <= average <= self.data.high[0]:
                return trigger
        return None

    def _cancel_entry(self):
        if self.entry_order is not None and self.entry_order.alive():
            self.cancel(self.entry_order)
            self.entry_order = None

    def _close_at_next_open(self, reason, signal_time):
        protective = self.protection_order
        self.cancel(protective)
        self.close(tradeid=protective.tradeid, force_execution=True, fixed_cross_market_exit=True,
                   rr_reason=reason, signal_time=signal_time.isoformat(sep=' '))

    def next(self):
        if self.first_date and self.data.datetime.date(0) < self.first_date:
            return
        signal_time = self._current_quarters()[-1][0] + timedelta(minutes=15)
        if not self.p.disable_auto_close and self.at_backtest_end():
            if self.can_fill_forced_exit():
                self._cancel_entry()
                if self.position:
                    self._close_at_next_open('end_of_backtest', signal_time)
            return

        direction = int(self.crossover[0])
        reversing = direction * self.position.size < 0
        if direction:
            self._cancel_entry()
            self.setup = CrossSetup(direction, signal_time, float(self.data.close[0]))
            if reversing:
                self._close_at_next_open('opposite_cross', signal_time)

        if (self.position and not reversing) or self.setup is None or self.entry_order is not None:
            return
        trigger = self._entry_trigger()
        if trigger is None:
            return
        submit = self.buy if self.setup.direction == 1 else self.sell
        self._trade_id += 1
        self.entry_order = submit(
            size=int(self.p.fixed_size), tradeid=self._trade_id, fixed_cross_entry=True, rr_entry=True, entry_trigger=trigger,
            cross_direction=self.setup.direction, cross_time=self.setup.time,
            cross_price=self.setup.close, signal_time=signal_time.isoformat(sep=' '),
        )

    def install_rr_protection(self, order):
        trigger = order.info['entry_trigger']
        self.setup.filled_triggers.add(trigger)
        direction = order.info['cross_direction']
        entry = order.executed.price
        risk = float(self.p.stop_loss_points if trigger == 'cross' else self.p.reentry_stop_loss_points)
        stop = entry - direction * risk
        self._entry_fee_points = order.executed.comm / self._point_value
        self.trade_plan = dict(
            direction=direction, entry_price=entry,
            entry_date=self.data.datetime.datetime(0).isoformat(sep=' '),
            cross_date=order.info['cross_time'].isoformat(sep=' '), cross_price=order.info['cross_price'],
            entry_trigger=trigger,
            risk_points=risk, risk_amount=risk * self._point_value, stop_price=stop,
            target_price=entry + direction * risk * self.p.risk_reward_ratio,
            breakeven_date=None,
        )
        exit_order = self.sell if direction == 1 else self.buy
        self.protection_order = exit_order(size=abs(order.executed.size), tradeid=order.tradeid,
                                           price=stop, exectype=bt.Order.Stop, fixed_cross_protection=True)
        return [self.protection_order]

    def fixed_cross_exit(self):
        plan = self.trade_plan
        direction = plan['direction']
        entry, risk, target = plan['entry_price'], plan['risk_points'], plan['target_price']
        stop = entry if plan['breakeven_date'] is not None else plan['stop_price']
        for stamp, opening, high, low, close in self._current_quarters():
            end = stamp + timedelta(minutes=15)
            open_points = direction * (opening - entry)
            self._mark(min(open_points, self.p.risk_reward_ratio * risk) - self._entry_fee_points)
            if direction * (opening - stop) <= 0:
                reason = 'stop_loss' if stop != entry else 'breakeven' if opening == entry else 'breakeven_gap'
                return stamp, opening, reason, high, low, True
            if direction * (opening - target) >= 0:
                return stamp, target, 'take_profit', high, low, True

            if stop != entry and open_points > self.p.be_r * risk:
                stop = entry
                plan['breakeven_date'] = stamp.isoformat(sep=' ')
            adverse, favorable = (low, high) if direction == 1 else (high, low)
            if direction * (adverse - stop) <= 0:
                return end, stop, 'breakeven' if stop == entry else 'stop_loss', high, low, False
            if direction * (favorable - target) >= 0:
                return end, target, 'take_profit', high, low, False
            if stop != entry and direction * (favorable - entry) > self.p.be_r * risk:
                stop = entry
                plan['breakeven_date'] = end.isoformat(sep=' ')
                # The close is known to follow the move that armed breakeven.
                if direction * (close - entry) <= 0:
                    return end, entry, 'breakeven', high, low, False
            self._mark(direction * (close - entry) - self._entry_fee_points)
        return None

    def notify_order(self, order):
        super().notify_order(order)
        if self.entry_order is not None and order.ref == self.entry_order.ref and not order.alive():
            self.entry_order = None
            if order.info.get('cross_entry_outside_range'):
                self.log('开盘价对应的止损超出交叉价允许范围，继续等入场')

    def settle_fixed_cross_exit(self, order):
        """Book an exit before the broker evaluates a possible same-open entry."""
        plan = self.trade_plan
        reason = order.info['rr_reason']
        points_before_exit_fee = plan['direction'] * (order.executed.price - plan['entry_price']) - self._entry_fee_points
        if order.info.get('fixed_cross_market_exit'):
            self._mark(points_before_exit_fee)
        self._realized_points += points_before_exit_fee - order.executed.comm / self._point_value
        self._mark()
        plan.update(
            exit_price=order.executed.price, exit_reason=reason,
            exit_date=pd.Timestamp(bt.num2date(order.executed.dt)).round('s').isoformat(sep=' '),
        )
        same_cross = self.setup is not None and plan['cross_date'] == self.setup.time.isoformat(sep=' ')
        if self.p.reenter_after_stop and same_cross:
            initial_stop = plan['entry_trigger'] == 'cross' and reason == 'stop_loss'
            if initial_stop or self.setup.reentry_after_bar is not None:
                # A touch earlier in the exit candle cannot qualify as a later entry.
                self.setup.reentry_after_bar = len(self.data)
        self._settled_plans[order.tradeid] = plan
        self.trade_plan = None
        self.protection_order = None

    def notify_trade(self, trade):
        super().notify_trade(trade)
        if trade.isclosed:
            plan = self._settled_plans.pop(trade.tradeid)
            self.risk_reward_trades.append({
                **plan, 'net_profit': trade.pnlcomm, 'net_r': trade.pnlcomm / plan['risk_amount'],
            })
