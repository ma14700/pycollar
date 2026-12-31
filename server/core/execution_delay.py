"""Delay signal market orders by observed bars, preserving normal broker fills."""
import re

import backtrader as bt


def execution_delay_params(params):
    result = {}
    for key, label in [('entry_delay_bars', '开仓 K 线'), ('exit_delay_bars', '平仓 K 线')]:
        value = params.get(key, 0)
        if isinstance(value, bool) or not re.fullmatch(r'0|[1-9]\d*', str(value)):
            raise ValueError(f'{label}必须为大于等于 0 的整数，0 表示不额外延迟，在下一根开盘成交')
        result[key] = int(value)
    return result


class SignalDelayBroker(bt.brokers.BackBroker):
    params = (('entry_delay_bars', 0), ('exit_delay_bars', 0))

    def submit(self, order, check=True):
        position = self.getposition(order.data).size
        size = order.created.size
        # Even with negative free cash, closing a position must remain possible.
        # BackBroker's actual execution still checks cash for any opening leg.
        if position * size < 0 and abs(size) <= abs(position) and not order.info.get('fixed_cross_entry'):
            check = False
        if order.exectype == bt.Order.Market:
            if order.info.get('force_execution', False):
                kind, delay = 'forced_exit', 1
            elif order.info.get('fixed_cross_entry'):
                kind, delay = 'entry', self.p.entry_delay_bars
            elif position * size < 0:
                reversing = abs(size) > abs(position)
                kind = 'reversal' if reversing else 'exit'
                delay = max(self.p.entry_delay_bars, self.p.exit_delay_bars) if reversing else self.p.exit_delay_bars
            else:
                kind, delay = 'entry', self.p.entry_delay_bars
            # Zero opts out of extra waiting. A close-confirmed signal still
            # executes at the next available open; existing positive offsets keep their meaning.
            configured_delay = delay
            delay = max(1, delay)
            order.addinfo(signal_bar=len(order.data), execution_bar=len(order.data) + delay,
                          execution_delay_bars=delay, configured_delay_bars=configured_delay, execution_kind=kind,
                          signal_time=order.info.get('signal_time', order.data.datetime.datetime(0).isoformat(sep=' ')))
            if delay > 1:
                label = {'entry': '开仓', 'exit': '平仓', 'reversal': '反手'}[kind]
                order.owner.log(f'待执行信号: {label}将在信号后第 {delay} 根 K 线开盘尝试成交')
        return super().submit(order, check=check)

    def _try_exec_market(self, order, popen, phigh, plow):
        if len(order.data) < order.info.get('execution_bar', 0):
            return
        if order.info.get('fixed_cross_entry'):
            if order.data.datetime[0] <= order.created.dt or self.getposition(order.data).size:
                return
            _, opening, high, low, _ = order.owner._current_quarters()[0]
            price = (self._slip_up(high, opening, doslip=self.p.slip_open) if order.isbuy()
                     else self._slip_down(low, opening, doslip=self.p.slip_open))
            if price is None or not order.owner.accepts_entry_price(order, price):
                order.addinfo(cross_entry_outside_range=True)
                order.cancel()
                self.notify(order)
                return
            self._execute(order, ago=0, price=price)
        else:
            super()._try_exec_market(order, popen, phigh, plow)
        if order.status == order.Completed and order.info.get('fixed_cross_market_exit'):
            order.owner.settle_fixed_cross_exit(order)
        children = []
        if order.status == order.Completed and order.info.get('rr_entry'):
            # Install protection before this bar's range is processed, using
            # the actual fill and the ATR frozen on the signal bar.
            children = order.owner.install_rr_protection(order)
        elif order.info.get('fusion_exit') and order.executed.size:
            children = order.owner.sync_fusion_exit(order)
        for child in reversed(children):
            self.pending.remove(child)
            self.pending.appendleft(child)

    def _try_exec_stop(self, order, popen, phigh, plow, pcreated, pclose):
        virtual_signal = order.info.pop('virtual_signal', None)
        if virtual_signal is not None:
            order.owner.attach_virtual(order, *virtual_signal)
            pcreated = order.created.price
        if order.info.get('fixed_cross_protection'):
            exit_fill = order.owner.fixed_cross_exit()
            if exit_fill is None:
                return
            stamp, price, reason, high, low, at_open = exit_fill
            if reason != 'take_profit':
                slip = not at_open or self.p.slip_open
                price = (self._slip_up(high, price, doslip=slip) if order.isbuy()
                         else self._slip_down(low, price, doslip=slip))
                # A stop must still fill when slippage exceeds the observed range.
                if price is None:
                    price = high if order.isbuy() else low
            order.addinfo(rr_reason=reason, intrabar_bar_start=order.data.datetime.datetime(0))
            self._execute(order, ago=0, price=price, dtcoc=bt.date2num(stamp.to_pydatetime()))
            if order.status == order.Completed:
                order.owner.settle_fixed_cross_exit(order)
            return
        fusion_stop = order.info.get('fusion_stop')
        if fusion_stop and order.owner.intrabar_breakeven:
            protection = order.owner.evaluate_intrabar_protection(order)
            if protection.stop_time is None:
                return
            price = protection.stop if protection.gap_open is None else protection.gap_open
            slip = protection.gap_open is None or self.p.slip_open
            price = self._slip_up(phigh, price, doslip=slip) if order.isbuy() else self._slip_down(plow, price, doslip=slip)
            order.addinfo(fusion_bar_start=order.data.datetime.datetime(0))
            self._execute(order, ago=0, price=price, dtcoc=bt.date2num(protection.stop_time.to_pydatetime()))
        else:
            super()._try_exec_stop(order, popen, phigh, plow, pcreated, pclose)
        if fusion_stop and order.status == order.Completed:
            order.owner.cancel_fusion_signals()

    def next(self):
        if self.p.checksubmit and any(order.info.get('fusion_exit') for order in self.submitted):
            self.check_submitted()
        for order in list(self.pending):
            if (order.alive() and order.exectype == bt.Order.Market
                    and order.info.get('rr_reason')
                    and len(order.data) >= order.info.get('execution_bar', 0)):
                self.pending.remove(order)
                self.pending.appendleft(order)
        # An opening gap through a target happens before the intrabar range.
        # Otherwise stops are queued first: ambiguous bars use stop-first fills.
        for order in list(self.pending):
            if order.alive() and order.info.get('rr_reason') == 'take_profit':
                price = order.data.open[0]
                hit = price <= order.created.price if order.isbuy() else price >= order.created.price
                if hit:
                    self.pending.remove(order)
                    self.pending.appendleft(order)
        for order in list(self.pending):
            if order.alive() and order.info.get('rr_reason') == 'stop_loss':
                price = order.data.open[0]
                hit = price >= order.created.price if order.isbuy() else price <= order.created.price
                if hit:
                    self.pending.remove(order)
                    self.pending.appendleft(order)
        super().next()
