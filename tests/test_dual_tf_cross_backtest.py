"""Unit and API tests for configurable 60m+15m cross statistics & backtest."""
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from fastapi import HTTPException

from server.main import DualTfCrossBacktestRequest, dual_tf_cross_backtest
from core import dual_tf_cross_backtest as engine
from core.bar_clock import trading_days


def _synthetic_weighted_frames():
    """Create deterministic synthetic daily + 15m frames spanning 2025-10 ~ 2026-03."""
    days = pd.bdate_range("2025-10-01", "2026-03-31")
    times = []
    for d in days:
        for h, m in [
            (9, 0), (9, 15), (9, 30), (9, 45),
            (10, 0), (10, 30), (10, 45), (11, 0),
            (11, 15), (13, 30), (13, 45), (14, 0),
            (14, 15), (14, 30), (14, 45),
        ]:
            times.append(d + pd.Timedelta(hours=h, minutes=m))
    idx = pd.DatetimeIndex(times, name="timestamp")
    n = len(idx)
    x = np.linspace(0, 12 * np.pi, n)
    close = 1200.0 + 120.0 * np.sin(x) + 35.0 * np.sin(6 * x) + 0.05 * np.arange(n)
    q15 = pd.DataFrame({
        "open": close - 1.0,
        "high": close + 4.0,
        "low": close - 4.0,
        "close": close,
        "close_oi": np.full(n, 500000.0),
    }, index=idx)

    daily = pd.DataFrame({
        "open": 1200.0,
        "high": 1350.0,
        "low": 1050.0,
        "close": 1250.0,
        "close_oi": 500000.0,
    }, index=pd.DatetimeIndex(days, name="timestamp"))
    return daily, q15


class DualTfCrossBacktestTests(unittest.TestCase):
    def test_counts_and_benchmarks(self):
        daily, q15 = _synthetic_weighted_frames()
        with patch.object(engine, "_load_weighted_15m", return_value=(daily, q15)):
            res = engine.run_dual_tf_cross_backtest(
                symbol="JM0",
                start_date="2026-01-01",
                end_date="2026-03-31",
                data_provider="tdx",
                fast_ma=10,
                slow_ma=30,
                trend_ma=60,
                exit_mode="swing_60m",
                initial_cash=50000.0,
                lots=1,
                stop_loss_pts=10.0,
            )
        self.assertEqual(res["symbol"], "JM99")
        self.assertEqual(res["multiplier"], 60.0)
        cc = res["cross_counts"]
        self.assertEqual(cc["h60_total"], cc["h60_golden_cross"] + cc["h60_death_cross"])
        self.assertEqual(cc["m15_total"], cc["m15_golden_cross"] + cc["m15_death_cross"])
        self.assertGreater(cc["h60_total"], 0)
        self.assertGreater(cc["m15_total"], cc["h60_total"])
        self.assertEqual(len(res["benchmarks"]), 4)
        self.assertEqual(len(res["monthly_crosses"]), 3)
        self.assertEqual(len(res["kline_60m"]["dates"]), res["data_info"]["h60_bars"])
        self.assertIsNone(res["cross_events"][-1]["swing_pts"])
        chart = res["kline_15m"]
        self.assertEqual(len(chart["dates"]), res["data_info"]["m15_bars"])
        self.assertEqual(len(chart["dates"]), len(chart["ma_slow"]))
        self.assertEqual(chart["dates"][0], "2026-01-01 09:15")
        self.assertEqual(chart["dates"][-1], res["data_info"]["last_bar"])
        for trade in res["trades"]:
            self.assertEqual(chart["dates"][trade["entry_m15_idx"]], trade["entry_time"])
            self.assertEqual(chart["values"][trade["entry_m15_idx"]][1], trade["entry_price"])

    def test_validation_and_api_endpoint(self):
        with self.assertRaisesRegex(ValueError, "快均线"):
            engine.run_dual_tf_cross_backtest(symbol="JM0", fast_ma=60, slow_ma=55)

        with self.assertRaises(HTTPException) as ctx:
            dual_tf_cross_backtest(DualTfCrossBacktestRequest(symbol="IF0"))
        self.assertEqual(ctx.exception.status_code, 400)

        daily, q15 = _synthetic_weighted_frames()
        with patch.object(engine, "_load_weighted_15m", return_value=(daily, q15)) as load:
            body = dual_tf_cross_backtest(
                DualTfCrossBacktestRequest(
                    symbol="JM0",
                    start_date="2026-01-01",
                    end_date="2026-03-31",
                    exit_mode="intraday",
                    auto_size=True,
                    risk_pct=1.2,
                    stop_loss_pts=10.0,
                )
            )
        self.assertEqual(load.call_args.args[3:], (pd.Timestamp("2026-01-01"), pd.Timestamp("2026-03-31")))
        self.assertEqual(body["summary"]["key"], "intraday")
        self.assertTrue(body["params"]["auto_size"])

    def test_missing_full_session_is_not_silently_excluded(self):
        daily, quarter = _synthetic_weighted_frames()
        quarter = quarter[quarter.index.normalize() != pd.Timestamp("2026-01-06")]
        with patch.object(engine, "_load_weighted_15m", return_value=(daily, quarter)):
            with self.assertRaisesRegex(ValueError, "缺少日盘 60m 行情 2026-01-06"):
                engine.run_dual_tf_cross_backtest(start_date="2026-01-05", end_date="2026-01-07")

    def test_rejects_truncated_warmup(self):
        daily, quarter = _synthetic_weighted_frames()
        with patch.object(engine, "_load_weighted_15m", return_value=(daily, quarter.loc["2026-01-05":])):
            with self.assertRaisesRegex(ValueError, "预热不足"):
                engine.run_dual_tf_cross_backtest(start_date="2026-01-05", end_date="2026-01-07")

    def test_missing_night_close_is_rejected_when_session_has_ended(self):
        daily, quarter = _synthetic_weighted_frames()
        night = quarter.iloc[:4].copy()
        night.index = pd.date_range("2026-01-05 21:00", periods=4, freq="15min")
        with patch.object(engine, "_load_weighted_15m", return_value=(daily, pd.concat([quarter, night]))):
            with self.assertRaisesRegex(ValueError, "缺少夜盘收盘行情 2026-01-06 02:30"):
                engine.run_dual_tf_cross_backtest(symbol="AG0", start_date="2026-01-05", end_date="2026-01-07")

    def test_no_duplicate_cross_on_tie_and_no_future_hour(self):
        close = [10, 11, 10, 12, 9]
        hourly = pd.DataFrame(
            {"close": close, "high": close, "low": close},
            index=pd.date_range("2026-01-05 10:00", periods=len(close), freq="h"),
        )
        indicators = engine._add_indicators(hourly, 1, 2, 3)
        self.assertEqual(indicators["trend_side"].tolist(), [0, 1, -1, 1, -1])
        tied = hourly.copy()
        tied["close"] = [10, 11, 11, 12, 9]
        tied = engine._add_indicators(tied, 1, 2, 3)
        self.assertEqual(tied["trend_side"].tolist(), [0, 1, 1, 1, -1])
        self.assertEqual(tied["golden_cross"].sum(), 0)
        self.assertEqual(tied["death_cross"].sum(), 1)
        side, smooth = engine._align_trend(
            indicators.iloc[1:], pd.to_datetime(["2026-01-05 10:45", "2026-01-05 11:00"])
        )
        self.assertEqual(side.tolist(), [0, 1])
        self.assertFalse(smooth[0])

    @staticmethod
    def _simulate(rows, *, product="JM", last_hour=None, **overrides):
        frame = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "golden_cross"])
        frame.index = pd.to_datetime(frame.pop("time"))
        frame["avg20_rng"] = 10
        frame["ma_fast"] = frame.close
        frame["ma_slow"] = 90
        frame["h60_side"] = 1
        frame["death_cross"] = False
        frame["trade_day"] = trading_days(frame.index, pd.to_datetime(["2026-01-09", "2026-01-12"]))
        params = dict(
            product=product, exit_mode="intraday", multiplier=60, initial_cash=50_000, lots=1, auto_size=False,
            risk_pct=1.2, stop_loss_pts=10, be_r=0, rr_target=2.5, require_60m_macd=False, require_15m_macd=False,
            include_pullback=False, max_dist_ma20_mult=1.5, cooldown_bars=0, max_entries_per_day=2,
            daily_loss_limit_pct=3, avoid_tail_minutes=False,
        )
        hours = frame.index + engine.QUARTER
        if last_hour is not None:
            hours = hours[hours <= pd.Timestamp(last_hour)]
        return engine._simulate_closed_loop(frame, hours, **(params | overrides))

    def test_long_night_closes_at_actual_session_end_and_blocks_final_entry(self):
        summary, trades, _, _ = self._simulate([
            ("2026-01-09 22:30", 100, 102, 98, 100, True),
            ("2026-01-09 22:45", 100, 102, 98, 100, False),
            ("2026-01-10 02:15", 101, 104, 98, 103, False),
        ], product="AG")
        self.assertEqual(summary["open_lots"], 0)
        self.assertEqual(trades[0]["entry_time"], "2026-01-09 22:45")
        self.assertEqual((trades[0]["exit_time"], trades[0]["reason"]), ("2026-01-10 02:30", "EOD_FLAT"))
        for timestamp, avoid_tail in [("02:15", False), ("02:00", True)]:
            summary, trades, _, _ = self._simulate([
                (f"2026-01-10 {timestamp}", 100, 102, 98, 100, True),
            ], product="AG", avoid_tail_minutes=avoid_tail)
            self.assertEqual((summary["open_lots"], trades), (0, []))

    def test_gap_fill_and_daily_limits_use_exchange_trading_day(self):
        rows = [
            ("2026-01-09 21:00", 100, 102, 98, 100, True),
            ("2026-01-09 21:15", 80, 105, 78, 100, False),
            ("2026-01-12 09:00", 100, 102, 98, 100, True),
            ("2026-01-12 09:15", 100, 106, 98, 104, False),
        ]
        for limits in [{"max_entries_per_day": 1}, {"daily_loss_limit_pct": 2}]:
            with self.subTest(limits=limits):
                summary, trades, _, _ = self._simulate(rows, **limits)
                self.assertEqual((len(trades), summary["open_lots"]), (1, 0))
                self.assertEqual(trades[0]["exit_price"], 80)
                self.assertEqual(trades[0]["pnl_rmb"], -1200)
                self.assertEqual(trades[0]["reason"], "SL")

    def test_breakeven_also_fills_at_open_when_gap_crosses_it(self):
        summary, trades, _, _ = self._simulate([
            ("2026-01-09 21:00", 101, 103, 98, 100, True),
            ("2026-01-09 21:15", 100, 112, 96, 104, False),
            ("2026-01-09 21:30", 96, 101, 95, 100, False),
        ], be_r=1)
        self.assertEqual(summary["losses"], 1)
        self.assertEqual((trades[0]["reason"], trades[0]["exit_price"]), ("BE_GAP", 96))

    def test_trade_after_last_completed_hour_has_no_false_marker(self):
        _, trades, _, _ = self._simulate([
            ("2026-01-09 21:45", 100, 102, 98, 100, True),
            ("2026-01-09 22:00", 80, 105, 78, 100, False),
        ], last_hour="2026-01-09 22:00")
        self.assertEqual(trades[0]["entry_h60_idx"], 0)
        self.assertIsNone(trades[0]["exit_h60_idx"])
        self.assertEqual(trades[0]["entry_m15_idx"], 0)
        self.assertEqual(trades[0]["exit_m15_idx"], 1)
        self.assertEqual(trades[0]["entry_time"], trades[0]["exit_time"])

    def test_open_position_exposes_its_entry_without_creating_a_closed_trade(self):
        summary, trades, _, open_trade = self._simulate([
            ("2026-01-09 21:45", 100, 102, 98, 100, True),
            ("2026-01-09 22:00", 100, 105, 98, 102, False),
        ], last_hour="2026-01-09 22:00")
        self.assertEqual(trades, [])
        self.assertEqual(summary["open_unrealized_rmb"], 120)
        self.assertEqual(open_trade["entry_m15_idx"], 0)
        self.assertEqual(open_trade["entry_h60_idx"], 0)
        self.assertEqual(open_trade["reason"], "OPEN")
        self.assertNotIn("exit_time", open_trade)


if __name__ == "__main__":
    unittest.main()
