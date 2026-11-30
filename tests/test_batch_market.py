import contextlib
from concurrent.futures import ThreadPoolExecutor
import io
import json
from threading import Event
import unittest
from unittest.mock import patch
from uuid import uuid4

import numpy as np
import pandas as pd

from server import main
from routers import backtest
from core.batch_market import BatchMarket
from core import market_worker


class BacktestBatchStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_streams_items_in_order_and_reuses_a_single_worker(self):
        expected_batch = uuid4()
        tasks = [{'symbol': symbol, 'period': 'daily', 'strategy_params': {}} for symbol in ('JM0', 'bad', 'RB0')]
        tasks[1].pop('period')
        response = backtest.run_backtest_batch(backtest.BacktestBatchRequest(batch_id=expected_batch, tasks=tasks))
        delivered = []

        async def send(message):
            if message.get('body'):
                delivered.append(json.loads(message['body']))

        def run(task, *, batch_id):
            self.assertEqual(batch_id, expected_batch)
            self.assertEqual(len(delivered), 0 if task.symbol == 'JM0' else 2)
            market_worker.request_scoped_worker('gm', ['fixture'], {'symbol': task.symbol}, timeout=1)
            return {'data_info': {'symbol': task.symbol}}

        with patch.object(backtest, 'run_backtest', side_effect=run), patch.object(market_worker, '_Worker') as worker:
            worker.return_value.calls = 0
            worker.return_value.request.return_value = {'result': {}}
            await response.stream_response(send)
            worker.assert_called_once()
            worker.return_value.close.assert_called_once()
        self.assertEqual([(row['index'], row['success']) for row in delivered], [(0, True), (1, False), (2, True)])
        self.assertEqual(delivered[1]['detail'][0]['loc'], ['period'])

    async def test_disconnect_closes_worker_before_running_remaining_items(self):
        task = {'symbol': 'JM0', 'period': 'daily', 'strategy_params': {}}
        response = backtest.run_backtest_batch(backtest.BacktestBatchRequest(tasks=[task, task]))

        async def send(message):
            if message.get('body'):
                raise OSError('client disconnected')

        def run(_task, **_):
            market_worker.request_scoped_worker('gm', ['fixture'], {}, timeout=1)
            return {}

        with patch.object(backtest, 'run_backtest', side_effect=run) as execute, patch.object(market_worker, '_Worker') as worker:
            worker.return_value.request.return_value = {'result': {}}
            with self.assertRaises(OSError):
                await response.stream_response(send)
            worker.return_value.close.assert_called_once()
            execute.assert_called_once()


class BatchMarketTests(unittest.TestCase):
    def test_snapshot_shares_readonly_candles_and_isolates_edits(self):
        source = pd.DataFrame({'Close': [100., 101.]}, index=pd.date_range('2025-01-01', periods=2))
        source.attrs['data_info'] = {'nested': {'label': 'original'}}
        market = BatchMarket({})
        first = market.fetch(lambda **_: source, symbol='JM0')
        second = market.fetch(lambda **_: self.fail('Unexpected reload'), symbol='JM0')
        self.assertTrue(np.shares_memory(first.Close.to_numpy(), second.Close.to_numpy()))
        self.assertFalse(first.Close.to_numpy().flags.writeable)
        first.loc[first.index[0], 'Close'] = 10.
        first.attrs['data_info']['nested']['label'] = 'edited'
        source.loc[source.index[1], 'Close'] = 11.
        self.assertEqual(second.Close.tolist(), [100., 101.])
        self.assertEqual(second.attrs['data_info']['nested']['label'], 'original')

    def test_batch_prepares_the_requested_cutoff_for_each_contract(self):
        batch = backtest.BatchMarketRequest(batch_id=uuid4(), tasks=[
            backtest.BacktestRequest(symbol='JM0', period='daily', data_provider='gm', contract_month=month,
                                 contract_end_date=end, strategy_params={})
            for month, end in [('2605', '2026-03-20'), ('2701', '2026-10-15')]
        ])
        backtest.prepare_batch_market(batch)
        scope = backtest.batch_markets.get(batch.batch_id)
        windows = sorted((dict(key)['symbol'], dict(key)['required_start_date'], dict(key)['end_date']) for key in scope.warmups)
        self.assertEqual(windows, [('JM2605', '2025-12-01', '2026-03-20'), ('JM2701', '2026-08-01', '2026-10-15')])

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

        requests = [backtest.BacktestRequest(symbol='JM0', period='60', data_provider='gm', start_date='2025-09-01',
                       end_date='2025-12-01', strategy_name='MA20MA55CrossoverStrategy',
                       strategy_params={'slow_period':period, 'print_log':False}) for period in (55, 144)]
        batch_id = uuid4()
        backtest.prepare_batch_market(backtest.BatchMarketRequest(batch_id=batch_id,tasks=requests))
        with patch.object(__import__('core.engine',fromlist=['fetch_data']), 'fetch_data', side_effect=load) as fetch, \
                contextlib.redirect_stdout(io.StringIO()):
            shared = [backtest.run_backtest(request,batch_id=batch_id) for request in requests]
            self.assertEqual(fetch.call_count,1)
            self.assertEqual(fetch.call_args.kwargs['start_date'],'2024-06-26')
            separate = [backtest.run_backtest(request) for request in requests]
        for combined, single in zip(shared,separate):
            self.assertEqual(combined['execution_info'],single['execution_info'])
            self.assertEqual(combined['equity_curve'],single['equity_curve'])
        self.assertNotEqual(shared[0]['execution_info']['history_start'],shared[1]['execution_info']['history_start'])
