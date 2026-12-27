"""MA20/55 顺势突破 + 限追 + 激活式 ATR 吊灯移动止盈策略。"""
import math

import backtrader as bt

from .strategy_base import BaseStrategy


class MA20MA55ATRChandelierStrategy(BaseStrategy):
    """MA20/55 趋势过滤 + 限追 + 初始 ATR 止损 + 浮盈激活 ATR 吊灯移动止盈。

    核心交易规则（严格按已完成 K 线确认，无未来函数）：
    1. 入场信号（entry_mode 可切换）：
       - breakout（默认）：MA20 > MA55 且收盘价向上突破前 breakout_bars 根最高价做多；空头对称。
       - crossover：MA20 上穿 MA55 金叉做多，MA20 下穿 MA55 死叉做空。
    2. 限追过滤（max_dist_atr > 0 时生效）：
       - 信号根收盘价距 MA55 不超过 max_dist_atr * ATR(atr_period)，防止大幅追高杀跌。
    3. 初始硬止损（开仓当根即刻生效）：
       - 通过 SignalDelayBroker 的 rr_entry / install_rr_protection 钩子，
         在真实开仓成交瞬间按信号根冻结的 ATR 计算 1R = sl_atr * signal_atr，
         挂出初始 Stop 保护单，避免入场当根无保护暴露。
    4. 激活式移动止盈（只朝有利方向推进，不封顶利润；trail_mode 可切换）：
       - 在每根已完成 K 线收盘后更新持仓期间极值（多单最高价 / 空单最低价）。
       - 若 activate_r > 0，仅当顺向最大浮盈达到 activate_r * 1R 后才激活移动止盈；
         activate_r == 0 表示开仓后立即启动。
       - trail_mode='chandelier'（默认）：多单 extreme - trail_atr * ATR，空单 extreme + trail_atr * ATR。
       - trail_mode='swing'（近 N 根高低点外扩，对应“下影线外扩”）：
         多单取近 swing_bars 根已收盘 K 线最低价再下让缓冲量；空单对称取最高价再上让缓冲量。
         缓冲量支持 swing_buffer_mode='atr'（倍 ATR）/ 'pct'（百分比）/ 'points'（固定点数）。
       - 新止盈位仅在严格优于当前止损/止盈位时更新，并在下一根 K 线生效；
         若当前收盘价已越过新止盈位，则改为下根开盘市价平仓。
    5. 离场后空仓等待下一次新信号，不做硬反手。

    注：ATR 采用 SMA(TR, atr_period) 口径，与前期研究及双盲审计脚本保持严格一致。
    """

    params = (
        ('entry_mode', 'breakout'),
        ('fast_period', 20),
        ('slow_period', 55),
        ('breakout_bars', 12),
        ('atr_period', 14),
        ('max_dist_atr', 2.5),
        ('sl_atr', 2.0),
        ('activate_r', 1.0),
        ('trail_mode', 'chandelier'),
        ('trail_atr', 2.5),
        ('swing_bars', 4),
        ('swing_buffer_mode', 'atr'),
        ('swing_buffer_value', 0.3),
        ('swing_trend_bar_only', False),
        ('swing_min_body_atr', 0.0),
    )

    @classmethod
    def validate_params(cls, params):
        """校验入场模式、均线/突破/ATR 周期、限追倍数与吊灯风控参数。"""
        entry_mode = params.get('entry_mode', cls.params.entry_mode)
        if entry_mode not in ('breakout', 'crossover'):
            raise ValueError('入场模式必须为 breakout 或 crossover')

        trail_mode = params.get('trail_mode', cls.params.trail_mode)
        if trail_mode not in ('chandelier', 'swing'):
            raise ValueError('移动止盈模式必须为 chandelier 或 swing')

        swing_buffer_mode = params.get('swing_buffer_mode', cls.params.swing_buffer_mode)
        if swing_buffer_mode not in ('atr', 'pct', 'points'):
            raise ValueError('高低点外扩单位必须为 atr、pct 或 points')

        swing_trend_bar_only = params.get('swing_trend_bar_only', cls.params.swing_trend_bar_only)
        if not isinstance(swing_trend_bar_only, bool):
            raise ValueError('仅顺向K线抬升开关必须为布尔值')

        for key, label in (
            ('fast_period', '快均线周期'),
            ('slow_period', '慢均线周期'),
            ('breakout_bars', '突破回看根数'),
            ('atr_period', 'ATR 周期'),
            ('swing_bars', '高低点回看根数'),
            ('fixed_size', '固定手数'),
        ):
            value = params.get(key, getattr(cls.params, key))
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 1
                or int(value) != value
            ):
                raise ValueError(f'{label}必须为正整数')

        if int(params.get('fast_period', cls.params.fast_period)) >= int(params.get('slow_period', cls.params.slow_period)):
            raise ValueError('快均线周期必须小于慢均线周期')

        for key, label in (
            ('max_dist_atr', '限追 ATR 倍数'),
            ('activate_r', '启动吊灯浮盈倍数'),
            ('swing_buffer_value', '高低点外扩值'),
            ('swing_min_body_atr', '最小实体 ATR 倍数'),
        ):
            value = params.get(key, getattr(cls.params, key))
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0
            ):
                raise ValueError(f'{label}必须为大于等于 0 的有限数字')

        for key, label in (
            ('sl_atr', '初始止损 ATR 倍数'),
            ('trail_atr', '吊灯回撤 ATR 倍数'),
        ):
            value = params.get(key, getattr(cls.params, key))
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError(f'{label}必须为大于 0 的有限数字')

        if params.get('size_mode', 'fixed') != 'fixed':
            raise ValueError('20/55 激活式 ATR 吊灯策略使用固定手数')

    @classmethod
    def required_bars(cls, params):
        """返回指标预热所需的最少历史 K 线根数。"""
        return max(
            int(params.get('fast_period', cls.params.fast_period)),
            int(params.get('slow_period', cls.params.slow_period)),
            int(params.get('breakout_bars', cls.params.breakout_bars)),
            int(params.get('atr_period', cls.params.atr_period)),
            int(params.get('swing_bars', cls.params.swing_bars)),
        ) + 2

    def __init__(self):
        super().__init__()
        self.validate_params(dict(self.p._getkwargs()))
        if not hasattr(self.broker, '_try_exec_market') or not hasattr(self.broker.p, 'entry_delay_bars'):
            raise ValueError('该策略需要 SignalDelayBroker，以保证开仓当根止损生效')

        self.ma_fast = bt.ind.SMA(self.data.close, period=int(self.p.fast_period))
        self.ma_slow = bt.ind.SMA(self.data.close, period=int(self.p.slow_period))
        self.crossover = bt.ind.CrossOver(self.ma_fast, self.ma_slow)
        self.prev_high = bt.ind.Highest(self.data.high(-1), period=int(self.p.breakout_bars))
        self.prev_low = bt.ind.Lowest(self.data.low(-1), period=int(self.p.breakout_bars))
        self.true_range = bt.ind.TrueRange(self.data)
        self.atr = bt.ind.SMA(self.true_range, period=int(self.p.atr_period))

        self.entry_order = None
        self.stop_order = None
        self.stop_refs = set()
        self.trade_plan = None
        self.risk_reward_trades = []
        self._reset_position_state()

    def _reset_position_state(self):
        """重置当前持仓的吊灯跟踪与初始风险状态。"""
        self.direction = 0
        self.trail_entry_price = None
        self.init_risk = None
        self.stop_price = None
        self.extreme = None
        self.trail_armed = False

    def _cancel_stop(self):
        """撤销当前尚未成交的止损/吊灯保护单。"""
        if self.stop_order is not None and self.stop_order.alive():
            self.cancel(self.stop_order)
        self.stop_order = None

    def _entry_signal(self):
        """基于当前已收盘 K 线判定多(1)/空(-1)/无信号(0)，并应用限追过滤。"""
        atr_val = float(self.atr[0])
        slow_val = float(self.ma_slow[0])
        fast_val = float(self.ma_fast[0])
        close_now = float(self.data.close[0])
        close_prev = float(self.data.close[-1])

        if not (math.isfinite(atr_val) and atr_val > 0 and math.isfinite(slow_val) and math.isfinite(fast_val)):
            return 0

        max_dist = float(self.p.max_dist_atr)
        if max_dist > 0 and abs(close_now - slow_val) / atr_val > max_dist:
            return 0

        if self.p.entry_mode == 'crossover':
            cross = self.crossover[0]
            return 1 if cross > 0 else (-1 if cross < 0 else 0)

        # breakout 模式：均线顺势排列 + 收盘价突破前 N 根高低点
        hh = float(self.prev_high[0])
        ll = float(self.prev_low[0])
        if not (math.isfinite(hh) and math.isfinite(ll)):
            return 0
        if fast_val > slow_val and close_now > hh and close_prev <= hh:
            return 1
        if fast_val < slow_val and close_now < ll and close_prev >= ll:
            return -1
        return 0

    def install_rr_protection(self, order):
        """在开仓成交瞬间挂载初始 ATR 硬止损单，确保当根保护即刻生效。"""
        sig_atr = float(order.info['rr_signal_atr'])
        price = float(order.executed.price)
        size = order.executed.size
        direction = 1 if size > 0 else -1
        risk = float(self.p.sl_atr) * sig_atr
        stop = price - direction * risk

        self.direction = direction
        self.trail_entry_price = price
        self.init_risk = risk
        self.stop_price = stop
        self.extreme = price
        self.trail_armed = float(self.p.activate_r) <= 0.0

        self.trade_plan = {
            'direction': direction,
            'entry_date': self.data.datetime.datetime(0).isoformat(sep=' '),
            'entry_price': price,
            'signal_atr': sig_atr,
            'risk_points': risk,
            'risk_amount': risk * abs(size) * self.p.contract_multiplier,
            'initial_stop': stop,
            'trail_armed_date': None,
            'exit_stop': stop,
        }

        close_fn = self.sell if direction > 0 else self.buy
        self.stop_order = close_fn(
            size=abs(size),
            price=stop,
            exectype=bt.Order.Stop,
            rr_reason='initial_stop',
        )
        self.stop_refs.add(self.stop_order.ref)
        self.log(
            f'吊灯风险计划: 成交 {price:.2f}, 信号ATR={sig_atr:.2f}, '
            f'1R={risk:.2f}点, 初始止损={stop:.2f}'
        )
        return [self.stop_order]

    def _swing_buffer(self, base_price, atr_now):
        """按配置的单位（atr/pct/points）计算近 N 根高低点外扩缓冲量。"""
        mode = self.p.swing_buffer_mode
        val = float(self.p.swing_buffer_value)
        if mode == 'atr':
            return val * atr_now
        if mode == 'pct':
            return base_price * (val / 100.0)
        return val

    def _trailing_candidate(self, is_long, atr_now):
        """计算当前收盘后的候选移动止盈位（吊灯或近 N 根高低点外扩）。"""
        if self.p.trail_mode == 'swing':
            min_body_atr = float(self.p.swing_min_body_atr)
            if self.p.swing_trend_bar_only or min_body_atr > 0:
                open_now = float(self.data.open[0])
                close_now = float(self.data.close[0])
                if self.p.swing_trend_bar_only:
                    is_trend_bar = (close_now > open_now) if is_long else (close_now < open_now)
                    if not is_trend_bar:
                        return None
                if min_body_atr > 0 and abs(close_now - open_now) < min_body_atr * atr_now:
                    return None
            lookback = min(int(self.p.swing_bars), len(self.data))
            if is_long:
                base = min(float(self.data.low[-k]) for k in range(lookback))
                return base - self._swing_buffer(base, atr_now)
            base = max(float(self.data.high[-k]) for k in range(lookback))
            return base + self._swing_buffer(base, atr_now)

        trail_k = float(self.p.trail_atr)
        return (self.extreme - trail_k * atr_now) if is_long else (self.extreme + trail_k * atr_now)

    def _sync_stop_order(self, new_stop, reason):
        """仅在止损/吊灯位严格更优时更新保护单；收盘已跌破则下根开盘市价平仓。"""
        if self.position.size == 0 or new_stop is None:
            return
        size = self.position.size
        close_now = float(self.data.close[0])

        # 若收盘价已越过新的吊灯价，直接改为下根开盘市价平仓，避免在无效价位挂 Stop
        if (size > 0 and close_now <= new_stop) or (size < 0 and close_now >= new_stop):
            if (
                self.stop_order is not None
                and self.stop_order.alive()
                and self.stop_order.exectype == bt.Order.Market
            ):
                return
            self._cancel_stop()
            self.stop_price = new_stop
            if self.trade_plan is not None:
                self.trade_plan['exit_stop'] = new_stop
            self.stop_order = self.close(exectype=bt.Order.Market, rr_reason=f'{reason}_close')
            self.stop_refs.add(self.stop_order.ref)
            self.log(f'吊灯止盈收盘触发(下根开盘平仓): 止盈位 {new_stop:.2f}, 当前收盘 {close_now:.2f}')
            return

        if (
            self.stop_price is not None
            and abs(new_stop - self.stop_price) < 1e-9
            and self.stop_order is not None
            and self.stop_order.alive()
        ):
            return

        self._cancel_stop()
        self.stop_price = new_stop
        if self.trade_plan is not None:
            self.trade_plan['exit_stop'] = new_stop
        close_fn = self.sell if size > 0 else self.buy
        self.stop_order = close_fn(
            size=abs(size),
            price=new_stop,
            exectype=bt.Order.Stop,
            rr_reason=reason,
        )
        self.stop_refs.add(self.stop_order.ref)
        self.log(f'更新移动止盈({reason}): 新止盈位 {new_stop:.2f} (极值 {self.extreme:.2f})')

    def notify_order(self, order):
        """区分保护单与主开仓单，避免撤保护单时误清主单引用。"""
        if order.ref in self.stop_refs:
            if order.status == order.Completed:
                reason = order.info.get('rr_reason', 'stop')
                label = 'ATR吊灯止盈成交' if 'chandelier' in reason else ('高低点外扩止盈成交' if 'swing' in reason else '初始ATR止损成交')
                if self.trade_plan is not None:
                    self.trade_plan.update(
                        exit_reason=reason,
                        exit_price=float(order.executed.price),
                        exit_date=self.data.datetime.datetime(0).isoformat(sep=' '),
                    )
                self.log(f'{label}: 价格 {order.executed.price:.2f}, 手数 {order.executed.size}')
                self.stop_order = None
                self._reset_position_state()
            if order.status in (order.Completed, order.Canceled, order.Margin, order.Rejected, order.Expired):
                self.stop_refs.discard(order.ref)
                if self.stop_order is not None and self.stop_order.ref == order.ref:
                    self.stop_order = None
            return

        super().notify_order(order)
        if self.entry_order is not None and order.ref == self.entry_order.ref and not order.alive():
            self.entry_order = None

    def notify_trade(self, trade):
        """平仓完成后归档单笔 R 倍数与风控明细。"""
        super().notify_trade(trade)
        if trade.isclosed and self.trade_plan is not None:
            plan = self.trade_plan
            risk_amt = plan.get('risk_amount') or 0.0
            self.risk_reward_trades.append({
                **plan,
                'net_profit': trade.pnlcomm,
                'net_r': (trade.pnlcomm / risk_amt) if risk_amt > 0 else 0.0,
            })
            self.trade_plan = None

    def pre_next(self):
        """回测期末强平前先撤销存活的保护单与入场单，防止末根反向开仓。"""
        if not self.p.disable_auto_close and self.at_backtest_end():
            if self.entry_order is not None and self.entry_order.alive():
                self.cancel(self.entry_order)
                self.entry_order = None
            self._cancel_stop()
        return super().pre_next()

    def next(self):
        if not self.pre_next():
            return
        if self.entry_order is not None and self.entry_order.alive():
            return

        # 持仓期间：收盘后更新极值、激活状态与吊灯止盈位（供下一根 K 线生效）
        if self.position.size != 0:
            if self.init_risk is None or self.trail_entry_price is None:
                return
            atr_now = float(self.atr[0])
            if not (math.isfinite(atr_now) and atr_now > 0):
                return
            high_now = float(self.data.high[0])
            low_now = float(self.data.low[0])
            activate_dist = float(self.p.activate_r) * self.init_risk

            if self.position.size > 0:
                self.extreme = high_now if self.extreme is None else max(self.extreme, high_now)
                if not self.trail_armed and (self.extreme - self.trail_entry_price) >= activate_dist:
                    self.trail_armed = True
                    if self.trade_plan is not None:
                        self.trade_plan['trail_armed_date'] = self.data.datetime.datetime(0).isoformat(sep=' ')
                    self.log(
                        f'激活移动止盈: 多单最大浮盈 {self.extreme - self.trail_entry_price:.2f} '
                        f'>= {activate_dist:.2f} ({self.p.activate_r:g}R)'
                    )
                if self.trail_armed:
                    candidate = self._trailing_candidate(True, atr_now)
                    if candidate is not None and (self.stop_price is None or candidate > self.stop_price + 1e-9):
                        self._sync_stop_order(candidate, f'{self.p.trail_mode}_trail')
            else:
                self.extreme = low_now if self.extreme is None else min(self.extreme, low_now)
                if not self.trail_armed and (self.trail_entry_price - self.extreme) >= activate_dist:
                    self.trail_armed = True
                    if self.trade_plan is not None:
                        self.trade_plan['trail_armed_date'] = self.data.datetime.datetime(0).isoformat(sep=' ')
                    self.log(
                        f'激活移动止盈: 空单最大浮盈 {self.trail_entry_price - self.extreme:.2f} '
                        f'>= {activate_dist:.2f} ({self.p.activate_r:g}R)'
                    )
                if self.trail_armed:
                    candidate = self._trailing_candidate(False, atr_now)
                    if candidate is not None and (self.stop_price is None or candidate < self.stop_price - 1e-9):
                        self._sync_stop_order(candidate, f'{self.p.trail_mode}_trail')
            return

        # 空仓期间：检查入场信号
        sig = self._entry_signal()
        if sig == 0:
            return
        sig_atr = float(self.atr[0])
        side = self.buy if sig > 0 else self.sell
        label = '突破' if self.p.entry_mode == 'breakout' else '交叉'
        self.log(f'{"做多" if sig > 0 else "做空"}信号 (MA20/55{label}): 信号ATR={sig_atr:.2f}')
        self.entry_order = side(
            size=int(self.p.fixed_size),
            rr_entry=True,
            rr_signal_atr=sig_atr,
        )


class MA20MA55BreakoutSwingBullStrategy(MA20MA55ATRChandelierStrategy):
    """Presets: MA20/55 破12 + 限追2.5ATR + 止损2.0ATR + 启1R后仅顺向阳/阴线抬 Low-0.3ATR / High+0.3ATR。"""

    params = (
        ('entry_mode', 'breakout'),
        ('fast_period', 20),
        ('slow_period', 55),
        ('breakout_bars', 12),
        ('atr_period', 14),
        ('max_dist_atr', 2.5),
        ('sl_atr', 2.0),
        ('activate_r', 1.0),
        ('trail_mode', 'swing'),
        ('trail_atr', 2.5),
        ('swing_bars', 1),
        ('swing_buffer_mode', 'atr'),
        ('swing_buffer_value', 0.3),
        ('swing_trend_bar_only', True),
        ('swing_min_body_atr', 0.0),
    )
