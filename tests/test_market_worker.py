import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from server.core import market_worker


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_WORKER = '''
import time
from uuid import uuid4
from server.core.market_worker import serve_worker

def open_session(request):
    return uuid4().hex

def collect(session, request):
    if request.get('hang'):
        time.sleep(30)
    if request.get('fail'):
        raise ValueError('private credentials')
    return {'session': session, 'symbol': request['symbol']}

def error_response(error, request):
    result = {'error': 'provider unavailable'}
    if request.get('disconnected'):
        result['restart_worker'] = True
    return result

serve_worker(open_session, collect, error_response)
'''


class MarketWorkerTests(unittest.TestCase):
    def request(self, symbol='JM0', timeout=10, **options):
        return market_worker.request_scoped_worker(
            'fixture', [sys.executable, '-c', FIXTURE_WORKER], {'symbol': symbol, **options},
            cwd=ROOT, timeout=timeout,
        )

    def test_worker_is_lazy_and_each_batch_reuses_only_its_own_session(self):
        with patch.object(market_worker, '_Worker', wraps=market_worker._Worker) as constructor:
            self.assertIsNone(self.request())
            with market_worker.market_worker_session():
                constructor.assert_not_called()
                first = self.request()
                self.assertEqual(self.request(fail=True), {'error': 'provider unavailable'})
                second = self.request('RB0')
            constructor.assert_called_once()
            self.assertEqual(first['session'], second['session'])
            self.assertEqual(second['symbol'], 'RB0')
            with market_worker.market_worker_session():
                self.assertNotEqual(self.request()['session'], first['session'])

    def test_timeout_kills_stuck_worker_and_next_symbol_opens_a_new_session(self):
        with market_worker.market_worker_session():
            first = self.request()
            with self.assertRaises(subprocess.TimeoutExpired):
                self.request(hang=True, timeout=0.2)
            self.assertNotEqual(self.request('RB0')['session'], first['session'])

    def test_terminal_disconnect_restarts_process_for_next_symbol(self):
        with market_worker.market_worker_session():
            first = self.request()
            error = self.request(fail=True, disconnected=True)
            self.assertEqual(error['error'], 'provider unavailable')
            self.assertNotEqual(self.request('RB0')['session'], first['session'])

    def test_connection_is_rotated_after_the_subscription_limit(self):
        with patch.object(market_worker, '_MAX_CALLS_PER_WORKER', 2), market_worker.market_worker_session():
            first = self.request()
            self.assertEqual(self.request('RB0')['session'], first['session'])
            self.assertNotEqual(self.request('AG0')['session'], first['session'])
