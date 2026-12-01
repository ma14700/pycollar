"""面向策略回测页的 4 套融合 Backtrader 策略（S1 / S1-BE / S1-Win / S2）。"""
from __future__ import annotations

import datetime
import math

import backtrader as bt
import pandas as pd

from .strategy_base import BaseStrategy
from .keep_simple_fusion import quarter_protection


class _FusionBaseStrategy(BaseStrategy):
    """60m 交叉起爆 + 死水跳过 + 回踩补票 1 次 + 硬止损 + 1R 保本 + 两段式止盈基类。"""

    half_rule: str = "always"  # always | after_be | in_profit | never
    intrabar_breakeven = False

    params = (
        ("fast_period", 20),
        ("slow_period", 55),
        ("macd_fast", 12),
        ("macd_slow", 26),
        ("macd_signal", 9),
        ("sl_mult", 1.25),
        ("be_r", 1.0),
        ("max_reentries", 1),
        ("fixed_size", 2),
    )

    @classmethod
    def validate_params(cls, params):
        """校验融合策略的均线、MACD 及固定手数参数合法性。"""
        for key in ("fast_period", "slow_period", "macd_fast", "macd_slow", "macd_signal", "fixed_size"):
            value = params.get(key, getattr(cls.params, key))
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 1 or int(value) != value:
                raise ValueError(f"{key} 必须是正整数")
        if params.get("fast_period", 20) >= params.get("slow_period", 55):
            raise ValueError("快均线周期必须小于慢均线周期")
        if params.get("macd_fast", 12) >= params.get("macd_slow", 26):
            raise ValueError("MACD 快线周期必须小于慢线周期")
        for key in ("sl_mult", "be_r"):
            value = params.get(key, getattr(cls.params, key))
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{key} 必须是大于 0 的有限数字")
        reentries = params.get("max_reentries", getattr(cls.params, "max_reentries"))
        if isinstance(reentries, bool) or not isinstance(reentries, (int, float)) or not math.isfinite(reentries) or reentries < 0 or int(reentries) != reentries:
            raise ValueError("max_reentries 必须是非负整数")
        if params.get("size_mode", "fixed") != "fixed":
            raise ValueError("融合策略使用固定手数（建议偶数手以支持破 MA20 平半仓）")
        if cls.half_rule != "never" and params.get("fixed_size", cls.params.fixed_size) % 2:
            raise ValueError("减半策略的固定手数须为大于等于 2 的偶数")

    @classmethod
    def required_bars(cls, params):
        """计算策略所需的最小历史预热 K 线数量。"""
        return max(
            int(params.get("slow_period", 55)) + 4,
            int(params.get("macd_slow", 26)) + int(params.get("macd_signal", 9)) + 4,
            24,
        )

    def __init__(self):
        super().__init__()
        self.validate_params(dict(self.p._getkwargs()))
        self.ma_fast = bt.ind.SMA(period=int(self.p.fast_period))
        self.ma_slow = bt.ind.SMA(period=int(self.p.slow_period))
        self.crossover = bt.ind.CrossOver(self.ma_fast, self.ma_slow)
        self.macd = bt.ind.MACD(
            period_me1=int(self.p.macd_fast),
            period_me2=int(self.p.macd_slow),
            period_signal=int(self.p.macd_signal),
        )
        bar_rng = self.data.high - self.data.low
        self.avg20_rng = bt.ind.SMA(bar_rng, period=20)
        self.low3 = bt.ind.Lowest(self.data.low, period=3)
        self.high3 = bt.ind.Highest(self.data.high, period=3)
        self.high4 = bt.ind.Highest(self.data.high, period=4)
        self.low4 = bt.ind.Lowest(self.data.low, period=4)

        self.entry_order = None
        self.sl_order = None
        self.half_order = None

        self._blocked_through = -1
        self._last_cross_dir = 0
        self._reentry_cnt = 0
        self._cycle = 0
        self._stopped_cycle = None

        self._reset_pos_state()

    def _reset_pos_state(self):
        """清空当前持仓风控追踪状态。"""
        self._pos_dir = 0
        self._pos_entry = 0.0
        self._pos_stop = 0.0
        self._pos_risk = 0.0
        self._pos_cycle = None
        self._be_triggered = False
        self._be_time = None
        self._half_cut_done = False
        self._break20_count = 0

    def _cancel_protection(self):
        """撤销当前存活的止损保护单。"""
        if self.sl_order is not None and self.sl_order.alive():
            self.cancel(self.sl_order)
        self.sl_order = None

    def _submit_stop_order(self, size: int, price: float, reason: str):
        """按剩余持仓手数下达止损保护单。"""
        if size <= 0 or self._pos_dir == 0:
            return None
        close_fn = self.sell if self._pos_dir > 0 else self.buy
        return close_fn(
            size=size,
            price=price,
            exectype=bt.Order.Stop,
            rr_reason=reason,
            fusion_stop=True,
        )

    def cancel_fusion_signals(self):
        """Cancel exits still waiting after a protective stop closes the position."""
        for pending in (self.entry_order, self.half_order):
            if pending is not None and pending.alive():
                self.cancel(pending)

    def sync_fusion_exit(self, order):
        """Resize protection immediately after a market exit fills."""
        self._cancel_protection()
        remaining = abs(int(round(self.position.size)))
        if order.info.get("rr_reason") == "partial_ma20" and remaining:
            self._half_cut_done = True
            self.sl_order = self._submit_stop_order(remaining, self._pos_stop, "stop_loss")
            self.log(f"减半后为剩余 {remaining} 手重挂止损 {self._pos_stop:.2f}")
            return [self.sl_order]
        self._reset_pos_state()
        return []

    def evaluate_intrabar_protection(self, order):
        start = pd.Timestamp(self.data.datetime.datetime(0)).round('s')
        path = self.data.execution_quarters[start]
        outcome = quarter_protection(
            path, side=self._pos_dir, entry=self._pos_entry, risk=self._pos_risk,
            stop=self._pos_stop, be_r=float(self.p.be_r), be_time=self._be_time,
        )
        if self._be_time is None and outcome.be_time is not None:
            self._be_triggered = True
            self._be_time = outcome.be_time
            self._pos_stop = outcome.stop
            order.created.price = outcome.stop
            self.log(f"触及 +{self.p.be_r:g}R，移动止损至成本保本位 {outcome.stop:.2f}")
        return outcome

    def install_rr_protection(self, order):
        """在 SignalDelayBroker 撮合开仓/反手成交当根立即安装硬止损，防止无保护裸露。"""
        actual_pos = int(round(self.position.size))
        if actual_pos == 0:
            return []
        self._cancel_protection()
        side = 1 if actual_pos > 0 else -1
        entry_price = float(order.executed.price)
        meta = order.info.get("fusion_meta") or {}
        avg = max(float(meta.get("avg", 0.0)), 1e-4)
        low3 = float(meta.get("low3", entry_price - avg))
        high3 = float(meta.get("high3", entry_price + avg))
        sl_mult = float(self.p.sl_mult)

        if side == 1:
            stop = min(low3 - 0.25 * avg, entry_price - sl_mult * avg)
            if stop >= entry_price:
                stop = entry_price - sl_mult * avg
        else:
            stop = max(high3 + 0.25 * avg, entry_price + sl_mult * avg)
            if stop <= entry_price:
                stop = entry_price + sl_mult * avg

        self._pos_dir = side
        self._pos_entry = entry_price
        self._pos_stop = stop
        self._pos_risk = max(abs(entry_price - stop), 1e-6)
        self._pos_cycle = meta.get("cycle")
        self._be_triggered = False
        self._be_time = None
        self._half_cut_done = False
        self._break20_count = 0
        if meta.get("trigger") == "reentry_rej" and self._pos_cycle == self._cycle:
            self._reentry_cnt += 1

        self.sl_order = self._submit_stop_order(abs(actual_pos), stop, "stop_loss")
        self.log(
            f"融合建仓[{meta.get('trigger', 'cross')}]: 成交 {entry_price:.2f}, "
            f"1R={self._pos_risk:.2f}, 初始硬止损 {stop:.2f}, 手数 {abs(actual_pos)}"
        )
        return [self.sl_order] if self.sl_order is not None else []

    def _is_dead_water(self) -> bool:
        """判定是否处于均线彻底粘合且窄幅横盘的死水过滤区。"""
        if len(self.ma_fast) < 4:
            return False
        avg = float(self.avg20_rng[0])
        if not math.isfinite(avg) or avg <= 0:
            return True
        ma20 = float(self.ma_fast[0])
        ma55 = float(self.ma_slow[0])
        ma20_prev3 = float(self.ma_fast[-3])
        rng4 = float(self.high4[0]) - float(self.low4[0])
        return (
            abs(ma20 - ma55) <= 0.30 * avg
            and abs(ma20 - ma20_prev3) <= 0.45 * avg
            and rng4 <= 1.30 * avg
        )

    def _reentry_rejection_ok(self, side: int) -> bool:
        """校验止损后同向回踩 MA20/MA55 的拒绝形态与 MACD 动量配合。"""
        avg = float(self.avg20_rng[0])
        if not math.isfinite(avg) or avg <= 0:
            return False
        close = float(self.data.close[0])
        open_p = float(self.data.open[0])
        high = float(self.data.high[0])
        low = float(self.data.low[0])
        ma20 = float(self.ma_fast[0])
        ma55 = float(self.ma_slow[0])
        if side * (ma20 - ma55) <= 0 or abs(close - ma20) / avg > 2.3:
            return False

        candle_rng = max(0.001, high - low)
        lower_wick = min(open_p, close) - low
        upper_wick = high - max(open_p, close)
        if side == 1:
            rejected = (
                (low <= ma20 + 0.55 * avg and close > ma20)
                or (low <= ma55 + 0.55 * avg and close > ma55)
            ) and (close > open_p or lower_wick >= 0.4 * candle_rng)
        else:
            rejected = (
                (high >= ma20 - 0.55 * avg and close < ma20)
                or (high >= ma55 - 0.55 * avg and close < ma55)
            ) and (close < open_p or upper_wick >= 0.4 * candle_rng)

        dif = float(self.macd.macd[0])
        dea = float(self.macd.signal[0])
        hist = 2.0 * (dif - dea)
        return bool(rejected and (side * hist > 0 or side * dif > 0))

    def _can_cut_half(self, close_price: float) -> bool:
        """依据 4 套策略各自规则判定破 MA20 时是否允许止盈平半仓。"""
        if self.half_rule == "never":
            return False
        if self.half_rule == "always":
            return True
        if self.half_rule == "after_be":
            return self._be_triggered
        if self.half_rule == "in_profit":
            return self._pos_dir * (close_price - self._pos_entry) > 0
        return False

    def notify_order(self, order):
        super().notify_order(order)
        if self.entry_order is not None and order.ref == self.entry_order.ref and not order.alive():
            self.entry_order = None
        if self.half_order is not None and order.ref == self.half_order.ref and not order.alive():
            self.half_order = None

        if self.sl_order is not None and order.ref == self.sl_order.ref and not order.alive():
            was_completed = order.status == order.Completed
            self.sl_order = None
            if was_completed:
                self._blocked_through = len(self) + 1
                if self._pos_cycle == self._cycle and self._pos_dir == self._last_cross_dir:
                    self._stopped_cycle = self._cycle
                self._reset_pos_state()
                self.log(f"触发保护止损离场，成交 {order.executed.price:.2f}，冷却至下一根后")

    def _entry_meta(self, trigger: str) -> dict:
        return {
            "trigger": trigger,
            "cycle": self._cycle,
            "avg": float(self.avg20_rng[0]),
            "low3": float(self.low3[0]),
            "high3": float(self.high3[0]),
        }

    def _date_value(self, value):
        if isinstance(value, str):
            return datetime.date.fromisoformat(value[:10])
        return value.date() if isinstance(value, datetime.datetime) else value

    def next(self):
        # 在回测开始日期前不执行新信号，并同步交叉周期计数与预热状态
        cross_dir = 1 if self.crossover[0] > 0 else (-1 if self.crossover[0] < 0 else 0)
        if cross_dir != 0:
            self._cycle += 1
            self._last_cross_dir = cross_dir
            self._reentry_cnt = 0
            self._stopped_cycle = None

        if self.p.start_date and self.data.datetime.date(0) < self._date_value(self.p.start_date):
            return
        if self.at_backtest_end() and not self.p.disable_auto_close:
            for pending in (self.entry_order, self.half_order):
                if pending is not None and pending.alive():
                    pending.addinfo(end_of_backtest=True)
                    self.cancel(pending)
            if self.position and self.can_fill_forced_exit():
                self.entry_order = self.close(exectype=bt.Order.Market, force_execution=True,
                                              rr_reason="end_of_backtest", fusion_exit=True)
            return

        if (self.entry_order is not None and self.entry_order.alive()) or (
            self.half_order is not None and self.half_order.alive()
        ):
            return

        pos_size = int(round(self.position.size))
        if pos_size != 0:
            if self._pos_dir == 0:
                self._pos_dir = 1 if pos_size > 0 else -1
                self._pos_entry = float(self.position.price)

            d = self._pos_dir
            high = float(self.data.high[0])
            low = float(self.data.low[0])
            close = float(self.data.close[0])
            ma20 = float(self.ma_fast[0])

            # 1. +1.0R 推保本
            if not self.intrabar_breakeven and not self._be_triggered and self._pos_risk > 0:
                fav_r = ((high - self._pos_entry) if d == 1 else (self._pos_entry - low)) / self._pos_risk
                if fav_r >= float(self.p.be_r):
                    self._be_triggered = True
                    self._pos_stop = self._pos_entry
                    self._cancel_protection()
                    self.sl_order = self._submit_stop_order(abs(pos_size), self._pos_stop, "stop_loss")
                    self.log(f"触及 +{self.p.be_r:g}R，移动止损至成本保本位 {self._pos_stop:.2f}")

            # 2. 两段式止盈前半段：连续 2 根收盘破 MA20 平半仓（依策略分支控制前置门槛）
            count_break = (self.half_rule != "after_be" or self._be_triggered) and d * (close - ma20) < 0
            self._break20_count = self._break20_count + 1 if count_break else 0
            if (
                not self._half_cut_done
                and self._break20_count >= 2
                and self._can_cut_half(close)
                and cross_dir != -d
            ):
                cut_size = abs(pos_size) // 2
                if cut_size >= 1:
                    close_fn = self.sell if d > 0 else self.buy
                    self.half_order = close_fn(size=cut_size, rr_reason="partial_ma20", fusion_exit=True)
                    self.log(f"连续2根破MA20({ma20:.2f})，平半仓 {cut_size} 手锁盈")
                    return

            # 3. 均线反向交叉全清，非死水时直接反手
            if cross_dir == -d:
                if not self._is_dead_water():
                    target = cross_dir * int(self.p.fixed_size)
                    delta = target - pos_size
                    side_fn = self.buy if delta > 0 else self.sell
                    self.entry_order = side_fn(
                        size=abs(delta),
                        rr_entry=True,
                        rr_reason="opposite_cross",
                        fusion_exit=True,
                        fusion_meta=self._entry_meta("cross"),
                    )
                    self.log(f"均线反叉，直接反手至 {target} 手")
                else:
                    self.entry_order = self.close(rr_reason="opposite_cross", fusion_exit=True)
                    self.log("均线反叉但处于死水横盘，仅平仓观望")
            return

        # 空仓入场逻辑（受止损冷却与死水过滤保护）
        if len(self) <= self._blocked_through or self._is_dead_water():
            return

        fixed = int(self.p.fixed_size)
        if cross_dir != 0:
            side_fn = self.buy if cross_dir > 0 else self.sell
            self.entry_order = side_fn(
                size=fixed,
                rr_entry=True,
                fusion_meta=self._entry_meta("cross"),
            )
            self.log(f"均线{'金叉做多' if cross_dir > 0 else '死叉做空'}信号，拟开 {fixed} 手")
        elif (self._reentry_cnt < int(self.p.max_reentries) and self._last_cross_dir != 0
              and (not self.intrabar_breakeven or self._stopped_cycle == self._cycle)):
            side = self._last_cross_dir
            if self._reentry_rejection_ok(side):
                side_fn = self.buy if side > 0 else self.sell
                self.entry_order = side_fn(
                    size=fixed,
                    rr_entry=True,
                    fusion_meta=self._entry_meta("reentry_rej"),
                )
                self.log(f"止损后回踩拒绝补票({'做多' if side > 0 else '做空'})，拟开 {fixed} 手")


class FusionS1Strategy(_FusionBaseStrategy):
    """S1 原版：60m交叉+补票+1R保本+破2根MA20直接平半+剩仓拿反叉。"""

    half_rule = "always"


class FusionS1BEStrategy(_FusionBaseStrategy):
    """S1-BE（推荐）：必须先触发+1R保本后，破2根MA20才平半+剩仓拿反叉。"""

    half_rule = "after_be"
    intrabar_breakeven = True


class FusionS1WinStrategy(_FusionBaseStrategy):
    """S1-Win：处于浮盈状态时，破2根MA20才平半+剩仓拿反叉。"""

    half_rule = "in_profit"


class FusionS2Strategy(_FusionBaseStrategy):
    """S2 奔跑版：60m交叉+补票+1R保本+全仓拿到MA20/55反叉。"""

    half_rule = "never"
