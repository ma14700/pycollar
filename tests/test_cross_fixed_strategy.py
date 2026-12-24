import unittest

import backtrader as bt
import pandas as pd

from server.core.execution_delay import SignalDelayBroker
from server.core.strategy import MA20MA55FixedRiskStrategy


def replay(direction, changes, *, reenter_after_stop=False, exit_delay_bars=0):
    closes = [104, 103, 102, 101, 100, 100, 110, 120, 132, 135, 140, 144]
    index = pd.date_range('2026-01-05 09:00', periods=len(closes), freq='h')
    data, quarters = [], {}
    for i, (stamp, close) in enumerate(zip(index, closes)):
        tape = changes.get(i, [(close, close + 1, close - 1, close)] * 4)
        if direction == -1:
            tape = [(250 - o, 250 - low, 250 - high, 250 - c) for o, high, low, c in tape]
        quarters[stamp] = [(stamp + pd.Timedelta(minutes=15 * j), *row) for j, row in enumerate(tape)]
        data.append(dict(Open=tape[0][0], High=max(row[1] for row in tape),
                         Low=min(row[2] for row in tape), Close=tape[-1][3], Volume=1))

    broker = SignalDelayBroker(exit_delay_bars=exit_delay_bars)
    broker.setcash(100_000)
    engine = bt.Cerebro(stdstats=False)
    engine.setbroker(broker)
    feed = bt.feeds.PandasData(dataname=pd.DataFrame(data, index=index))
    feed.execution_quarters = quarters
    engine.adddata(feed)
    engine.addstrategy(MA20MA55FixedRiskStrategy, fast_period=2, slow_period=3,
                       fixed_size=1, print_log=False, disable_auto_close=True, reenter_after_stop=reenter_after_stop)
    result = engine.run()[0]
    return result, index


class FixedCrossStrategyTests(unittest.TestCase):
    def test_opposite_cross_closes_first_then_enters_on_same_open(self):
        changes = {
            7: [(110, 120, 104, 120)] * 4,
            8: [(118, 122, 102, 111)] * 4,
            9: [(111, 113, 103, 110)] * 4,
            10: [(89, 99, 28, 90)] * 4,
            11: [(91, 93, 86, 88)] * 4,
        }
        for direction in (1, -1):
            with self.subTest(direction=direction):
                result, index = replay(direction, changes, reenter_after_stop=True)
                old, new = result.risk_reward_trades
                self.assertEqual(old['exit_reason'], 'opposite_cross')
                self.assertEqual(old['exit_date'], index[10].isoformat(sep=' '))
                self.assertEqual(old['exit_date'], new['entry_date'])
                self.assertEqual(old['exit_price'], new['entry_price'])
                self.assertEqual((old['direction'], new['direction']), (direction, -direction))
                self.assertEqual(new['exit_reason'], 'take_profit')
                self.assertEqual(new['entry_trigger'], 'cross')
                self.assertFalse(result.position)

    def test_opposite_cross_closes_even_if_new_open_is_outside_entry_range(self):
        result, index = replay(1, {
            7: [(110, 120, 104, 120)] * 4,
            8: [(118, 122, 102, 111)] * 4,
            9: [(111, 113, 103, 110)] * 4,
            10: [(115, 116, 104, 108)] * 4,
            11: [(107, 112, 45, 85)] * 4,
        }, exit_delay_bars=3)
        old, new = result.risk_reward_trades
        self.assertEqual(old['exit_reason'], 'opposite_cross')
        self.assertEqual(old['exit_date'], index[10].isoformat(sep=' '))
        self.assertEqual(old['exit_price'], 115)
        self.assertEqual(new['entry_date'], index[11].isoformat(sep=' '))
        self.assertEqual(new['exit_reason'], 'take_profit')

    def test_hard_stop_unlocks_one_touch_of_each_line_for_both_directions(self):
        changes = {
            7: [(110, 125, 89, 120)] * 4,
            8: [(130, 145, 115, 132)] * 4,
            9: [(134, 142, 113, 135)] * 4,
            10: [(135, 143, 128, 140)] * 4,
            11: [(144, 205, 143, 144)] * 4,
        }
        for direction in (1, -1):
            with self.subTest(direction=direction):
                result, index = replay(direction, changes, reenter_after_stop=True)
                trades = result.risk_reward_trades
                self.assertEqual([t['entry_trigger'] for t in trades], ['cross', 'fast_touch', 'slow_touch'])
                self.assertEqual([t['exit_reason'] for t in trades], ['stop_loss', 'stop_loss', 'take_profit'])
                self.assertEqual([t['entry_date'] for t in trades], [index[i].isoformat(sep=' ') for i in (7, 9, 11)])
                self.assertEqual([t['risk_points'] for t in trades], [20, 10, 10])
                self.assertEqual(trades[-1]['net_r'], 3)
                original, _ = replay(direction, changes)
                self.assertEqual(len(original.risk_reward_trades), 1)

    def test_breakeven_does_not_unlock_reentries(self):
        result, _ = replay(1, {
            7: [(110, 131, 105, 120), (120, 121, 109, 120),
                (120, 121, 119, 120), (120, 121, 119, 120)],
            8: [(130, 145, 115, 132)] * 4,
        }, reenter_after_stop=True)
        trade, = result.risk_reward_trades
        self.assertEqual(trade['exit_reason'], 'breakeven')
        self.assertFalse(result.position)

    def test_open_outside_range_cancels_order_and_waits_then_breakeven(self):
        for direction in (1, -1):
            with self.subTest(direction=direction):
                result, index = replay(direction, {
                    7: [(105, 120, 104, 120)] * 4,
                    8: [(126, 146, 120, 132), (132, 135, 123, 132),
                        (132, 147, 125, 140), (140, 142, 125, 132)],
                })
                trade, = result.risk_reward_trades
                entry = 126 if direction == 1 else 124
                self.assertEqual(trade['entry_date'], index[8].isoformat(sep=' '))
                self.assertEqual(trade['entry_price'], entry)
                self.assertEqual(trade['exit_price'], entry)
                self.assertEqual(trade['breakeven_date'], (index[8] + pd.Timedelta(minutes=45)).isoformat(sep=' '))
                self.assertEqual(trade['exit_reason'], 'breakeven')
                self.assertFalse(result.broker.get_orders_open())

    def test_exact_one_r_leaves_initial_stop_and_ambiguous_range_is_stop_first(self):
        for high in (130, 170):
            with self.subTest(high=high):
                result, _ = replay(1, {
                    7: [(110, high, 105 if high == 130 else 89, 120), (120, 125, 89, 120),
                        (120, 121, 119, 120), (120, 121, 119, 120)],
                })
                trade, = result.risk_reward_trades
                self.assertIsNone(trade['breakeven_date'])
                self.assertEqual(trade['exit_price'], 90)
                self.assertEqual(trade['exit_reason'], 'stop_loss')
