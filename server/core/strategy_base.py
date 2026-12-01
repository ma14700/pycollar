import backtrader as bt
import datetime
from .constants import DEFAULT_FIXED_LOTS

class BaseStrategy(bt.Strategy):
    """
    包含通用的日志记录、订单管理和交易通知逻辑
    """
    params = (
        ('print_log', True),
        ('start_date', None),
        ('end_date', None), # 新增结束日期参数
        ('disable_auto_close', False), # 是否禁用自动平仓
        ('contract_multiplier', 1),
        ('atr_period', 14),
        ('atr_multiplier', 2.0),
        ('risk_per_trade', 0.02),
        ('equity_percent', 0.1),
        ('margin_rate', 0.1),
        ('commission_rate', 0.0001),
        ('commission_per_lot', 0.0),
        ('slippage_rate', 0.0),
        ('size_mode', 'fixed'),
        ('fixed_size', DEFAULT_FIXED_LOTS),
        ('use_trailing_stop', False),
    )

    def log(self, txt, dt=None):
        if self.params.print_log:
            dt = dt or self.datas[0].datetime.date(0)
            print(f'{dt.isoformat()}, {txt}')

    def __init__(self):
        self.order = None
        self.buyprice = None
        self.buycomm = None

    def notify_order(self, order):
        if order.status in [order.Submitted, order.Accepted]:
            return

        if order.status in [order.Completed]:
            if order.isbuy():
                self.log(f'买入成交, 价格: {order.executed.price:.2f}, 成本: {order.executed.value:.2f}, 手续费: {order.executed.comm:.2f}')
                self.buyprice = order.executed.price
                self.buycomm = order.executed.comm
            else:
                self.log(f'卖出成交, 价格: {order.executed.price:.2f}, 成本: {order.executed.value:.2f}, 手续费: {order.executed.comm:.2f}')

            self.bar_executed = len(self)

        elif order.status in [order.Canceled, order.Margin, order.Rejected]:
            self.log('回测结束：待执行信号未成交' if order.info.get('end_of_backtest') else '订单已取消/保证金不足/被拒绝')

        self.order = None

    def notify_trade(self, trade):
        if not trade.isclosed:
            return
        self.log(f'交易利润, 毛利 {trade.pnl:.2f}, 净利 {trade.pnlcomm:.2f}')

    def pre_next(self):
        """
        预处理检查：
        1. 检查是否到达策略启动日期
        2. 检查是否是最后一根K线（如果是则强制平仓）
        """
        # 1. 检查启动日期
        if self.params.start_date:
            current_date = self.datas[0].datetime.date(0)
            start_date = self.params.start_date
            # 如果是字符串，尝试解析
            if isinstance(start_date, str):
                start_date = datetime.datetime.strptime(start_date, '%Y-%m-%d').date()
            if isinstance(start_date, datetime.datetime):
                start_date = start_date.date()

            if current_date < start_date:
                return False

        # The feed is sliced to the requested dates before Cerebro runs.
        # On intraday data the first bar of the end date is not the last bar.
        if not self.params.disable_auto_close and self.at_backtest_end():
            if self.can_fill_forced_exit():
                for pending in list(self.broker.get_orders_open()):
                    if pending.owner is self and pending.alive():
                        pending.addinfo(end_of_backtest=True)
                        self.cancel(pending)
                        if self.order is not None and self.order.ref == pending.ref:
                            self.order = None
                if self.position:
                    self.log('数据结束检查: 平掉所有持仓 (市价单)')
                    self.close(exectype=bt.Order.Market, force_execution=True)
            return False
        return True

    def at_backtest_end(self):
        return self.data.buflen() > 0 and len(self.data) >= self.data.buflen() - 1

    def can_fill_forced_exit(self):
        return self.data.buflen() > 0 and len(self.data) == self.data.buflen() - 1
