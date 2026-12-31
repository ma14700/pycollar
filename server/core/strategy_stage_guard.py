from math import ceil, isfinite

import backtrader as bt

from .atr import wilder_atr
from .strategy_base import BaseStrategy


def guard_update(side, entry, level, best, big, candle, hist, prev_hist, previous,
                 guard_pct=2., trail_activate_pct=5., big_candle_pct=1.5, *, previous_close=None,
                 favorable_price=None):
    """Update at close. Levels are sign-adjusted so a larger level is always tighter."""
    opening, high, low, close = candle
    extreme, adverse = (high, low) if side > 0 else (low, high)
    # A manual fill can occur after the hour's extreme. Keep the full candle for structure.
    best = max(best, side * ((extreme if favorable_price is None else favorable_price) - entry))
    reference = opening if previous_close is None else previous_close
    if side * (close - reference) >= reference * (big_candle_pct / 100):
        big = side * adverse
    target, reason = level, None
    if best >= entry * (guard_pct / 100):
        target, reason = max(target, side * entry), '成本保护'
        if best >= entry * (trail_activate_pct / 100) and big > target:
            target, reason = big, '结构止盈'
    elif side * hist < 0 <= side * prev_hist:
        target, reason = min(side * price for price in previous), 'MACD保护'
    return best, big, max(level, target), reason if target > level else None


class VirtualGuard:
    """Anchor at the same-side crossover close. Check stops from the next bar."""
    def __init__(self, side, signal_close, atr, tick, multiple=1.):
        self.side, self.entry = side, signal_close
        self.level = round(side * signal_close - ceil(atr * multiple / tick) * tick, 8)
        self.best, self.big = 0., float('-inf')
        self.reason = '初始止损'

    def advance(self, *args, **kwargs):
        self.best, self.big, self.level, change = guard_update(
            self.side, self.entry, self.level, self.best, self.big, *args, **kwargs)
        if change:
            self.reason = change
        return change


class MA20MA55StageGuardStrategy(BaseStrategy):
    """60分钟双均线分阶段保护。可选任一保护离场后 MA20/144 同向交叉重入一次。

    入场立即挂 ATR 止损。保本前遇 MACD 反叉只收紧至此前三根极值。
    保本及结构门槛按持仓最高浮盈计算，收盘更新，下一根起执行。
    """
    params = (
        ('fast_period', 20), ('slow_period', 55), ('fixed_size', 1),
        ('sl_atr', 1.0), ('price_tick', 0.5), ('guard_pct', 2.0),
        ('trail_activate_pct', 5.0), ('big_candle_pct', 1.5),
        ('reenter_after_stop', False), ('include_gap', True),
    )

    @classmethod
    def validate_params(cls, params):
        p = {**dict(cls.params._getitems()), **params}
        if type(p['reenter_after_stop']) is not bool:
            raise ValueError('MA144重入开关须为布尔值')
        for key in ('fast_period', 'slow_period', 'atr_period', 'fixed_size'):
            if type(p[key]) is not int or p[key] < 1:
                raise ValueError('均线周期、ATR周期及手数须为正整数')
        if p['fast_period'] >= p['slow_period'] or p['size_mode'] != 'fixed':
            raise ValueError('快线须短于慢线，分阶段策略使用固定手数')
        for key in ('sl_atr', 'price_tick', 'guard_pct', 'trail_activate_pct', 'big_candle_pct'):
            v = p[key]
            if type(v) not in (int, float) or not isfinite(v) or v <= 0:
                raise ValueError('ATR倍数、报价单位和百分比须为正数')
        if not p['guard_pct'] < p['trail_activate_pct'] < 100 or p['big_candle_pct'] >= 100:
            raise ValueError('保本门槛须低于结构启动门槛，百分比须小于100')

    @classmethod
    def required_bars(cls, params):
        cls.validate_params(params)
        return max(params.get('slow_period', 55) + 1, params.get('atr_period', 14),
                   145 if params.get('reenter_after_stop') else 35)

    def __init__(self):
        super().__init__()
        self.validate_params(dict(self.p._getkwargs()))
        if max(self.broker.p.entry_delay_bars, self.broker.p.exit_delay_bars) > 1:
            raise ValueError('分阶段保护要求下一根开盘执行，请将开平仓延迟设为0')
        self.fast = bt.ind.SMA(period=self.p.fast_period)
        self.slow = bt.ind.SMA(period=self.p.slow_period)
        self.cross = bt.ind.CrossOver(self.fast, self.slow)
        # Match the review series: seed Wilder with the first N true ranges.
        bars = self.data.p.dataname
        c = bars.Close
        self.ma144 = c.rolling(144).mean().values if self.p.reenter_after_stop else None
        self.retry_side = 0
        self.retried = False
        self.atr_values = wilder_atr(bars, self.p.atr_period).values
        dif = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
        self.hist = (dif - dif.ewm(span=9, adjust=False).mean()).values
        self.guard = None
        self.virtual = None
        self.early_attempted = False

    def install_rr_protection(self, order):
        # Called by SignalDelayBroker after the actual opening/reversal fill.
        side = 1 if self.position.size > 0 else -1
        tick = self.p.price_tick
        distance = ceil(order.info['signal_atr'] * self.p.sl_atr / tick) * tick
        self.best = 0
        self.virtual = None
        self.big = float('-inf')
        self._protect(side, side * order.executed.price - distance, '初始止损', initial=True)
        return [self.guard]

    def _cancel_guard(self):
        if self.guard is not None and self.guard.alive():
            self.cancel(self.guard)
        self.guard = None

    def _protect(self, side, level, reason, initial=False):
        self._cancel_guard()
        self.level = level
        self.log(f'{reason} {side * level:g}')
        if not initial and side * self.data.close[0] <= level:
            self.guard = self.close(guard_reason=reason)
        else:
            self.guard = self.close(price=side * level, exectype=bt.Order.Stop, guard_reason=reason)

    def notify_order(self, order):
        reason = order.info.get('guard_reason')
        if not reason:
            return super().notify_order(order)
        if order.status == order.Completed:
            self.log(f'{reason}成交 {order.executed.price:g}')
            self.guard = None
            if self.p.reenter_after_stop and not self.retried:
                self.retry_side = 1 if order.issell() else -1
                self.stopped_at = len(self.data) - 1
        elif order.status in (order.Margin, order.Rejected, order.Expired):
            raise ValueError('分阶段保护单未能生效')

    def _retry_signal(self, i):
        side = self.retry_side
        if not side or i <= self.stopped_at or i < 144:
            return False
        if side * (self.fast[0] - self.slow[0]) <= 0:
            return False
        if side * (self.fast[0] - self.ma144[i]) <= 0:
            return False
        # Match CrossOver: equality alone does not create a fresh cross.
        for j in range(i - 1, max(142, self.p.fast_period - 2), -1):
            gap = self.fast[j-i] - self.ma144[j]
            if gap != 0:
                return side * gap < 0
        return False

    def _guard_thresholds(self, i, entry):
        return self.p.guard_pct, self.p.trail_activate_pct, self.p.big_candle_pct

    def next(self):
        if not self.pre_next() or self.order:
            return
        i = len(self.data) - 1
        if i < max(self.p.atr_period - 1, 3):
            return
        same_cross = self.cross[0] * self.position.size > 0 and hasattr(self.p, 'early_macd')
        if (self.cross[0] and not same_cross) or (not self.position and self._retry_signal(i)):
            self._cancel_guard()
            if self.cross[0]:
                side = 1 if self.cross[0] > 0 else -1
                self.retried = False
                self.early_attempted = False
            else:
                side = self.retry_side
                self.retried = True
                self.log(f'MA{self.p.fast_period}/144同向交叉重入')
            self.retry_side = 0
            self.order = self._enter_side(side, i)
            return
        if not self.position:
            if (getattr(self.p, 'early_macd', False) and not self.retry_side
                    and not self.retried and not self.early_attempted):
                side = 1 if self.hist[i] > 0 else -1
                if (side*self.hist[i] > 0 >= side*self.hist[i-1]
                        and side*(self.fast[0]-self.slow[0]) < 0):
                    self.early_attempted = True
                    self.order = self._enter_side(side, i)
            return

        # Sign-adjust prices so a tighter stop always means a larger value.
        side = 1 if self.position.size > 0 else -1
        entry = self.position.price
        high, low = self.data.high, self.data.low
        adverse = low if side > 0 else high
        thresholds = self._guard_thresholds(i, entry)
        if thresholds is None:
            return
        self.best, self.big, target, reason = guard_update(
            side, entry, self.level, self.best, self.big,
            (self.data.open[0], high[0], low[0], self.data.close[0]),
            self.hist[i], self.hist[i-1], (adverse[-k] for k in (1, 2, 3)),
            *thresholds,
            previous_close=self.data.close[-1] if self.p.include_gap else None)
        if self.virtual:
            self.virtual.advance((self.data.open[0], high[0], low[0], self.data.close[0]),
                                 self.hist[i], self.hist[i-1], (adverse[-k] for k in (1, 2, 3)),
                                 *thresholds, previous_close=self.data.close[-1])
            if self.virtual.level > target:
                target, reason = self.virtual.level, self.virtual.reason
        if target > self.level:
            self._protect(side, target, reason)
        if same_cross and self.guard.exectype == bt.Order.Stop:
            self.retried = False
            self.early_attempted = False
            self.guard.addinfo(virtual_signal=(self.data.close[0], self.atr_values[i]))

    def _enter_side(self, side, i):
        return self.order_target_size(target=side * self.p.fixed_size,
                                      rr_entry=True, signal_atr=self.atr_values[i])


class MA20MA55StageGuardCStrategy(MA20MA55StageGuardStrategy):
    """C版仅在成本保护或结构止盈成交后允许一次同向重入。"""
    params = (('reenter_after_stop', True),)

    def notify_order(self, order):
        super().notify_order(order)
        reason = order.info.get('guard_reason')
        if order.status == order.Completed and reason and reason not in ('成本保护', '结构止盈'):
            self.retry_side = 0


class MA20MA55StageGuardC1Strategy(MA20MA55StageGuardCStrategy):
    """C1 含跳空，浮盈 3% 启动，前收至本收同向涨跌幅 1.2%。"""
    params = (('trail_activate_pct', 3.), ('big_candle_pct', 1.2), ('include_gap', True))


class MA20MA55StageGuardC1PlusStrategy(MA20MA55StageGuardC1Strategy):
    """C1+ attaches a virtual guard without placing another entry order."""
    params = (('early_macd', False),)

    def attach_virtual(self, order, signal_close, atr):
        side = 1 if order.issell() else -1
        self.virtual = VirtualGuard(side, signal_close, atr, self.p.price_tick, self.p.sl_atr)
        if self.virtual.level > self.level:
            self.level = self.virtual.level
            order.created.price = side*self.level
            order.addinfo(guard_reason=self.virtual.reason)
        self.log(f'C1+ 按交叉确认收盘价虚拟开仓 {signal_close:g}，有效保护 {side*self.level:g}')


class MA20MA55StageGuardC2Strategy(MA20MA55StageGuardCStrategy):
    """C2 含跳空，浮盈 3% 启动，前收至本收同向涨跌幅 1.4%。"""
    params = (('trail_activate_pct', 3.), ('big_candle_pct', 1.4), ('include_gap', True))


class MA20MA55StageGuardCATRStrategy(MA20MA55StageGuardCStrategy):
    """C-ATR：保本/启动按入场冻结 ATR 缩放，大 K 线门槛按当根 ATR 动态缩放（含跳空）。"""
    params = (
        ('guard_atr', 3.0),
        ('trail_atr', 5.0),
        ('big_atr', 2.0),
        ('include_gap', True),
    )

    @classmethod
    def validate_params(cls, params):
        p = {**dict(cls.params._getitems()), **params}
        if type(p['reenter_after_stop']) is not bool:
            raise ValueError('MA144重入开关须为布尔值')
        for key in ('fast_period', 'slow_period', 'atr_period', 'fixed_size'):
            if type(p[key]) is not int or p[key] < 1:
                raise ValueError('均线周期、ATR周期及手数须为正整数')
        if p['fast_period'] >= p['slow_period'] or p['size_mode'] != 'fixed':
            raise ValueError('快线须短于慢线，分阶段策略使用固定手数')
        for key in ('sl_atr', 'price_tick', 'guard_atr', 'trail_atr', 'big_atr'):
            v = p[key]
            if type(v) not in (int, float) or not isfinite(v) or v <= 0:
                raise ValueError('ATR倍数和报价单位须为正数')
        if not p['guard_atr'] < p['trail_atr']:
            raise ValueError('保本ATR倍数须低于结构启动ATR倍数')

    def __init__(self):
        super().__init__()
        self.entry_atr = 0.0

    def install_rr_protection(self, order):
        self.entry_atr = float(order.info['signal_atr'])
        return super().install_rr_protection(order)

    def _guard_thresholds(self, i, entry):
        prev_c = self.data.close[-1] if self.p.include_gap else self.data.open[0]
        cur_atr = self.atr_values[i]
        if not (isfinite(self.entry_atr) and self.entry_atr > 0 and isfinite(cur_atr) and cur_atr > 0 and entry > 0 and prev_c > 0):
            return
        g_pct = (self.p.guard_atr * self.entry_atr / entry) * 100.0
        t_pct = (self.p.trail_atr * self.entry_atr / entry) * 100.0
        b_pct = (self.p.big_atr * cur_atr / prev_c) * 100.0
        return g_pct, t_pct, b_pct


class MA20MA55StageGuardCATR1Strategy(MA20MA55StageGuardCATRStrategy):
    """C-ATR1 含跳空，1.0/3A/5A/2A（大 K 线随当根 ATR 缩放）。"""
    params = (('sl_atr', 1.0), ('guard_atr', 3.0), ('trail_atr', 5.0), ('big_atr', 2.0), ('include_gap', True))


class MA20MA55StageGuardCATR2Strategy(MA20MA55StageGuardCATRStrategy):
    """C-ATR2 含跳空，1.25/3A/5A/2A（大 K 线随当根 ATR 缩放）。"""
    params = (('sl_atr', 1.25), ('guard_atr', 3.0), ('trail_atr', 5.0), ('big_atr', 2.0), ('include_gap', True))


class MA20MA55StageGuardCATRBalancedStrategy(MA20MA55StageGuardCATRStrategy):
    '''C-ATR 均衡版，信号 ATR 止损 1 倍、保本 2 倍、启动 5 倍，大 K 线按当根 ATR 的 1.5 倍。'''
    params = (('sl_atr', 1.0), ('guard_atr', 2.0), ('trail_atr', 5.0), ('big_atr', 1.5), ('include_gap', True))


class MA20MA55Dual90Strategy(MA20MA55StageGuardCStrategy):
    """日线 MA55 方向过滤，双周期强收盘例外，MA144 补入。"""
    params = (('include_gap', False),)

    def __init__(self):
        super().__init__()
        self.independent = False
        self.daily = self.data.p.dataname[['DaySlope', 'DayClose', 'DayLow', 'DayHigh']].values

    @staticmethod
    def strong(side, close, low, high):
        return high > low and 100 * (close-low if side > 0 else high-close) >= 90 * (high-low)

    def _enter_side(self, side, i):
        primary = bool(self.cross[0])
        if primary:
            self.independent = False
        slope, close, low, high = self.daily[i]
        if not isfinite(slope):
            self.log('日线不足56根，跳过开仓')
            return self.close() if self.position else None
        if self.independent or side * slope < 0:
            if not (self.strong(side, close, low, high) and
                    self.strong(side, self.data.close[0], self.data.low[0], self.data.high[0])):
                self.log('日线拒绝 ' + str(self.data.datetime.datetime(0)))
                if primary and self.p.reenter_after_stop:
                    self.independent = True
                    self.retry_side = side
                    self.stopped_at = i
                return self.close() if self.position else None
            self.log(('独立开仓 ' if self.independent else '双周期例外 ') + str(self.data.datetime.datetime(0)))
        self.independent = False
        return super()._enter_side(side, i)


STAGE_C_STRATEGIES = frozenset(cls.__name__ for cls in (
    MA20MA55StageGuardCStrategy, MA20MA55StageGuardC1Strategy, MA20MA55StageGuardC1PlusStrategy, MA20MA55StageGuardC2Strategy,
    MA20MA55StageGuardCATRStrategy, MA20MA55StageGuardCATR1Strategy, MA20MA55StageGuardCATR2Strategy,
    MA20MA55StageGuardCATRBalancedStrategy,
))
