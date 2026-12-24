"""20/55 双均线交叉 + 百分比激活的大阳线/大阴线结构移动止盈策略。"""
import math

import backtrader as bt

from .strategy_base import BaseStrategy


class MA20MA55BigCandleTrailStrategy(BaseStrategy):
    """20/55 双均线多空反手，浮盈超过指定百分比后按最近大阳/大阴线结构移动止盈。

    交易规则（严格按已完成 K 线确认，无未来函数）：
    1. 入场与原止损逻辑：
       - MA20 上穿 MA55（金叉）做多/反手；MA20 下穿 MA55（死叉）做空/反手。
       - 未激活或未触及移动止盈时，不设固定硬止损，沿用反向交叉平仓反手。
    2. 移动止盈激活（按百分比，跨品种与跨价格中枢自适应）：
       - 多单：持仓期间最高价相对开仓均价涨幅 >= trail_activate_pct (%) 时激活。
       - 空单：持仓期间最低价相对开仓均价跌幅 >= trail_activate_pct (%) 时激活。
    3. 结构移动止盈位（只朝有利方向移动，不回退）：
       - 多单：在已收盘 K 线上寻找持仓内最近一根大阳线（Close > Open 且 (Close - Open) / Open * 100 >= big_candle_pct），
         将止盈位上移至该大阳线最低价 Low。
       - 空单：对称寻找持仓内最近一根大阴线（Close < Open 且 (Open - Close) / Open * 100 >= big_candle_pct），
         将止盈位下移至该大阴线最高价 High。
       - 若开启 breakeven_floor（默认开启），激活后的止盈位至少不劣于开仓成本价。
       - 移动止盈单在下根 K 线生效；若当前收盘价已跌破/升破新止盈位，则下根开盘市价平仓。
    4. 止盈后状态：全仓落袋，空仓等待下一次新的金叉或死叉信号。
    """

    params = (
        ('fast_period', 20),
        ('slow_period', 55),
        ('trail_activate_pct', 5.0),
        ('big_candle_pct', 1.5),
        ('breakeven_floor', True),
    )

    @classmethod
    def validate_params(cls, params):
        """校验均线周期、手数、激活百分比、大阳线幅度百分比与保本底线开关。"""
        for key, label in (
            ('fast_period', '快均线周期'),
            ('slow_period', '慢均线周期'),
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

        fast = int(params.get('fast_period', cls.params.fast_period))
        slow = int(params.get('slow_period', cls.params.slow_period))
        if fast >= slow:
            raise ValueError('快均线周期必须小于慢均线周期')

        for key, label in (
            ('trail_activate_pct', '启动移动止盈盈利百分比'),
            ('big_candle_pct', '大阳/大阴线实体百分比'),
        ):
            value = params.get(key, getattr(cls.params, key))
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
                or value >= 100
            ):
                raise ValueError(f'{label}必须为大于 0 且小于 100 的有限数字')

        breakeven_floor = params.get('breakeven_floor', cls.params.breakeven_floor)
        if not isinstance(breakeven_floor, bool):
            raise ValueError('保本底线开关必须为布尔值')

        if params.get('size_mode', 'fixed') != 'fixed':
            raise ValueError('20/55 百分比大阳线移动止盈策略使用固定手数')

    @classmethod
    def required_bars(cls, params):
        """返回均线交叉所需的最少历史 K 线根数。"""
        return max(
            int(params.get('fast_period', cls.params.fast_period)),
            int(params.get('slow_period', cls.params.slow_period)),
        ) + 1

    def __init__(self):
        super().__init__()
        self.validate_params(dict(self.p._getkwargs()))
        self.ma_fast = bt.ind.SMA(period=int(self.p.fast_period))
        self.ma_slow = bt.ind.SMA(period=int(self.p.slow_period))
        self.crossover = bt.ind.CrossOver(self.ma_fast, self.ma_slow)

        self.trail_order = None
        self.trail_refs = set()
        self._reset_position_state()

    def _reset_position_state(self):
        """重置当前持仓的浮盈与大阳/大阴线结构跟踪状态。"""
        self.active_trail = False
        self.trail_price = None
        self.best_fav_pct = 0.0
        self.last_big_low = None
        self.last_big_high = None

    def cancel_trail(self):
        """撤销当前尚未成交的移动止盈保护单。"""
        if self.trail_order is not None and self.trail_order.alive():
            self.cancel(self.trail_order)
        self.trail_order = None

    def _is_big_bull_candle(self, open_price, close_price):
        """判断当前已完成 K 线是否为满足实体百分比阈值的大阳线。"""
        if open_price <= 0 or close_price <= open_price:
            return False
        return ((close_price - open_price) / open_price) * 100.0 >= float(self.p.big_candle_pct)

    def _is_big_bear_candle(self, open_price, close_price):
        """判断当前已完成 K 线是否为满足实体百分比阈值的大阴线。"""
        if open_price <= 0 or close_price >= open_price:
            return False
        return ((open_price - close_price) / open_price) * 100.0 >= float(self.p.big_candle_pct)

    def _sync_trail_order(self, target_price):
        """同步移动止盈单；若当前收盘已越过目标价，则改为下根开盘市价平仓。"""
        if target_price is None or self.position.size == 0:
            return
        size = self.position.size
        close_now = float(self.data.close[0])
        if (size > 0 and close_now <= target_price) or (size < 0 and close_now >= target_price):
            if (
                self.trail_order is not None
                and self.trail_order.alive()
                and self.trail_order.exectype == bt.Order.Market
            ):
                return
            self.cancel_trail()
            self.trail_price = target_price
            self.trail_order = self.close(exectype=bt.Order.Market)
            self.trail_refs.add(self.trail_order.ref)
            self.log(f'大阳线移动止盈收盘触发(下根开盘平仓): 止盈位 {target_price:.2f}, 当前收盘 {close_now:.2f}')
            return

        if (
            self.trail_price is not None
            and abs(target_price - self.trail_price) < 1e-9
            and self.trail_order is not None
            and self.trail_order.alive()
        ):
            return

        self.cancel_trail()
        self.trail_price = target_price
        if size > 0:
            self.trail_order = self.sell(size=abs(size), price=target_price, exectype=bt.Order.Stop)
        else:
            self.trail_order = self.buy(size=abs(size), price=target_price, exectype=bt.Order.Stop)
        self.trail_refs.add(self.trail_order.ref)
        self.log(f'更新大阳线移动止盈: 止盈位 {target_price:.2f} (开仓均价 {self.position.price:.2f})')

    def notify_order(self, order):
        """区分移动止盈保护单与主信号单，避免撤保护单时误清主单状态。"""
        if order.ref in self.trail_refs:
            if order.status == order.Completed:
                self.log(f'大阳线移动止盈成交: 价格 {order.executed.price:.2f}, 手数 {order.executed.size}')
                self.trail_order = None
                self._reset_position_state()
            if order.status in (order.Completed, order.Canceled, order.Margin, order.Rejected, order.Expired):
                self.trail_refs.discard(order.ref)
                if self.trail_order is not None and self.trail_order.ref == order.ref:
                    self.trail_order = None
            return

        super().notify_order(order)
        if order.status == order.Completed:
            self.cancel_trail()
            self._reset_position_state()

    def pre_next(self):
        """回测期末强平前先撤销存活的移动止盈单，防止最后一根 K 线反向开出幽灵仓。"""
        if not self.p.disable_auto_close and self.at_backtest_end():
            self.cancel_trail()
        return super().pre_next()

    def next(self):
        if not self.pre_next() or self.order:
            return

        # 1. 反向交叉信号沿用原策略平仓反手逻辑，并先撤销旧移动止盈单
        if self.crossover > 0:
            self.cancel_trail()
            self.log('买入信号 (金叉)')
            self.order = self.order_target_size(target=int(self.p.fixed_size))
            return
        if self.crossover < 0:
            self.cancel_trail()
            self.log('卖出信号 (死叉)')
            self.order = self.order_target_size(target=-int(self.p.fixed_size))
            return

        # 2. 持仓期间在每根已完成 K 线收盘后更新浮盈与大阳/大阴线结构止盈位
        if self.position.size == 0:
            return

        entry = float(self.position.price)
        if entry <= 0:
            return

        open_p = float(self.data.open[0])
        high_p = float(self.data.high[0])
        low_p = float(self.data.low[0])
        close_p = float(self.data.close[0])
        activate_pct = float(self.p.trail_activate_pct)

        if self.position.size > 0:
            fav_pct = ((high_p - entry) / entry) * 100.0
            self.best_fav_pct = max(self.best_fav_pct, fav_pct)
            if self._is_big_bull_candle(open_p, close_p):
                self.last_big_low = low_p
            if not self.active_trail and self.best_fav_pct >= activate_pct:
                self.active_trail = True
                self.log(f'触发移动止盈激活: 多单最大浮盈 {self.best_fav_pct:.2f}% >= {activate_pct:g}%')
            if self.active_trail and self.last_big_low is not None:
                candidate = max(self.last_big_low, entry) if self.p.breakeven_floor else self.last_big_low
                new_stop = candidate if self.trail_price is None else max(self.trail_price, candidate)
                self._sync_trail_order(new_stop)
        else:
            fav_pct = ((entry - low_p) / entry) * 100.0
            self.best_fav_pct = max(self.best_fav_pct, fav_pct)
            if self._is_big_bear_candle(open_p, close_p):
                self.last_big_high = high_p
            if not self.active_trail and self.best_fav_pct >= activate_pct:
                self.active_trail = True
                self.log(f'触发移动止盈激活: 空单最大浮盈 {self.best_fav_pct:.2f}% >= {activate_pct:g}%')
            if self.active_trail and self.last_big_high is not None:
                candidate = min(self.last_big_high, entry) if self.p.breakeven_floor else self.last_big_high
                new_stop = candidate if self.trail_price is None else min(self.trail_price, candidate)
                self._sync_trail_order(new_stop)
