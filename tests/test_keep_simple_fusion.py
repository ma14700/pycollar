import unittest
from unittest.mock import patch

import pandas as pd

from server.core.keep_simple_fusion import FUSION_MODES, fusion_metrics, replay_fusion


def _make_hourly(rows: list[dict]) -> pd.DataFrame:
    """构造用于状态机验证的最小 60m 行情序列。"""
    index = pd.date_range("2026-06-01 10:00:00", periods=len(rows), freq="1h")
    defaults = {
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.0,
        "ma20": 100.0,
        "ma55": 100.0,
        "dif": 0.5,
        "dea": 0.2,
        "hist": 0.6,
        "avg20_rng": 2.0,
        "low3": 98.0,
        "high3": 102.0,
        "dead_water": False,
        "daily_date": pd.Timestamp("2026-06-01"),
        "trade_day": pd.Timestamp("2026-06-01"),
    }
    records = [{**defaults, **r} for r in rows]
    return pd.DataFrame(records, index=index)


def _quarter_paths(hourly):
    return {bar.Index: ((bar.Index - pd.Timedelta(minutes=15), bar.open, bar.high, bar.low, bar.close),)
            for bar in hourly.itertuples()}


class KeepSimpleFusionTests(unittest.TestCase):
    def test_s1_be_starts_break_count_after_breakeven(self):
        hourly = _make_hourly([
            {"ma20": 99.0},
            {"ma20": 101.0, "open": 101.0, "high": 103.0, "low": 100.0, "close": 102.0, "low3": 101.0},
            {"ma20": 104.5, "open": 103.0, "high": 104.0, "low": 102.5, "close": 103.5},
            {"ma20": 104.5, "open": 103.5, "high": 104.0, "low": 103.0, "close": 103.5},
            {"ma20": 104.5, "open": 103.5, "high": 105.0, "low": 103.0, "close": 104.0},
            {"ma20": 104.5, "open": 104.0, "high": 104.0, "low": 103.0, "close": 103.5},
        ])
        quarters = _quarter_paths(hourly)
        for length in (4, 5):
            _, mark, _ = replay_fusion(hourly.iloc[:length], "s1-be", execution_quarters=quarters)
            self.assertEqual(mark["half_exit_lots"], 0)
        _, mark, _ = replay_fusion(hourly, "s1-be", execution_quarters=quarters)
        self.assertEqual(mark["be_time"], hourly.index[4])
        self.assertEqual(mark["half_cut_time"], hourly.index[5])
        self.assertEqual((mark["entry_lots"], mark["half_exit_lots"], mark["remaining_lots"]), (2, 1, 1))

    def test_s1_be_uses_subbar_order_and_prioritizes_effective_stop_when_ambiguous(self):
        hourly = _make_hourly([
            {"ma20": 99.0},
            {"ma20": 101.0, "open": 101.0, "high": 103.0, "low": 100.0, "close": 102.0, "low3": 101.0},
            {"ma20": 101.2, "open": 103.0, "high": 105.0, "low": 102.0, "close": 103.0},
        ])
        end = hourly.index[-1]
        quarters = _quarter_paths(hourly)
        quarters[end] = (
            (end - pd.Timedelta(minutes=30), 103.0, 105.0, 102.5, 104.0),
            (end - pd.Timedelta(minutes=15), 104.0, 104.0, 102.0, 103.0),
        )
        closed, mark, _ = replay_fusion(hourly, "s1-be", execution_quarters=quarters)
        self.assertIsNone(mark)
        self.assertEqual((closed[0]["be_time"], closed[0]["exit_time"], closed[0]["exit"]),
                         (end - pd.Timedelta(minutes=15), end, 102.0))
        quarters[end] = ((end - pd.Timedelta(minutes=15), 103.0, 105.0, 99.0, 103.0),)
        closed, _, _ = replay_fusion(hourly, "s1-be", execution_quarters=quarters)
        self.assertIsNone(closed[0]["be_time"])
        self.assertEqual(closed[0]["exit"], 99.5)

    def test_s1_be_requires_stop_before_reentry(self):
        hourly = _make_hourly([
            {"ma20": 99.0},
            {"ma20": 101.0, "dead_water": True, "close": 102.0},
            {"ma20": 101.5, "open": 102.0, "high": 104.0, "low": 101.3, "close": 103.0},
        ])
        _, original_mark, _ = replay_fusion(hourly)
        closed, mark, _ = replay_fusion(hourly, "s1-be", execution_quarters=_quarter_paths(hourly))
        self.assertEqual(original_mark["trigger"], "reentry_rej")
        self.assertIsNone(mark)
        self.assertEqual(closed, [])
        with self.assertRaisesRegex(ValueError, "15 分钟"):
            replay_fusion(hourly, "s1-be")

    def test_dead_water_blocks_cross_entry(self):
        hourly = _make_hourly([
            {"ma20": 99.0, "ma55": 100.0},
            {"ma20": 101.0, "ma55": 100.0, "dead_water": True, "close": 102.0},
            {"ma20": 101.5, "ma55": 100.0, "dead_water": False, "open": 102.8, "high": 103.5, "low": 102.7, "close": 103.0},
        ])
        closed, open_mark, _ = replay_fusion(hourly, mode="s1")
        self.assertEqual(closed, [])
        self.assertIsNone(open_mark)

    def test_stop_then_reentry_rejection_limited_to_once_per_cross_cycle(self):
        # bar 1 金叉入多 -> bar 2 扫损 -> bar 3 冷却阻塞 -> bar 4 回踩拒绝补票 1 次 -> bar 5 再扫损 -> bar 7 不应补票第 2 次
        hourly = _make_hourly([
            {"ma20": 99.0, "ma55": 100.0, "close": 100.0},
            {"ma20": 101.0, "ma55": 100.0, "open": 100.0, "high": 103.0, "low": 99.5, "close": 102.0, "low3": 99.5, "avg20_rng": 2.0},
            {"ma20": 101.2, "ma55": 100.0, "open": 102.0, "high": 102.2, "low": 97.0, "close": 101.5},  # 跌破止损 99.0
            {"ma20": 101.5, "ma55": 100.0, "open": 101.5, "high": 103.0, "low": 101.0, "close": 102.5},  # 止损后冷却跳过
            {"ma20": 102.0, "ma55": 100.0, "open": 101.8, "high": 103.5, "low": 101.5, "close": 103.0, "low3": 101.0, "avg20_rng": 2.0},  # 首次补票
            {"ma20": 102.2, "ma55": 100.0, "open": 102.5, "high": 102.8, "low": 99.0, "close": 102.0},  # 再扫损 (SL=100.5)
            {"ma20": 102.3, "ma55": 100.0, "open": 101.8, "high": 103.0, "low": 101.5, "close": 102.8},  # 冷却
            {"ma20": 102.4, "ma55": 100.0, "open": 102.0, "high": 104.0, "low": 101.8, "close": 103.2, "low3": 101.5, "avg20_rng": 2.0},  # 超次不再补票
        ])
        closed, open_mark, _ = replay_fusion(hourly, mode="s1")
        self.assertIsNone(open_mark)
        self.assertEqual([t["trigger"] for t in closed], ["cross", "reentry_rej"])
        self.assertEqual([t["reason"] for t in closed], ["STOP", "STOP"])

    def test_risk_cap_checks_original_stop_and_skips_only_high_risk_entry(self):
        hourly = _make_hourly([
            {"ma20": 99.0},
            {"ma20": 101.0, "close": 102.0, "high": 103.0, "low3": 95.0},
            {"ma20": 101.5, "open": 102.0, "close": 103.0, "high": 103.5, "low": 101.0, "low3": 101.0},
        ])
        mode = {**FUSION_MODES["s1"], "max_entry_risk_points": 3.0}
        with patch.dict(FUSION_MODES, {"risk_test": mode}):
            closed, mark, _ = replay_fusion(hourly, mode="risk_test", entry_lots=2)
        self.assertEqual(closed, [])
        self.assertEqual(mark["trigger"], "reentry_rej")
        self.assertEqual(mark["entry"], 103.0)
        self.assertEqual(mark["initial_sl"], 100.5)

    def test_s1_cuts_half_on_two_ma20_closes_and_reverses_on_cross(self):
        # bar 1 金叉入多(102, SL=99.5, R=2.5) -> bar 2 推保本(high=105 >= +1R)
        # -> bar 3,4 连续破 MA20(105) 在 104 先平半仓 -> bar 5 死叉在 103 全平剩半仓并反手开空
        hourly = _make_hourly([
            {"ma20": 99.0, "ma55": 100.0, "close": 100.0},
            {"ma20": 101.0, "ma55": 100.0, "open": 100.0, "high": 102.5, "low": 99.5, "close": 102.0, "low3": 100.0, "avg20_rng": 2.0},
            {"ma20": 103.0, "ma55": 100.0, "open": 102.0, "high": 105.0, "low": 102.0, "close": 104.0},
            {"ma20": 105.0, "ma55": 100.0, "open": 104.5, "high": 104.8, "low": 103.5, "close": 104.0},
            {"ma20": 105.0, "ma55": 100.0, "open": 104.2, "high": 104.5, "low": 103.2, "close": 104.0},
            {"ma20": 99.0,  "ma55": 100.0, "open": 103.8, "high": 104.0, "low": 102.5, "close": 103.0, "high3": 104.5, "avg20_rng": 2.0},
        ])
        s1_closed, s1_open, _ = replay_fusion(hourly, mode="s1")
        s2_closed, s2_open, _ = replay_fusion(hourly, mode="s2")

        # S1: 首单 0.5*(104-102) + 0.5*(103-102) = +1.5 点，且在 bar 5 反手空单留存
        self.assertEqual(len(s1_closed), 1)
        self.assertEqual(s1_closed[0]["reason"], "REV_CROSS")
        self.assertTrue(s1_closed[0]["half_cut_done"])
        self.assertAlmostEqual(s1_closed[0]["pnl_points"], 1.5)
        self.assertIsNotNone(s1_open)
        self.assertEqual(s1_open["direction"], -1)
        self.assertEqual(s1_open["trigger"], "cross")

        integer_closed, integer_open, trace = replay_fusion(hourly, mode="s1", entry_lots=2)
        trade = integer_closed[0]
        self.assertEqual((trade["entry_lots"], trade["half_exit_lots"], trade["final_exit_lots"]), (2, 1, 1))
        self.assertEqual(trade["half_cut_price"], 104)
        self.assertEqual(integer_open["remaining_lots"], 2)
        self.assertEqual(integer_open["final_exit_lots"], 0)
        self.assertAlmostEqual(fusion_metrics(integer_closed, integer_open, trace, multiplier=2 * 60)["net_rmb"], 180)
        with self.assertRaisesRegex(ValueError, "偶数手"):
            replay_fusion(hourly, mode="s1", entry_lots=1)

        # S2: 首单全仓拿到死叉 = 1.0*(103-102) = +1.0 点
        self.assertFalse(s2_closed[0]["half_cut_done"])
        self.assertAlmostEqual(s2_closed[0]["pnl_points"], 1.0)
        self.assertEqual(s2_open["direction"], -1)

    def test_1r_breakeven_and_intraday_drawdown_tracking(self):
        # bar 1 入多(102, SL=99.5, R=2.5) -> bar 2 冲 105(+1.2R 锁保本 102) -> bar 3 最低刺到 100 触发保本平(pnl=0)，
        # 在平仓前 bar 2 收在 104 产生 +2 点浮盈峰值，bar 3 触发止损最多跌到 stop=102，回撤 = 2.0 点。
        hourly = _make_hourly([
            {"ma20": 99.0, "ma55": 100.0, "close": 100.0},
            {"ma20": 101.0, "ma55": 100.0, "open": 100.0, "high": 102.5, "low": 99.5, "close": 102.0, "low3": 100.0, "avg20_rng": 2.0},
            {"ma20": 102.0, "ma55": 100.0, "open": 102.0, "high": 105.0, "low": 102.0, "close": 104.0},
            {"ma20": 102.5, "ma55": 100.0, "open": 104.0, "high": 104.0, "low": 100.0, "close": 103.0},
        ])
        closed, open_mark, trace = replay_fusion(hourly, mode="s1")
        stats = fusion_metrics(closed, open_mark, trace, multiplier=60.0)
        self.assertIsNone(open_mark)
        self.assertEqual(closed[0]["reason"], "STOP")
        self.assertAlmostEqual(closed[0]["pnl_points"], 0.0)
        self.assertAlmostEqual(stats["intraday_max_dd_points"], 2.0)
        self.assertAlmostEqual(stats["intraday_max_dd_rmb"], 120.0)
