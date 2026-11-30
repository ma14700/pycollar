import contextlib
from concurrent.futures import ThreadPoolExecutor
import io
from threading import Event
import unittest
from unittest.mock import patch
from uuid import uuid4

import pandas as pd

from server import main
from core.batch_market import BatchMarket


class BatchMarketTests(unittest.TestCase):
    def test_slow_key_does_not_block_other_keys_and_duplicate_requests_share_snapshot(self):
        market = BatchMarket({})
        started, release = Event(), Event()
        calls = []

        def load(symbol):
            calls.append(symbol)
            if symbol == 'JM0':
                started.set()
                self.assertTrue(release.wait(5))
            return pd.DataFrame({'Close': [100.]}, index=pd.DatetimeIndex(['2025-01-01']))

        with ThreadPoolExecutor(max_workers=3) as pool:
            slow = pool.submit(market.fetch, load, symbol='JM0')
            try:
                self.assertTrue(started.wait(3))
                duplicate = pool.submit(market.fetch, load, symbol='JM0')
                fast = pool.submit(market.fetch, load, symbol='RB0')
                self.assertEqual(fast.result(timeout=3).Close.iloc[0], 100.)
            finally:
                release.set()
            first, second = slow.result(timeout=3), duplicate.result(timeout=3)
        self.assertEqual(calls, ['JM0', 'RB0'])
        self.assertEqual(first.attrs['data_info'], second.attrs['data_info'])

    def test_two_warmups_share_one_provider_snapshot_but_keep_separate_cutoffs(self):
        source = pd.DataFrame(dict(Open=100., High=102., Low=98., Close=101., Volume=100),
                              index=pd.date_range('2024-01-01', '2025-12-31', freq='8h'))
        def load(**request):
            return source.loc[source.index >= pd.Timestamp(request['start_date'])].copy()

        requests = [main.BacktestRequest(symbol='JM0', period='60', data_provider='gm', start_date='2025-09-01',
                       end_date='2025-12-01', strategy_name='MA20MA55CrossoverStrategy',
                       strategy_params={'slow_period':period, 'print_log':False}) for period in (55, 144)]
        batch_id = uuid4()
        main.prepare_batch_market(main.BatchMarketRequest(batch_id=batch_id,tasks=requests))
        with patch.object(__import__('core.engine',fromlist=['fetch_data']), 'fetch_data', side_effect=load) as fetch, \
                contextlib.redirect_stdout(io.StringIO()):
            shared = [main.run_backtest(request,batch_id=batch_id) for request in requests]
            self.assertEqual(fetch.call_count,1)
            self.assertEqual(fetch.call_args.kwargs['start_date'],'2024-06-26')
            separate = [main.run_backtest(request) for request in requests]
        for combined, single in zip(shared,separate):
            self.assertEqual(combined['execution_info'],single['execution_info'])
            self.assertEqual(combined['equity_curve'],single['equity_curve'])
        self.assertNotEqual(shared[0]['execution_info']['history_start'],shared[1]['execution_info']['history_start'])
