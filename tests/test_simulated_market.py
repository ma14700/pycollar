import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
from server.core.simulated_market import load_replay_market, load_replay_daily

class SimulatedMarketTests(unittest.TestCase):
    def setUp(self):
        index=pd.date_range('2026-01-01',periods=200,freq='h')
        close=np.arange(200,dtype=float)+100
        self.frame=pd.DataFrame({'Open':close,'High':close+1,'Low':close-1,'Close':close},index=index)

    def test_replay_uses_history_to_warm_indicators_and_correct_start(self):
        with patch('server.core.simulated_market.fetch_data',return_value=self.frame) as fetch:
            result=load_replay_market('JM0','2026-01-05',True)
        self.assertEqual(result['start_index'],96)
        self.assertEqual(result['dates'][96],'2026-01-05 00:00:00')
        self.assertEqual(result['ma20'][96],self.frame.Close.iloc[77:97].mean())
        self.assertEqual(result['ma55'][96],self.frame.Close.iloc[42:97].mean())
        self.assertEqual(result['ma144'][:143],[None]*143)
        self.assertEqual(result['ma144'][143],self.frame.Close.iloc[:144].mean())
        self.assertEqual(result['multiplier'],60)
        self.assertTrue(fetch.call_args.kwargs['synthesize_60'])
        self.assertFalse(fetch.call_args.kwargs['cache_contract'])

    def test_replay_rejects_future_and_missing_requested_history(self):
        with patch('server.core.simulated_market.fetch_data',return_value=self.frame):
            with self.assertRaisesRegex(ValueError,'没有已完成'):
                load_replay_market('JM0','2027-01-01')
            with self.assertRaisesRegex(ValueError,'未覆盖'):
                load_replay_market('JM0','2024-01-01')
            with self.assertRaisesRegex(ValueError,'开始日期无效'):
                load_replay_market('JM0','bad')

    def test_indicator_values_do_not_depend_on_later_candles(self):
        changed=self.frame.copy()
        changed.iloc[150:,changed.columns.get_loc('Close')]+=100
        changed.iloc[150:,changed.columns.get_loc('High')]+=100
        with patch('server.core.simulated_market.fetch_data',side_effect=[self.frame,changed]):
            first=load_replay_market('JM0','2026-01-05')
            second=load_replay_market('JM0','2026-01-05')
        for name in ('ma20','ma55','ma144','dif','dea','macd'):
            self.assertEqual(first[name][:150],second[name][:150])

    def test_specific_contract_enforces_its_window_and_keeps_warmup(self):
        index = pd.date_range('2025-10-01', '2027-02-01', freq='h')
        close = 100 + np.arange(len(index), dtype=float) / 100
        frame = pd.DataFrame({'Open':close, 'High':close+1, 'Low':close-1, 'Close':close}, index=index)
        with patch('server.core.simulated_market.fetch_data',return_value=frame) as fetch:
            for symbol, start, end in [('JM2605','2025-12-01','2026-04-23'), ('JM2701','2026-08-01','2026-12-23')]:
                result = load_replay_market(symbol,None,data_provider='gm')
                self.assertEqual(result['analysis_window'], {'start':start,'end':end,'default_start':start})
                self.assertEqual(result['dates'][result['start_index']][:10],start)
                self.assertEqual(result['dates'][-1][:10],end)
                self.assertIsNotNone(result['ma55'][result['start_index']])
                self.assertEqual(result['data_info']['provider'], 'gm')
                self.assertEqual(fetch.call_args.kwargs['end_date'], end)
                self.assertEqual(fetch.call_args.kwargs['required_start_date'], start)
                self.assertLess(fetch.call_args.kwargs['start_date'], start)

    def test_source_selection_and_no_akshare_daily_fallback(self):
        with patch('server.core.simulated_market.fetch_futures_data',return_value=self.frame) as fetch:
            result=load_replay_market('JM0','2026-01-05',data_provider='akshare')
        self.assertTrue(fetch.call_args.kwargs['strict'])
        self.assertEqual(result['data_info']['provider_name'],'新浪财经')
        with patch('server.core.simulated_market.fetch_data',return_value=self.frame) as fetch:
            result=load_replay_market('JM0','2026-01-05',True,'gm')
        self.assertEqual(fetch.call_args.kwargs['data_provider'],'gm')
        self.assertTrue(fetch.call_args.kwargs['synthesize_60'])
        self.assertEqual(result['data_info']['provider_name'],'掘金量化')

    def test_daily_reference_uses_same_provider_and_contract_end(self):
        index=pd.date_range('2026-01-01','2027-02-01',freq='D')
        close=np.arange(len(index),dtype=float)+100
        frame=pd.DataFrame({'Open':close,'High':close+1,'Low':close-1,'Close':close},index=index)
        with patch('server.core.simulated_market.fetch_data',return_value=frame) as fetch:
            result=load_replay_daily('JM2701',None,'gm')
        self.assertEqual(fetch.call_args.kwargs['data_provider'],'gm')
        self.assertEqual(fetch.call_args.kwargs['period'],'daily')
        self.assertEqual(fetch.call_args.kwargs['required_start_date'],'2026-08-01')
        self.assertEqual(fetch.call_args.kwargs['end_date'],'2026-12-23')
        self.assertEqual(fetch.call_args.kwargs['start_date'],'2024-08-01')
        self.assertLess(result['dates'][0],'2026-08-01')
        self.assertLessEqual(result['dates'][-1],'2026-12-23')

    def test_daily_reference_rejects_invalid_or_repeated_dates(self):
        frame=self.frame.copy()
        with patch('server.core.simulated_market.fetch_data',return_value=frame):
            with self.assertRaisesRegex(ValueError,'日线日期重复'):
                load_replay_daily('JM0','2026-01-05','tqsdk')
        with self.assertRaisesRegex(ValueError,'开始日期无效'):
            load_replay_daily('JM0','bad','gm')

    def test_custom_contract_start_is_used_and_not_overridden(self):
        index=pd.date_range('2026-01-01','2027-01-01',freq='h')
        close=np.arange(len(index),dtype=float)+100
        frame=pd.DataFrame({'Open':close,'High':close+1,'Low':close-1,'Close':close},index=index)
        with patch('server.core.simulated_market.fetch_data',return_value=frame) as fetch:
            for date in ('2026-07-15','2026-09-01'):
                result=load_replay_market('JM2701',date,data_provider='gm')
                self.assertEqual(result['dates'][result['start_index']][:10],date)
                self.assertEqual(result['analysis_window'],{'start':date,'end':'2026-12-23','default_start':'2026-08-01'})
                self.assertEqual(fetch.call_args.kwargs['required_start_date'],date)
            fetch.return_value=frame.resample('D').first()
            daily=load_replay_daily('JM2701','2026-09-01','gm')
            self.assertEqual(fetch.call_args.kwargs['required_start_date'],'2026-09-01')
            self.assertLessEqual(daily['dates'][-1],'2026-12-23')
        with self.assertRaisesRegex(ValueError,'不能晚于'):
            load_replay_market('JM2701','2026-12-24')

    def test_weighted_source_is_used_for_both_timeframes(self):
        with patch('server.core.simulated_market.fetch_data',return_value=self.frame) as fetch:
            result=load_replay_market('JM0','2026-01-05',data_provider='gm',data_source='weighted')
            self.assertEqual(fetch.call_args.kwargs['data_source'],'weighted')
            self.assertEqual(result['data_info']['data_source'],'weighted')
        daily=self.frame.resample('D').first()
        with patch('server.core.simulated_market.fetch_data',return_value=daily) as fetch:
            load_replay_daily('JM0','2026-01-05',data_provider='gm',data_source='weighted')
            self.assertEqual(fetch.call_args.kwargs['data_source'],'weighted')
            warmup = pd.Timestamp('2026-01-05') - pd.Timestamp(fetch.call_args.kwargs['start_date'])
            self.assertGreater(warmup,pd.Timedelta(weeks=144))
        with self.assertRaisesRegex(ValueError,'不支持模拟加权'):
            load_replay_market('JM0','2026-01-05',data_provider='akshare',data_source='weighted')
        with self.assertRaisesRegex(ValueError,'不能使用加权'):
            load_replay_market('JM2701','2026-09-01',data_source='weighted')

    def test_sina_cannot_route_specific_contracts_to_replay_cache(self):
        with patch('server.core.simulated_market.fetch_data') as fetch:
            for synthesize in (False, True):
                with self.assertRaisesRegex(ValueError,'模拟具体合约请使用'):
                    load_replay_market('JM2701','2026-09-01',synthesize,'akshare')
            with self.assertRaisesRegex(ValueError,'模拟具体合约请使用'):
                load_replay_daily('JM2701','2026-09-01','akshare')
            fetch.assert_not_called()

    def test_five_minute_replay_keeps_contract_scope_and_groups_trading_sessions(self):
        day = '2026-08-24'
        index = pd.to_datetime([f'{day} {time}' for time in ('10:10','10:15','10:30','11:10','11:15','11:25','13:30','14:10','14:15')])
        frame = self.frame.iloc[:len(index)].set_axis(index)
        with patch('server.core.simulated_market.fetch_data',return_value=frame) as fetch:
            result=load_replay_market('JM2701',day,synthesize_60=True,data_provider='gm',period='5')
        self.assertEqual(fetch.call_args.kwargs['period'],'5')
        self.assertEqual(fetch.call_args.kwargs['required_start_date'],day)
        self.assertEqual(fetch.call_args.kwargs['end_date'],'2026-12-23')
        self.assertFalse(fetch.call_args.kwargs['synthesize_60'])
        self.assertEqual(result['data_info']['period'],'5')
        self.assertEqual(result['hour_slots'],[
            {'date':f'{day} 10:00:00','ranges':[[0,1],[2,4]]},
            {'date':f'{day} 11:15:00','ranges':[[4,6],[6,8]]},
            {'date':f'{day} 14:15:00','ranges':[[8,9]]},
        ])

    def test_five_minute_sina_bar_ending_on_hour_boundary_belongs_to_prior_slot(self):
        day = '2026-08-24'
        index = pd.to_datetime([f'{day} 09:55', f'{day} 10:00', f'{day} 10:05'])
        frame = self.frame.iloc[:len(index)].set_axis(index)
        with patch('server.core.simulated_market.fetch_futures_data',return_value=frame) as fetch:
            result=load_replay_market('JM0',day,data_provider='akshare',period='5')
        self.assertEqual(fetch.call_args.kwargs['period'],'5')
        self.assertTrue(fetch.call_args.kwargs['strict'])
        self.assertEqual(result['hour_slots'],[
            {'date':f'{day} 09:00:00','ranges':[[0,2]]},
            {'date':f'{day} 10:00:00','ranges':[[2,3]]},
        ])
