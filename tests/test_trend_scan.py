import unittest
from unittest.mock import patch

import pandas as pd

from server.core.trend_scan import crossover, daily_state, hour_state, scan_index


def candles(values):
    frame = pd.DataFrame({'Close': values}, index=pd.date_range('2025-01-01', periods=len(values)))
    frame['Open'] = frame.Close
    frame['High'] = frame.Close + .1
    frame['Low'] = frame.Close - .1
    frame['bar_end'] = frame.index
    return frame


class TrendScanTests(unittest.TestCase):
    def test_touch_and_reversal(self):
        values = pd.Series([0, -1, 0, -1, 0, 1, 0])
        self.assertEqual(crossover(values, list(range(7))), dict(side=1, age=1, time=5))
        self.assertIsNone(crossover(values[:5], list(range(5)))['age'])

    def test_daily_reversal(self):
        for side in (1, -1):
            frame = candles([200 + side * abs(i-90) for i in range(120)])
            state = daily_state(frame)
            for key in ('ma', 'macd', 'channel'):
                self.assertEqual(state[key]['side'], side)
                self.assertIsNotNone(state[key]['time'])
            self.assertEqual(state['channel']['age'], 0)
            self.assertEqual(len(state['chart']), 90)
            self.assertGreater(state['macd']['age'], state['ma']['age'])

    def test_hour_touch(self):
        for side in (1, -1):
            frame = candles([100 + side*i for i in range(60)])
            self.assertFalse(hour_state(frame)['touches'])
            frame.loc[frame.index[-1], 'Low' if side == 1 else 'High'] = 100
            self.assertEqual(hour_state(frame)['touches'], ['MA20', 'MA55'])

    @patch('server.core.trend_scan.fetch_data')
    def test_missing_hour(self, fetch):
        fetch.side_effect = [candles(range(100)), ConnectionError('unavailable')]
        result = scan_index('JM0', 'tdx')
        self.assertEqual(result['hourError'], 'unavailable')
        self.assertEqual(result['close'], 99)
        self.assertEqual(fetch.call_args.kwargs['data_source'], 'weighted')
