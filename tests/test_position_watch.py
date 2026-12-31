import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
import pandas as pd
from server.core.position_watch import (replay, watch_chart, last_scheduled_close, daily_prefix,
                                        watch_position, check_fill, FillMismatch)
from server.core.synthetic_hour import trading_hour_windows


class PositionWatchTest(unittest.TestCase):
    def setUp(self):
        times = []
        for start, _, sections in trading_hour_windows(pd.Timestamp('2026-01-01'), pd.Timestamp('2026-03-06'), 'JM2605'):
            if start.weekday() < 5:
                for a,b in sections:
                    times.extend(pd.date_range(a,b,freq='5min',inclusive='left'))
        self.raw = pd.DataFrame(dict(Open=100.,High=100.5,Low=99.5,Close=100.), index=times)
        self.entry = pd.Timestamp('2026-03-06 09:00')

    def run_at(self, time, strategy='A', side=1):
        return replay(self.raw,'JM2605','tqsdk',self.entry,100.,side,1,strategy,.5,False,
                      pd.Timestamp('2026-03-06 '+time))

    def test_plus_uses_cross_close_never_loosens_and_handles_partial_hour(self):
        from server.core.synthetic_hour import synthesize_hour
        now = pd.Timestamp('2026-03-06 10:05')
        bars = synthesize_hour(self.raw, 'JM2605', now=now)
        bars.iloc[-21:-1,bars.columns.get_loc('Close')] = 99.99
        bars.loc[self.entry,['High','Close']] = [103,102]
        self.raw.loc['2026-03-06 10:00'] = [104,104,103,104]
        def run(version='C1+'):
            return replay(self.raw,'JM2605','tqsdk',self.entry,100.,1,1,version,.5,False,now,bars)
        result = run()
        self.assertEqual(run('C2+')['stop'],100.5)
        self.assertEqual(result['dual']['actual'],100)
        self.assertEqual(result['dual']['entry'],102)
        self.assertEqual(result['stop'],100.5)
        self.assertEqual(result['best'],3)
        self.raw.loc['2026-03-06 10:00'] = [101,101,100.5,101]
        result = run()
        self.assertEqual(result['exit']['price'],100.5)
        self.assertTrue(result['dual']['active'])
        self.assertEqual(result['dual']['time'],'2026-03-06 10:00')
        self.assertEqual(result['dual']['signal_bar'],'2026-03-06 09:00')
        self.assertEqual(run('C2+')['exit']['price'],100.5)
        self.raw.loc['2026-03-06 10:00'] = [99,101,98,100]
        self.assertEqual(run()['exit']['price'],99)

    def test_c2_plus_filters_13_per_mille_on_both_legs(self):
        from server.core.synthetic_hour import synthesize_hour
        now = pd.Timestamp('2026-03-06 11:15')
        bars = synthesize_hour(self.raw, 'JM2605', now=now)
        bars.iloc[-22:-2,bars.columns.get_loc('Close')] = 100.01
        bars.loc[self.entry,['Low','Close']] = [97,98]
        bars.loc['2026-03-06 10:00',['Open','High','Low','Close']] = [98,98.5,94,96.7]
        self.raw.loc['2026-03-06 10:00'] = [98,98.5,94,96.7]
        def run(version):
            return replay(self.raw,'JM2605','tqsdk',self.entry,100.,-1,1,version,.5,False,now,bars)
        self.assertEqual(run('C1+')['dual']['actual'],98.5)
        result = run('C2+')
        self.assertEqual(result['big_candle_pct'],1.4)
        self.assertEqual(result['dual']['actual'],100)
        self.assertEqual(result['stop'],98)
        self.assertTrue(any(e['action'].startswith('C2+') for e in result['events']))
        self.assertIsNone(run('C2')['dual'])
        bars.loc['2026-03-06 10:00','Close'] = 96.5
        self.assertEqual(run('C2+')['dual']['actual'],98.5)

    def test_plus_structural_protection_serializes_after_virtual_entry(self):
        from fastapi.encoders import jsonable_encoder
        from server.core.synthetic_hour import synthesize_hour
        now = pd.Timestamp('2026-03-06 11:15')
        bars = synthesize_hour(self.raw, 'JM2605', now=now)
        bars.iloc[-22:-2,bars.columns.get_loc('Close')] = 100.01
        bars.loc[self.entry,['Low','Close']] = [97,98]
        bars.loc['2026-03-06 10:00',['Open','High','Low','Close']] = [96,96,92,93]
        result = replay(self.raw,'JM2605','tqsdk',self.entry,100.,-1,1,'C1+',.5,False,now,bars)
        self.assertIs(jsonable_encoder(result)['dual']['active'], False)
        self.assertEqual(result['last_protection'],96)
    def test_balanced_watch_uses_signal_atr_and_current_candle_atr(self):
        for side in (1, -1):
            self.raw.loc[self.entry:, ['Open','High','Low','Close']] = [100,100.5,99.5,100]
            self.raw.loc[self.entry: self.entry+pd.Timedelta(minutes=55), ['High','Low','Close']] = (
                [102,99.5,102] if side==1 else [100.5,98,98])
            r = self.run_at('10:00','C-ATR均衡',side)
            self.assertEqual(r['initial'],100-side)
            self.assertEqual(r['guard'],100+side*2)
            self.assertEqual(r['trail'],100+side*5)
            self.assertEqual(r['stop'],100)
            self.assertEqual(r['trail_label'],'5 ATR')
            self.raw.loc[self.entry+pd.Timedelta(hours=1):, ['Open','High','Low','Close']] = (
                [104,105,103,105] if side==1 else [96,97,95,95])
            r = self.run_at('11:15','C-ATR均衡',side)
            self.assertEqual(r['stop'],100+side*3)
            self.assertEqual(r['reason'],'结构止盈')

    def test_live_fill_cannot_use_earlier_sa_stop(self):
        from server.core.synthetic_hour import synthesize_hour
        self.raw.loc[self.entry:] = [1027,1029,1026,1027]
        self.raw.loc[self.entry:'2026-03-06 09:25'] = [1032,1036,1031,1033]
        self.raw.loc[self.entry] = [1033,1034,1031,1032]
        self.raw.loc['2026-03-06 09:30'] = [1028,1036,1026,1029]
        self.raw = self.raw.loc[:'2026-03-06 09:55']
        self.raw.loc[:'2026-03-05'] = [1030,1034,1027,1030]
        hours = synthesize_hour(self.raw,'SA2705',now=pd.Timestamp('2026-03-06 10:00'))
        with (patch('server.core.position_watch.load_minutes', return_value=(self.raw,True)),
              patch('server.core.position_watch.watch_hours',return_value=hours)):
            def run():
                return watch_position('SA2705','tqsdk',str(self.entry),1027,-1,1,'C1',1,live=True)
            result=run()
            self.assertEqual(result['estimated_fill']['start'],'2026-03-06 09:30')
            self.assertEqual(result['stop'],1034)
            self.assertIsNone(result['exit'])
            self.assertEqual(self.raw.loc['2026-03-06 09:30','High'],1036)
            self.raw.loc['2026-03-06 09:45','High']=1035
            self.assertEqual(run()['exit']['time'],'2026-03-06 09:45')

    def test_estimation_stays_in_trading_hour(self):
        self.raw.loc['2026-03-06 13:35','Low']=96
        start=pd.Timestamp('2026-03-06 11:15')
        now=pd.Timestamp('2026-03-06 14:15')
        self.assertEqual(check_fill(self.raw,start,97,now,'SA2705'),pd.Timestamp('2026-03-06 13:35'))
        for stamp in ['10:00','11:16']:
            with self.assertRaises(FillMismatch):
                check_fill(self.raw,pd.Timestamp('2026-03-06 '+stamp),97,now,'SA2705')

    def test_fill_check_only_uses_completed_minutes(self):
        end = self.entry + pd.Timedelta(minutes=5)
        check_fill(self.raw, self.entry, 99, end-pd.Timedelta(seconds=1),'SA2705')
        for price in (99.5,100,100.5):
            check_fill(self.raw, self.entry+pd.Timedelta(minutes=2), price, end,'SA2705')
        with self.assertRaisesRegex(FillMismatch, '99.5–100.5') as ctx:
            check_fill(self.raw, self.entry, 99, end,'SA2705')
        self.assertNotIn('后续首次', str(ctx.exception))

    def test_daily_history_excludes_first_visible_trading_day(self):
        daily=self.raw.resample('D').first().dropna()
        with patch('server.core.position_watch.MarketCache.latest_candles',return_value=daily):
            rows=daily_prefix('JM2605','tqsdk','2026-03-06')
            self.assertEqual(rows[-1],['2026-03-05',100.,100.,99.5,100.5])

    def test_local_chart_reuses_hours_and_rebuilds_after_correction(self):
        raw = self.raw.assign(Volume=1., OpenInterest=2.)
        with TemporaryDirectory() as folder, patch('server.core.market_cache.CACHE_DB_PATH', Path(folder)/'test.db'), \
                patch('server.core.position_watch.fetch_data') as vendor, \
                patch('server.core.market_cache.MarketCache.latest_minutes', return_value=raw):
            first = watch_chart('JM2605', 'tqsdk', True)
            self.assertEqual(len(first['trading_dates']), len(first['bars'])+145)
            self.assertEqual(len(first['warmup']),145)
            self.assertEqual(first['hour_ends'][-1], first['confirmed'])
            self.assertEqual(first['trading_dates'][-1], '2026-03-09')
            with patch('server.core.position_watch.synthesize_hour', side_effect=AssertionError):
                self.assertEqual(first, watch_chart('JM2605', 'tqsdk', True))
            raw.iloc[-1, raw.columns.get_loc('Close')] = 100.5
            last = watch_chart('JM2605', 'tqsdk', True)['bars'][-1]
            vendor.assert_not_called()
            self.assertEqual(last[2], 100.5)
            self.assertGreater(last[8], last[9])
            self.assertAlmostEqual(last[10], 2*(last[8]-last[9]), delta=.0003)
            self.assertEqual(last[11], 1)

    def test_practice_chart_uses_only_data_available_at_save(self):
        raw = self.raw.assign(Volume=1., OpenInterest=2.)
        raw.loc['2026-03-06 09:05','High']=199
        raw.loc['2026-03-06 09:10','High']=299
        with (TemporaryDirectory() as folder,
              patch('server.core.market_cache.CACHE_DB_PATH', Path(folder)/'test.db'),
              patch('server.core.position_watch.fetch_data') as vendor,
              patch('server.core.position_watch.MarketCache.latest_minutes', return_value=raw)):
            chart=watch_chart('JM2605','tqsdk',True,saved_until='2026-03-06 09:10',entry_time='2026-03-06 09:00')
            self.assertEqual(chart['bars'][-1][0],'2026-03-06 09:00')
            self.assertEqual(chart['bars'][-1][4],199)
            self.assertEqual(chart['hour_ends'][-1],'2026-03-06 09:10')
            vendor.assert_not_called()

    def test_live_chart_includes_partial_hour_without_confirming_it(self):
        raw=self.raw.loc[:'2026-03-06 09:05'].assign(Volume=1., OpenInterest=2.)
        raw.loc['2026-03-06 09:05','Close']=100.5
        with (TemporaryDirectory() as folder,
              patch('server.core.market_cache.CACHE_DB_PATH', Path(folder)/'test.db'),
              patch('server.core.position_watch.load_minutes', return_value=(raw,True))):
            history=watch_chart('JM2605','tqsdk',True)
            live=watch_chart('JM2605','tqsdk',True,live=True)
            self.assertEqual(live['confirmed'],history['confirmed'])
            self.assertEqual(live['bars'][:-1],history['bars'])
            self.assertEqual(live['bars'][-1][:3],['2026-03-06 09:00',100.,100.5])
            self.assertEqual(live['hour_ends'][-1],'2026-03-06 09:10')

    def test_saved_chart_intrabar_entry_and_exclusive_end(self):
        raw = self.raw.assign(Volume=1., OpenInterest=2.)
        raw.index = raw.index.tz_localize('Asia/Shanghai').tz_convert('UTC')
        with (TemporaryDirectory() as folder,
              patch('server.core.market_cache.CACHE_DB_PATH', Path(folder)/'test.db'),
              patch('server.core.position_watch.load_minutes', return_value=(raw,True))):
            def review(time):
                return watch_chart('JM2605','tqsdk',True,saved_until='2026-03-06 11:15',
                                   entry_time='2026-03-06 '+time)
            for time in ('09:15','09:59','10:00'):
                self.assertTrue(review(time)['bars'])
            for time in ('10:20','11:15'):
                with self.assertRaisesRegex(ValueError,'缺少开仓时段'):
                    review(time)

    def test_partial_hour_ignores_data_before_current_session(self):
        raw = self.raw.assign(Volume=1., OpenInterest=2.)
        raw.loc['2026-03-05 22:05','High']=999
        raw.index = raw.index.tz_localize('Asia/Shanghai')
        from server.core.synthetic_hour import synthesize_hour
        hours = synthesize_hour(raw,'JM2605',now=pd.Timestamp('2026-03-05 22:00'))
        with (patch('server.core.position_watch.load_minutes', return_value=(raw,True)),
              patch('server.core.position_watch.watch_hours', return_value=hours)):
            result=watch_chart('JM2605','tqsdk',True,saved_until='2026-03-06 09:20',entry_time='2026-03-06 09:15')
            self.assertEqual(result['bars'][-1][4],100.5)
        with (patch('server.core.position_watch.load_minutes', return_value=(raw,True)),
              patch('server.core.position_watch.watch_hours', return_value=hours.tail(10).copy())):
            with self.assertRaisesRegex(ValueError,'历史不足'):
                watch_chart('JM2605','tqsdk',True,saved_until='2026-03-06 09:20')

    def test_breakeven_at_close_only_and_touch_before_next_close(self):
        self.raw.loc['2026-03-06 09:55',['High','Close']] = [103,102]
        self.assertEqual(self.run_at('09:59')['stop'],99)
        self.assertEqual(self.run_at('10:00')['stop'],100)
        self.assertEqual(self.run_at('10:05')['status'],'已触线，等待新交叉')
        self.assertEqual(self.run_at('10:05','C')['status'],'等待重入')

    def test_c_presets_distinguish_gap_from_body(self):
        self.raw.loc['2026-03-06 09:55',['High','Close']] = [103.5,102]
        self.raw.loc['2026-03-06 10:00':] = [103,104,102.5,103.3]
        c1, c2 = (self.run_at('11:15', v) for v in ('C1','C2'))
        self.assertEqual((c1['trail'], c2['trail']), (103,103))
        self.assertEqual((c1['stop'], c2['stop']), (102.5,100))
        self.assertEqual([e['bar_time'] for e in c1['events'] if e.get('kind')=='activation'],['2026-03-06 09:00'])
        self.assertEqual(c1['events'][-1]['source_time'],'2026-03-06 10:00')
        self.assertEqual(self.run_at('11:15','C')['trail'],105)

    def test_rolling_window_does_not_require_all_warmup_days(self):
        raw = self.raw.assign(Volume=1., OpenInterest=2.)
        with TemporaryDirectory() as folder, patch('server.core.market_cache.CACHE_DB_PATH', Path(folder)/'test.db'), patch('server.core.position_watch.fetch_data', return_value=raw) as vendor:
            chart = watch_chart('JM2605', 'tqsdk')
            self.assertFalse(chart['cached'])
            args = vendor.call_args.kwargs
            self.assertGreater(args['required_start_date'], args['start_date'])

    def test_weekend_and_first_completed_bar(self):
        for symbol, expected in [('JM2605','2026-03-06 23:00'), ('AG2605','2026-03-07 02:30')]:
            self.assertEqual(last_scheduled_close(symbol, pd.Timestamp('2026-03-09 09:04')), pd.Timestamp(expected))
        now = pd.Timestamp('2026-03-09 09:05')
        self.assertEqual(last_scheduled_close('JM2605', now), now)

    def test_exit_keeps_gap_source_and_levels(self):
        self.raw.loc['2026-03-06 09:55',['High','Close']] = [103.5,102]
        self.raw.loc['2026-03-06 10:00':] = [103,104,102.5,103.3]
        self.raw.loc['2026-03-06 11:15'] = [101,102,100,101]
        r = self.run_at('11:20','C1')
        self.assertEqual((r['trail'],r['reference5'],r['last_protection']), (103,105,102.5))
        self.assertIn('前收 102 → 本收 103.3',r['events'][-2]['detail'])
        self.assertIn('100 → 102.5',r['events'][-2]['detail'])
        self.assertIn('跳空越线',r['events'][-1]['detail'])
        self.assertEqual(r['exit']['price'],101)
        self.assertEqual(self.run_at('09:05','C2',-1)['reference5'],95)

    def test_short_initial_stop_cannot_retry(self):
        self.raw.loc[self.entry,'High']=101
        r=self.run_at('09:05','C',-1)
        self.assertEqual(r['initial'],101)
        self.assertEqual(r['status'],'已触线，等待新交叉')
        self.assertEqual(r['exit'], dict(time='2026-03-06 09:00', price=101, reason='初始止损'))

    def test_pending_then_gap_fill(self):
        self.raw.loc['2026-03-06 09:55','High'] = 103
        self.raw.loc['2026-03-06 10:00'] = [98, 99, 97, 98]
        pending = self.run_at('10:00')
        self.assertIsNone(pending['exit'])
        self.assertIn('下一根', pending['status'])
        self.assertEqual(self.run_at('10:05')['exit']['price'], 98)

    def test_midbar_entry_excludes_previous_lows(self):
        self.raw.loc[self.entry,'Low']=95
        self.entry+=pd.Timedelta(minutes=10)
        self.assertEqual(self.run_at('10:00')['stop'],99)

    def test_final_minutes_use_close_for_excursion_and_whole_bar_for_structure(self):
        self.raw.loc['2026-03-06 09:00':'2026-03-06 09:55']=[102,110,101,102]
        self.entry=pd.Timestamp('2026-03-06 09:58')
        result=self.run_at('10:00','C1')
        self.assertEqual(result['best'],2)
        self.assertEqual(result['stop'],100)
        self.raw.loc['2026-03-06 10:00':]=[102,104,101.5,102]
        result=self.run_at('11:15','C1')
        self.assertEqual(result['stop'],101)
        self.assertIn('取最低 101',result['events'][-1]['detail'])
        self.assertNotIn('nan',str(result).lower())

    def test_partial_entry_short_uses_entire_hour_high_without_early_touch(self):
        self.raw.loc['2026-03-06 09:00':'2026-03-06 09:55']=[98,98.5,96,97]
        self.raw.loc[self.entry]=[99,102,90,98]
        self.entry+=pd.Timedelta(minutes=10)
        result=self.run_at('10:00','C1',-1)
        self.assertIsNone(result['exit'])
        self.assertEqual(result['best'],4)
        self.assertEqual(result['stop'],100)
        self.assertTrue(any('取最高 102' in e['detail'] for e in result['events']))

    def test_structure_from_completed_candle(self):
        self.raw.loc['2026-03-06 09:00':'2026-03-06 09:55']=[100,104,100,104]
        self.raw.loc['2026-03-06 10:00':'2026-03-06 11:10']=[104,108,103,107]
        self.assertEqual(self.run_at('11:10')['stop'],100)
        result = self.run_at('11:15')
        self.assertIsNone(result['exit'])
        self.assertEqual(result['stop'],103)
