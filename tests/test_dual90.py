import unittest

import pandas as pd

from server.core.backtest_market import align_dual90
from server.core.contract_backtest import contract_scope
from server.core.strategy_stage_guard import MA20MA55Dual90Strategy as Dual


class Dual90Test(unittest.TestCase):
    def test_completed_day_only(self):
        days = pd.date_range('2025-01-01', periods=57)
        daily = pd.DataFrame(dict(Close=[100]*55+[90, 110], Low=80, High=120), index=days)
        bars = pd.DataFrame(index=days[-1]+pd.to_timedelta(['11:15:00', '14:15:00', '21:00:00']))
        bars['bar_end'] = days[-1]+pd.to_timedelta(['14:15:00', '15:00:00', '22:00:00'])
        self.assertEqual(align_dual90(bars, daily, 'tqsdk').DaySlope.tolist(), [-10, 10, 10])

    def test_strong_and_window(self):
        for side in (1, -1):
            self.assertTrue(Dual.strong(side, 50+40*side, 0, 100))
            self.assertFalse(Dual.strong(side, 50+39*side, 0, 100))
            self.assertFalse(Dual.strong(side, 50, 50, 50))
        for symbol, month, expected in [('AG0', '2602', '2025-11-24'), ('A0', '2605', '2025-12-24')]:
            self.assertEqual(contract_scope(symbol, month, strategy_name=Dual.__name__)['start_date'], expected)
