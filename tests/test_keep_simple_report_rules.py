import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pandas as pd

from server.core import keep_simple_v2_report as report
from server.core.keep_simple_replay import add_position, manage_quarter, open_position, replay_tracks
from server.core.keep_simple_rules import Calendar, assess


DAY = pd.Timestamp('2026-11-06')


def sample_bar(**overrides):
    values = dict(Index=DAY + pd.Timedelta(hours=10), trade_day=DAY, expected_daily_date=DAY-pd.offsets.BDay(1), weighted_date=DAY-pd.offsets.BDay(1),
                  contract_date=DAY-pd.offsets.BDay(1), close=105., open=101., high=108., low=99.,
                  weighted_close=205., weighted_ma144=190., previous_weighted_close=203., previous_contract_close=103.,
                  weighted_w_oi_pct=0.3, weighted_daily_close=203., weighted_dkx=200., weighted_madkx=198.,
                  contract_daily_close=105., contract_dkx=103., contract_madkx=102., contract_volume=90_000.,
                  ma20=100., ma55=96., dif=2., hist=0.5, avg20_rng=10., ma_cross_age=2.,
                  high3=111., low3=97., dead_water=False, highs=(155.,), lows=(70.,))
    values.update(overrides)
    return SimpleNamespace(**values)


def calendar(*events):
    return Calendar.from_payload({'covered_from': '2026-11-01T00:00:00', 'covered_to': '2026-11-15T00:00:00',
                                  'events': list(events)})


class KeepSimpleRulesTests(unittest.TestCase):
    def test_grades_use_the_correct_track_and_require_directional_hist_on_countertrend(self):
        aligned = assess(sample_bar(), 'JM', calendar())
        self.assertEqual((aligned['score'], aligned['grade'], aligned['stop']), (6, 'A', 92.5))
        reverse = dict(weighted_daily_close=197., weighted_dkx=200., weighted_madkx=202.)
        self.assertEqual(assess(sample_bar(**reverse), 'JM', calendar())['grade'], 'B')
        gated = assess(sample_bar(**reverse, hist=-0.2), 'JM', calendar())
        self.assertEqual(gated['grade'], 'C')
        self.assertFalse(gated['checks']['c4'])
        self.assertEqual(assess(sample_bar(**reverse), 'SA', calendar())['grade'], 'C')

    def test_all_vetoes_override_a_valid_trigger_and_boundary_is_inclusive(self):
        cases = {
            'oi': dict(weighted_w_oi_pct=-1.20001),
            'ma144': dict(weighted_close=195.6, weighted_ma144=200.),
            'stretch': dict(close=123.1, ma_cross_age=0),
            'dead_water': dict(dead_water=True),
            'window': dict(Index=DAY + pd.Timedelta(hours=14, minutes=45)),
        }
        for key, overrides in cases.items():
            with self.subTest(key=key):
                result = assess(sample_bar(**overrides), 'JM', calendar())
                self.assertTrue(result['red_lines'][key])
                self.assertEqual(result['grade'], 'C')
        self.assertFalse(assess(sample_bar(weighted_w_oi_pct=-1.2), 'JM', calendar())['red_lines']['oi'])

    def test_calendar_and_oi_gaps_never_validate_as_safe(self):
        missing_calendar = assess(sample_bar(), 'JM', Calendar.from_payload(None))
        self.assertFalse(missing_calendar['checks']['c6'])
        self.assertIsNone(missing_calendar['red_lines']['window'])
        missing_oi = assess(sample_bar(weighted_w_oi_pct=float('nan')), 'JM', calendar())
        self.assertEqual(missing_oi['grade'], 'C')
        self.assertIsNone(missing_oi['red_lines']['oi'])
        event = {'time': '2026-11-06T10:15:00', 'known_at': '2026-11-06T10:01:00', 'importance': 4, 'title': '宏观事件'}
        gate = calendar(event)
        self.assertFalse(assess(sample_bar(), 'JM', gate)['red_lines']['window'])
        self.assertTrue(assess(sample_bar(), 'JM', gate, fill_time=DAY + pd.Timedelta(hours=10, minutes=5))['red_lines']['window'])

    def test_stop_and_partial_use_completed_quarters_without_favorable_path_assumptions(self):
        bar = sample_bar()
        decision = assess(bar, 'JM', calendar())
        pos = open_position(decision, bar, bar.Index, bar.Index, 100_000, 10, 60, False)
        self.assertEqual((pos.initial_lots, pos.risk_cash), (2, 1500))
        self.assertEqual(manage_quarter(pos, bar.Index, 91, 150, 88, 99)[::2], (91, 'STOP'))
        self.assertIsNone(pos.partial_time)
        self.assertIsNone(manage_quarter(pos, bar.Index, 105, 142.5, 96, 140))
        self.assertEqual((pos.stop, pos.lots, pos.realized), (105., 1, 37.5))
        self.assertEqual(manage_quarter(pos, bar.Index + pd.Timedelta(minutes=15), 104, 111, 102, 110)[::2], (104, 'STOP'))

    def test_retracement_after_breakeven_exits_on_that_quarter(self):
        bar = sample_bar()
        for side in (1, -1):
            with self.subTest(side=side):
                decision = {**assess(bar, 'JM', calendar()), 'direction':side,
                            'price':105., 'stop':105.-side*10, 'risk':10.}
                pos = open_position(decision, bar, bar.Index, bar.Index, 100_000, 2, 60, False)
                high, low, close = (118,100,101) if side == 1 else (110,92,109)
                fill = manage_quarter(pos, bar.Index, 105, high, low, close)
                self.assertEqual(fill, (105, bar.Index+pd.Timedelta(minutes=15), 'STOP'))

    def test_open_position_uses_both_cash_limits(self):
        bar = sample_bar()
        decision = {**assess(bar,'JM',calendar()), 'price':1400.5, 'risk':1.5, 'stop':1399.}
        pos = open_position(decision,bar,bar.Index,bar.Index,10_000,2,60,False)
        self.assertEqual(pos.initial_lots, 1)
        self.assertIsNone(open_position(decision,bar,bar.Index,bar.Index,8000,2,60,False))

    def test_matching_but_stale_daily_tracks_cannot_open(self):
        stale = DAY - pd.Timedelta(days=7)
        result = assess(sample_bar(weighted_date=stale,contract_date=stale),'JM',calendar())
        self.assertEqual(result['grade'], 'C')
        self.assertTrue(result['missing'])

    def test_a_add_needs_stop_cushion_and_does_not_loosen_it(self):
        bar = sample_bar()
        decision = assess(bar, 'JM', calendar())
        pos = open_position(decision, bar, bar.Index, bar.Index, 1_000_000, 10, 60, True)
        pos.stop = 105.
        add_position(pos, bar, bar.Index, 122, 10, 'JM', calendar(), False)
        self.assertIsNone(pos.add)
        pullback = sample_bar(close=123., open=120., low=119., high=124., ma20=119., ma55=116., low3=117.)
        add_position(pos, pullback, bar.Index, 123., 10, 'JM', calendar(), False)
        self.assertIsNotNone(pos.add)
        self.assertGreaterEqual(pos.remaining_points(pos.stop), -1e-10)

    def test_funded_stop_does_not_override_margin_on_add(self):
        bar = sample_bar()
        decision = {**assess(bar,'JM',calendar()), 'risk':0.2, 'stop':104.8}
        pos = open_position(decision, bar, bar.Index, bar.Index, 740, 2, 60, True)
        self.assertEqual(pos.initial_lots, 1)
        # With 1 lot at 105, frozen collateral is 630. A pullback at 106
        # leaves only 170 available, even though the stop already locks in a profit.
        pos.stop = 105.75
        with patch('server.core.keep_simple_replay.assess', return_value={**decision, 'trigger':'拒绝'}):
            add_position(pos, bar, bar.Index, 106., 2, 'JM', calendar(), False)
        self.assertIsNone(pos.add)

    def test_two_lot_plan_caps_b_to_one_lot_and_preserves_cash_risk_limit(self):
        bar = sample_bar(weighted_daily_close=197., weighted_dkx=200., weighted_madkx=202.)
        decision = assess(bar, 'JM', calendar())
        self.assertEqual(decision['grade'], 'B')
        pos = open_position(decision, bar, bar.Index, bar.Index, 10_000, 2, 1, False)
        self.assertEqual(pos.initial_lots, 1)
        self.assertIsNone(open_position(decision, bar, bar.Index, bar.Index, 10_000, 2, 60, False))

    def test_two_same_day_losses_halt_new_entries_through_that_session(self):
        times = pd.DatetimeIndex(['2026-11-06 10:00', '2026-11-06 11:15', '2026-11-06 14:15', '2026-11-06 15:00'])
        hourly = pd.DataFrame([vars(sample_bar(Index=time)) for time in times]).drop(columns='Index').set_axis(times)
        quarters = {time: [(start, 105., 108., low, 105.)]
                    for time, start, low in zip(times, pd.DatetimeIndex(['2026-11-06 09:00', '2026-11-06 10:00',
                                                                          '2026-11-06 11:15', '2026-11-06 14:15']),
                                                  [99., 88., 88., 99.])}
        trades, open_mark, last, _ = replay_tracks(hourly, quarters, 'JM', calendar(), 100_000, 10, 60, False)
        self.assertEqual(len(trades), 2)
        self.assertIsNone(open_mark)
        self.assertEqual(last['reason'], '同交易日两次连损熔断')

    def test_report_fetches_four_separate_tracks_and_exposes_no_unconfirmed_candles(self):
        dates = pd.bdate_range(end=DAY, periods=175)
        parts = [day + pd.Timedelta(minutes=minute) for day in dates[-23:]
                 for minute in [*range(540, 615, 15), *range(630, 690, 15), *range(810, 900, 15)]]

        def fetch(symbol, period, data_source, **kwargs):
            index = dates if period == 'daily' else pd.DatetimeIndex(parts)
            offset = 100 if data_source == 'weighted' else 0
            price = pd.Series(range(len(index)), index=index) * (0.5 if period == 'daily' else 0.1) + 120 + offset
            return pd.DataFrame(dict(Open=price, High=price+3, Low=price-3, Close=price, OpenInterest=100_000, Volume=90_000))

        with patch.object(report, 'fetch_data', side_effect=fetch) as loader:
            result = report.run_keep_simple_v2_backtest('JM0', '2701', '2026-11-04', '2026-11-06', data_provider='gm')
        self.assertEqual([(item.kwargs['symbol'], item.kwargs['period'], item.kwargs['data_source']) for item in loader.call_args_list],
                         [('JM0', 'daily', 'weighted'), ('JM0', '15', 'weighted'), ('JM2701', 'daily', 'main'), ('JM2701', '15', 'main')])
        self.assertEqual(result['kline']['dates'][-4:], [f'2026-11-06 {time}' for time in ('10:00', '11:15', '14:15', '15:00')])
        self.assertGreater(result['weighted_daily_kline']['values'][-1][1], result['daily_kline']['values'][-1][1])
        self.assertEqual((result['params']['initial_cash'], result['params']['planned_lots']), (100_000, 2))
        self.assertIn('未来 48 小时完整宏观日历', result['latest']['missing'])
        json.dumps(result, allow_nan=False)
