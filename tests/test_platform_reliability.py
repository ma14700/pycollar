"""Regression checks for optimization and the history API, using no user data."""
import contextlib
import inspect
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import main
from routers import backtest
from core.optimizer import StrategyOptimizer


from core.database import Base, BacktestRecord
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from fastapi import HTTPException
from core.history import history_page


class OutOfSampleTests(unittest.TestCase):
    def test_failed_secondary_validation_does_not_lose_main_report(self):
        request = backtest.BacktestRequest(symbol='JM0', period='60', strategy_params={}, auto_optimize=True)
        with patch.object(backtest.BacktestEngine, 'run', return_value={'metrics': {'net_profit': 30}}), \
                patch.object(StrategyOptimizer, 'validate_candidate', side_effect=RuntimeError('history changed')), \
                self.assertLogs(backtest.logger, level='ERROR'):
            result = backtest.run_backtest(request)
        self.assertEqual(result['metrics']['net_profit'], 30)
        self.assertFalse(result['optimization_info']['triggered'])

    def test_training_excludes_holdout_and_worse_holdout_is_reported(self):
        optimizer = StrategyOptimizer()
        dates = [f'2025-01-{day:02d} 10:00:00' for day in range(1, 21)]
        base, candidate = {'fast_period': 10}, {'fast_period': 15}
        def report(calendar, rate):
            return {'equity_curve': [{'date': value} for value in calendar],
                    'metrics': {'return_rate': rate, 'total_trades': 4}}
        with patch.object(optimizer, 'optimize', return_value=(candidate, report(dates[:14], 20))) as select, \
                patch.object(optimizer.engine, 'run', side_effect=[report(dates[14:], 3), report(dates[14:], -5)]) as run:
            result = optimizer.validate_candidate(report(dates, 18), symbol='RB0', period='60', initial_params=base)
        self.assertEqual(select.call_args.kwargs['expected_dates'], dates[:14])
        self.assertEqual(select.call_args.kwargs['end_date'], '2025-01-14')
        self.assertEqual([call.kwargs['start_date'] for call in run.call_args_list], ['2025-01-15'] * 2)
        self.assertEqual((result['original_return'], result['optimized_return']), (3, -5))


def result(profit):
    return {'metrics': {'initial_cash': 10000, 'final_value': 10000 + profit}}


class OptimizerTests(unittest.TestCase):
    def test_unsupported_strategy_never_runs_trials(self):
        optimizer = StrategyOptimizer()
        with patch.object(optimizer.engine, 'run') as run:
            self.assertIsNone(optimizer.optimize('JM0', '60', {}, strategy_name='MA20MA55RR3Strategy')[1])
            run.assert_not_called()

    def test_unsupported_api_strategy_has_no_validation_annotation(self):
        request = backtest.BacktestRequest(symbol='JM0', period='60', strategy_params={}, auto_optimize=True,
                                       strategy_name='MA20MA55CrossoverStrategy')
        with patch.object(backtest.BacktestEngine, 'run', return_value={'metrics': {'net_profit': 1}}), \
                patch.object(StrategyOptimizer, 'validate_candidate') as validate:
            self.assertEqual(backtest.run_backtest(request)['optimization_info'], {'triggered': False})
        validate.assert_not_called()

    def test_above_target_baseline_does_not_stop_at_a_worse_trial_and_period_strings_are_typed(self):
        optimizer = StrategyOptimizer()
        with patch.object(optimizer.engine, 'run', side_effect=[result(2500), result(3100)]) as run, \
             patch('core.optimizer.random.sample', return_value=['fast_period']), \
             patch('core.optimizer.random.choice', side_effect=[7, 9]), contextlib.redirect_stdout(io.StringIO()):
            params, best = optimizer.optimize('JM0', '60', {'fast_period': '10', 'slow_period': '20'},
                                              baseline_result=result(2800), max_trials=2)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(params, {'fast_period': 9, 'slow_period': 20})
        self.assertEqual(best, result(3100))

    def test_only_strict_improvements_are_returned_and_duplicates_skipped(self):
        for profit, improved in [(50, False), (100, False), (110, True)]:
            optimizer = StrategyOptimizer()
            with patch.object(optimizer.engine, 'run', return_value=result(profit)) as run, \
                 patch('core.optimizer.random.sample', return_value=['fast_period']), \
                 patch('core.optimizer.random.choice', return_value=7), contextlib.redirect_stdout(io.StringIO()):
                _, best = optimizer.optimize('JM0', '60', {'fast_period': 10},
                                             baseline_result=result(100), max_trials=5)
            self.assertEqual(best is not None, improved)
            self.assertEqual(run.call_count, 1)

    def test_dkx_search_changes_real_parameters(self):
        optimizer = StrategyOptimizer()
        with patch.object(optimizer.engine, 'run', return_value=result(200)) as run, \
             patch('core.optimizer.random.sample', return_value=['take_profit_points', 'stop_loss_points']), \
             patch('core.optimizer.random.choice', side_effect=[150, 80]), contextlib.redirect_stdout(io.StringIO()):
            optimizer.optimize('JM0', 'daily', {}, strategy_name='DKXFixedTPSLStrategy',
                               baseline_result=result(0), max_trials=1)
        self.assertEqual(run.call_args.args[2], {'take_profit_points': 150, 'stop_loss_points': 80})


class HistoryTests(unittest.TestCase):
    def test_archive_gives_bounded_pages_and_totals_over_all_matches(self):
        from datetime import datetime, date
        values = [('JM2701', 100), ('JM2705', 200), ('RB2701', -100)]
        for symbol, profit in values:
            self.db.add(BacktestRecord(symbol=symbol, timestamp=datetime(2025, 1, 1, 20),
                                      strategy_name='test', net_profit=profit, initial_cash=1000,
                                      return_rate=99, max_drawdown=5, detail_data={'large': [1] * 300}))
        self.db.commit()
        opts = dict(limit=1, query='焦煤', alias_symbols=['JM'], start=date(2025, 1, 1), end=date(2025, 1, 1), sort='returnPct')
        first = backtest.get_backtest_archive(db=self.db, page=1, **opts)
        second = backtest.get_backtest_archive(db=self.db, page=2, **opts)
        self.assertEqual([first['items'][0]['symbol'], second['items'][0]['symbol']], ['JM2705', 'JM2701'])
        self.assertEqual(first['total'], 2)
        self.assertEqual(first['stats']['averageReturn'], 15)
        self.assertEqual(first['archive_total'], 3)
        self.assertNotIn('detail_data', first['items'][0])
        self.assertNotIn('ranking', backtest.get_backtest_archive(db=self.db, charts=False))

    def test_chinese_crypto_alias_matches_the_slash_in_the_symbol(self):
        for symbol in ('BTC/USDT', 'ETH/USDT', 'BTC/USDC'):
            self.db.add(BacktestRecord(symbol=symbol, detail_data={}))
        self.db.commit()
        page = backtest.get_backtest_archive(db=self.db, query='比特币', alias_symbols=['BTC/USDT'], charts=False)
        self.assertEqual([record['symbol'] for record in page['items']], ['BTC/USDT'])

    def test_cursor_pages_survive_inserts_and_deletes_without_duplicates(self):
        for index in range(7):
            self.db.add(BacktestRecord(symbol=str(index), detail_data={'metrics': {}}))
        self.db.commit()
        first = history_page(self.db, limit=3)
        self.assertEqual([item['id'] for item in first['items']], [7, 6, 5])
        self.db.add(BacktestRecord(symbol='new', detail_data={}))
        self.db.query(BacktestRecord).filter(BacktestRecord.id == 4).delete()
        self.db.commit()
        second = history_page(self.db, cursor=first['next_cursor'], limit=3)
        self.assertEqual([item['id'] for item in second['items']], [3, 2, 1])
        self.assertFalse(second['has_more'])
        self.assertIsNone(second['next_cursor'])

    def test_backtest_does_not_write_hidden_summary_records(self):
        metrics = dict(initial_cash=10000, final_value=10100, net_profit=100)
        with patch.object(backtest, 'BacktestEngine') as engine, \
             patch.object(backtest, 'BacktestRecord') as record, contextlib.redirect_stdout(io.StringIO()):
            engine.return_value.run.return_value = {'metrics': metrics}
            response = backtest.run_backtest(backtest.BacktestRequest(symbol='JM0', period='daily', strategy_params={}))
        record.assert_not_called()
        self.assertEqual(response['metrics'], metrics)

    def setUp(self):
        self.engine = create_engine('sqlite:///:memory:')
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_missing_detail_and_delete_preserve_404(self):
        for endpoint in (backtest.get_backtest_detail, backtest.delete_backtest):
            with self.assertRaises(HTTPException) as raised:
                endpoint(999, self.db)
            self.assertEqual(raised.exception.status_code, 404)

    def test_list_does_not_select_heavy_json_and_detail_remains_complete(self):
        self.db.add(BacktestRecord(symbol='JM0', detail_data={'large': [1] * 1000}))
        self.db.commit()
        statements = []
        event.listen(self.engine, 'before_cursor_execute', lambda conn, cursor, statement, *args: statements.append(statement))
        records = backtest.list_backtests(self.db)
        self.assertEqual(len(records), 1)
        selected = statements[0].split('FROM')[0]
        self.assertNotIn('detail_data', selected)
        self.assertNotIn('strategy_params', selected)
        self.assertEqual(len(backtest.get_backtest_detail(records[0]['id'], self.db)['detail_data']['large']), 1000)

    def test_blocking_handlers_are_threadpool_routes(self):
        for handler in (main.scan_strategy, backtest.save_backtest_result, backtest.list_backtests,
                        backtest.get_backtest_detail, backtest.delete_backtest, main.get_strategy_code):
            self.assertFalse(inspect.iscoroutinefunction(handler))

    def test_strategy_code_and_dkx_exports_remain_available(self):
        from core import strategy
        for symbol in ('DKX', 'DKXStrategy', 'DKXFixedTPSLStrategy', 'DKXPartialTakeProfitStrategy'):
            self.assertTrue(hasattr(strategy, symbol))
        payload = main.get_strategy_code()
        self.assertEqual(payload['module'], 'strategy.py')
        self.assertIn('TrendFollowingStrategy', payload['code'])
        dkx_payload = main.get_strategy_code('strategy_dkx.py')
        self.assertEqual(dkx_payload['module'], 'strategy_dkx.py')
        self.assertIn('class DKXStrategy', dkx_payload['code'])
        self.assertIn('class DKXFixedTPSLStrategy', dkx_payload['code'])
        self.assertTrue(any(item['key'] == 'strategy_dkx.py' for item in dkx_payload['modules']))
        with self.assertRaises(HTTPException) as raised:
            main.get_strategy_code('../main.py')
        self.assertEqual(raised.exception.status_code, 400)

    def test_database_failure_rolls_back(self):
        request = backtest.SaveBacktestRequest(symbol='JM0', period='daily', strategy_name='test',
                                            strategy_params={}, detail_data={})
        with patch.object(self.db, 'commit', side_effect=RuntimeError('test write failure')), \
             patch.object(self.db, 'rollback', wraps=self.db.rollback) as rollback, \
             contextlib.redirect_stdout(io.StringIO()), self.assertRaises(HTTPException):
            backtest.save_backtest_result(request, self.db)
        rollback.assert_called_once()


if __name__ == '__main__':
    unittest.main()
