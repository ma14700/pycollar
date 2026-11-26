import unittest
from unittest.mock import patch

import pandas as pd

from server.core.a_grade_backtest import _position_fill, _settle_trade, run_a_grade_backtest


class AGradeBacktestChartTests(unittest.TestCase):
    def test_daily_chart_has_real_candles_and_prior_session_indicators(self):
        dates = pd.bdate_range('2025-12-01', '2026-09-03')
        closes = pd.Series(range(1400, 1400 + len(dates)), index=dates)
        daily = pd.DataFrame({
            'Open': closes - 1, 'Close': closes, 'Low': closes - 3, 'High': closes + 1,
            'Volume': 100, 'OpenInterest': 100,
        })
        hourly = daily.iloc[:3].set_axis(pd.to_datetime([
            '2026-08-28 21:00', '2026-08-29 00:00', '2026-08-31 09:00',
        ]))
        with patch('server.core.a_grade_backtest.fetch_data', side_effect=[daily, daily, hourly, hourly]):
            result = run_a_grade_backtest('JM2701', start_date='2026-08-28', end_date='2026-08-31')

        chart = result['daily_kline']
        self.assertEqual(len(chart['dates']), 32)  # 30 prior sessions plus Friday and Monday.
        self.assertEqual(chart['dates'][-2:], ['2026-08-28', '2026-08-31'])
        self.assertEqual(chart['values'][-1], daily.loc['2026-08-31', ['Open', 'Close', 'Low', 'High']].tolist())
        for period in (20, 55, 144):
            self.assertEqual(len(chart[f'ma{period}']), len(chart['dates']))
            self.assertEqual(chart[f'ma{period}'][-1], round(closes.loc[:'2026-08-31'].tail(period).mean(), 2))
        self.assertEqual(len(chart['dkx']), len(chart['dates']))
        self.assertEqual(len(chart['madkx']), len(chart['dates']))

        intraday = result['kline']
        self.assertEqual(intraday['trading_dates'], ['2026-08-31'] * 3)
        self.assertEqual(intraday['daily_ma144'], [chart['ma144'][-2]] * 3)
        self.assertEqual(intraday['daily_dkx'], [chart['dkx'][-2]] * 3)


class AGradeBacktestRiskTests(unittest.TestCase):
    def test_strict_mode_rejects_signals_missing_risk_or_volatility_check(self):
        dates = pd.bdate_range('2025-12-01', '2026-08-28')
        closes = pd.Series(range(700, 700 + len(dates)), index=dates)
        daily = pd.DataFrame({
            'Open': closes - 1, 'Close': closes, 'Low': closes - 3, 'High': closes + 1,
            'Volume': 100, 'OpenInterest': closes,
        })
        dates = pd.date_range(end='2026-08-28 13:00', periods=61, freq='h')
        for failed_check, previous_close, average_range in [('c5', 1000, 28), ('c6', 960, 12)]:
            with self.subTest(failed_check=failed_check):
                hourly = pd.DataFrame({
                    'Open': 1000, 'Close': 1010, 'Low': 998, 'High': 1014, 'Volume': 100,
                    'ma20': 999, 'ma55': 995, 'dif': 1, 'dea': 0.5, 'hist': 1, 'avg_rng_20': average_range,
                }, index=dates)
                hourly.loc[dates[-2], 'Close'] = previous_close
                for strict in (False, True):
                    with (
                        patch('server.core.a_grade_backtest.fetch_data', side_effect=[daily, daily, hourly, hourly]),
                        patch('server.core.a_grade_backtest._add_60m_indicators', side_effect=lambda frame: frame),
                    ):
                        result = run_a_grade_backtest('JM2701', '2026-08-28', '2026-08-28', require_risk_checks=strict)
                    if strict:
                        self.assertEqual(result['trades'], [])
                    else:
                        self.assertEqual(result['trades'][0]['score'], 5)
                        self.assertFalse(result['trades'][0]['checks'][failed_check])

    def test_stop_fills_at_worse_open_for_gaps_in_both_directions(self):
        for direction, bar, price in [
            ('LONG', {'Open': 85, 'Low': 80, 'High': 135}, 85),
            ('SHORT', {'Open': 115, 'Low': 65, 'High': 120}, 115),
        ]:
            with self.subTest(direction=direction):
                self.assertEqual(_position_fill(self.position(direction), bar, 3), (price, 'STOP'))

    def test_open_has_priority_and_intrabar_stop_still_precedes_target(self):
        self.assertEqual(_position_fill(self.position(), {'Open': 131, 'Low': 89, 'High': 135}, 3), (130, 'TP_3R'))
        self.assertEqual(_position_fill(self.position(), {'Open': 100, 'Low': 89, 'High': 135}, 3), (90, 'STOP'))

    def test_partial_exit_at_open_then_protected_exit_deducts_cost_once(self):
        position = self.position(partial_price=120)
        price, reason = _position_fill(position, {'Open': 122, 'Low': 98, 'High': 125}, 3)
        self.assertEqual((price, reason), (101, 'PARTIAL+BE'))
        _settle_trade(position, price, reason, pd.Timestamp('2026-08-28 13:00'), 5, 20, 40)
        self.assertEqual(position['pnl_pts'], 8.5)
        self.assertEqual(position['r_mult'], 0.85)
        self.assertEqual(position['pnl_per_lot'], 170)

    def test_final_target_must_exceed_partial_target(self):
        with self.assertRaisesRegex(ValueError, '最终目标必须高于减仓目标'):
            run_a_grade_backtest('JM2701', tp_r=2, partial_tp_r=2)

    @staticmethod
    def position(direction='LONG', partial_price=None):
        side = 1 if direction == 'LONG' else -1
        return {
            'direction': direction, 'entry_price': 100, 'risk_pts': 10, 'cur_stop': 100 - 10 * side,
            'target_price': 100 + 30 * side, 'max_r': 0, 'be_moved': False, 'partial_taken': False,
            'be_price': 100 + 10 * side, 'partial_price': partial_price,
            'locked_pts': 0, 'rem_weight': 1,
        }
