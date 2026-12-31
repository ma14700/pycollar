import unittest
from unittest.mock import patch

import pandas as pd

from server.core import engine
from server.core.contract_backtest import contract_scope
from server.core.strategy_stage_guard import guard_update


NAME = 'MA20MA55StageGuardStrategy'


class StageGuardTest(unittest.TestCase):
    def test_virtual_guard_uses_confirmation_close_and_fills_next_bar_without_adding(self):
        for short in (False, True):
            closes = [110]*135 + list(range(109,94,-1)) + list(range(96,122))
            rows = [(c,c+.5,c-.5,c) for c in closes]
            rows[171] = (117,117,114,115)
            if short:
                rows = [(200-o,200-l,200-h,200-c) for o,h,l,c in rows]
            frame = pd.DataFrame(rows, columns=['Open','High','Low','Close'],
                                 index=pd.date_range('2025-01-01', periods=len(rows), freq='h'))
            frame['Volume'] = 1000
            with patch.object(engine, 'fetch_data', return_value=frame):
                def run(version, **params):
                    return engine.BacktestEngine().run(
                        'JM0','60',dict(print_log=False, **params),
                        strategy_name='MA20MA55StageGuard'+version+'Strategy',data_provider='tqsdk')['trades']
                self.assertEqual(run('C1'), run('C1Plus'))
                trades = run('C1Plus',early_macd=True)
            self.assertEqual(len(trades), 2)
            self.assertEqual(trades[0]['price'], 99 if short else 101)
            self.assertEqual(trades[1]['date'], str(frame.index[171]))
            self.assertEqual(trades[1]['price'], 85.5 if short else 114.5)

    def test_gap_reference_changes_only_structural_trigger(self):
        for side, entry, prior, candle, stop in (
            (1, 1344, 1395, (1406.5, 1428, 1405, 1424), 1405),
            (-1, 1456, 1405, (1393.5, 1395, 1372, 1376), 1395),
        ):
            args = (side, entry, side*entry, 90, float('-inf'), candle, 0, 0, [])
            self.assertEqual(guard_update(*args)[2], side*entry)
            self.assertEqual(guard_update(*args, previous_close=prior)[2], side*stop)

    def test_ma144_retry_cross_and_new_stop(self):
        for short in (False, True):
            for enabled, breakeven in ((True, False), (False, False), (True, True), (False, True)):
                rows = [(c,c+.5,c-.5,c) for c in [110]*90+[100]*55+[101]]
                rows += [(101,102,97,101), (101,109,101,108)]
                if breakeven:
                    rows[-2:] = [(101,104,100.5,103), (103,109,100,108)]
                rows += [(108,109,107,108)] * 22
                close = pd.Series([r[3] for r in rows])
                gap = close.rolling(20).mean() - close.rolling(144).mean()
                expected = int(gap[gap > 0].index[0]) + 1
                rows[expected] = (109,110,99,108)
                if short:
                    rows = [(200-o,200-l,200-h,200-c) for o,h,l,c in rows]
                frame = pd.DataFrame(rows, columns=['Open','High','Low','Close'],
                                     index=pd.date_range('2024-01-01', periods=len(rows), freq='h'))
                frame['Volume'] = 1000
                with patch.object(engine, 'fetch_data', return_value=frame):
                    result = engine.BacktestEngine().run('JM0','60',dict(reenter_after_stop=enabled,print_log=False),
                                                         strategy_name=NAME,data_provider='tqsdk')
                    if enabled:
                        limited = engine.BacktestEngine().run(
                            'JM0', '60', dict(print_log=False),
                            strategy_name='MA20MA55StageGuardCStrategy', data_provider='tqsdk')
                        self.assertEqual(limited['trades'], result['trades'] if breakeven else result['trades'][:2])
                trades = result['trades']
                if breakeven:
                    self.assertEqual(trades[1]['price'], trades[0]['price'])
                self.assertEqual(len(trades), 4 if enabled else 2, (short, enabled, trades))
                if not enabled:
                    continue
                self.assertEqual(trades[2]['date'], str(frame.index[expected]))
                self.assertEqual(trades[2]['price'], 91 if short else 109)
                self.assertEqual(trades[2]['date'], trades[3]['date'])

    def replay(self, bars, short=False):
        # Flat warmup, then a decline and a single MA3/6 bullish crossover.
        rows = [(c, c + .5, c - .5, c) for c in [102]*40 + [101, 100, 99, 99, 99, 104]]
        rows += bars + [(112, 113, 111, 112)] * 3
        if short:
            rows = [(200-o, 200-l, 200-h, 200-c) for o,h,l,c in rows]
        frame = pd.DataFrame(rows, columns=['Open','High','Low','Close'],
                             index=pd.date_range('2025-01-01', periods=len(rows), freq='h'))
        frame['Volume'] = 1000
        with patch.object(engine, 'fetch_data', return_value=frame):
            r = engine.BacktestEngine().run('JM0','60',dict(fast_period=3,slow_period=6,print_log=False),
                                            strategy_name=NAME, data_provider='tqsdk')
        return r['trades']

    def test_entry_bar_stop_and_no_reentry(self):
        trades = self.replay([(104, 106, 98, 105)])
        self.assertEqual(len(trades), 2)
        self.assertEqual(trades[0]['date'], trades[1]['date'])
        self.assertLess(trades[1]['price'], 104)

    def test_breakeven_and_gap(self):
        for opening in (106, 101):
            trades = self.replay([(104,107,103.5,106), (opening,108,100,107)])
            self.assertEqual([t['price'] for t in trades], [104, min(opening,104)])

    def test_structure_uses_pre_activation_body_both_directions(self):
        bars = [(104,105,103.5,105),(105,108,104.5,108),(108,110,107,109),(109,110,104,109)]
        for short in (False, True):
            trades = self.replay(bars, short)
            self.assertEqual(trades[1]['price'], 95.5 if short else 104.5)

    def test_only_staged_jm_rolls_from_24th(self):
        self.assertEqual(contract_scope('JM0','2505',strategy_name=NAME)['start_date'], '2024-12-24')
        self.assertEqual(contract_scope('JM0','2505')['start_date'], '2024-12-01')

    def test_catr_presets_defaults_validation_and_scope(self):
        from server.core import strategy
        for name, expected_sl, guard, big in (
            ('MA20MA55StageGuardCATR1Strategy', 1.0, 3.0, 2.0),
            ('MA20MA55StageGuardCATR2Strategy', 1.25, 3.0, 2.0),
            ('MA20MA55StageGuardCATRBalancedStrategy', 1.0, 2.0, 1.5),
        ):
            cls = getattr(strategy, name)
            self.assertEqual(cls.params.sl_atr, expected_sl)
            self.assertEqual(cls.params.guard_atr, guard)
            self.assertEqual(cls.params.trail_atr, 5.0)
            self.assertEqual(cls.params.big_atr, big)
            self.assertTrue(cls.params.include_gap)
            self.assertTrue(cls.params.reenter_after_stop)
            self.assertEqual(contract_scope('JM0', '2505', strategy_name=name)['start_date'], '2024-12-24')
            self.assertEqual(contract_scope('AG0', '2504', strategy_name=name)['start_date'], '2025-01-24')
            with self.assertRaises(ValueError):
                cls.validate_params(dict(guard_atr=5.0, trail_atr=5.0))
            with self.assertRaises(ValueError):
                cls.validate_params(dict(big_atr=0))
            with self.assertRaises(ValueError):
                cls.validate_params(dict(guard_atr=float('nan')))

    def test_catr_engine_guards_and_dynamic_big_candle_atr(self):
        rows = [(c, c + .5, c - .5, c) for c in [102] * 145 + [101, 100, 99, 99, 99, 104]]
        # Entry bar opens 104 with low ATR (~1.0); bar+1 pushes best past 5*entry_atr (~5+ pts)
        # Bar+2 jumps +2.5 pts (> 2*entry_atr) but inside a high-volatility bar where cur_atr widens.
        rows += [
            (104, 105, 103.5, 104.5),
            (104.5, 111.5, 104.5, 110.5),
            (110.5, 114, 110, 113.0),
            (113.0, 113.5, 108.0, 112.0),
            (112.0, 113.0, 111.0, 112.0),
        ]
        frame = pd.DataFrame(rows, columns=['Open', 'High', 'Low', 'Close'],
                             index=pd.date_range('2025-01-01', periods=len(rows), freq='h'))
        frame['Volume'] = 1000
        with patch.object(engine, 'fetch_data', return_value=frame):
            bad_tf = engine.BacktestEngine().run('AG0', '15', dict(print_log=False),
                                                 strategy_name='MA20MA55StageGuardCATR1Strategy', data_provider='tqsdk')
            self.assertIn('60分钟', bad_tf['error'])
            bad_delay = engine.BacktestEngine().run('AG0', '60', dict(print_log=False, entry_delay_bars=2),
                                                    strategy_name='MA20MA55StageGuardCATR1Strategy', data_provider='tqsdk')
            self.assertIn('延迟', bad_delay['error'])
            ok = engine.BacktestEngine().run(
                'AG0', '60', dict(fast_period=3, slow_period=6, print_log=False),
                strategy_name='MA20MA55StageGuardCATR1Strategy', data_provider='tqsdk')
            self.assertNotIn('error', ok)
            self.assertGreaterEqual(len(ok['trades']), 2)
            # Entry must match open after cross bar, and C-ATR must use AG price_tick=1.0
            self.assertEqual(ok['trades'][0]['price'], 104)
            self.assertTrue(any('成本保护' in line or '结构止盈' in line for line in ok['logs']))
