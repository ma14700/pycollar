import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from server.core import strategy
from server.core.backtest_market import PreparedMarket, prepare_market
from server.core.engine import BacktestEngine


def _synthetic_trend_frame() -> pd.DataFrame:
    """构造带清晰金叉、拉升、回撤破 MA20 与死叉的 60m 测试行情（含 60 根前置下跌预热）。"""
    # 前 60 根保持下跌，使 MA20 < MA55；随后强势拉升触发金叉，中间回调 3 根后继续走高，最后死叉。
    closes = (
        list(np.linspace(120.0, 95.0, 65))
        + list(np.linspace(96.0, 128.0, 22))
        + [124.0, 121.0, 120.0, 126.0, 134.0, 140.0]
        + list(np.linspace(138.0, 102.0, 30))
    )
    index = pd.date_range("2026-01-05 10:00:00", periods=len(closes), freq="1h")
    rows = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i > 0 else c + 0.3
        h = max(o, c) + 1.5
        l = min(o, c) - 1.5
        rows.append({"Open": o, "High": h, "Low": l, "Close": c, "Volume": 1000, "OpenInterest": 5000})
    return pd.DataFrame(rows, index=index)


def _prepared_hourly_fixture(fetch, *, use_quarter_protection=False, **kwargs):
    result = prepare_market(fetch, **kwargs)
    if not use_quarter_protection:
        return result
    quarters = {bar.Index: ((bar.Index, bar.Open, bar.High, bar.Low, bar.Close),)
                for bar in result.bars.itertuples()}
    return PreparedMarket(result.bars, result.warning, quarters)


class FusionBacktestEngineTests(unittest.TestCase):
    def test_all_four_fusion_strategies_exported_and_run_cleanly(self):
        df = _synthetic_trend_frame()
        engine = BacktestEngine()
        names = [
            "FusionS1BEStrategy",
            "FusionS1Strategy",
            "FusionS1WinStrategy",
            "FusionS2Strategy",
        ]
        for name in names:
            self.assertTrue(hasattr(strategy, name), f"strategy 缺少导出类 {name}")
            with patch("server.core.engine.fetch_data", return_value=df.copy()), \
                 patch("server.core.engine.prepare_market", side_effect=_prepared_hourly_fixture):
                res = engine.run(
                    symbol="JM0",
                    period="60",
                    strategy_params={
                        "fast_period": 20,
                        "slow_period": 55,
                        "macd_fast": 12,
                        "macd_slow": 26,
                        "macd_signal": 9,
                        "sl_mult": 1.25,
                        "be_r": 1.0,
                        "max_reentries": 1,
                        "fixed_size": 2,
                    },
                    initial_cash=1_000_000.0,
                    start_date="2026-01-08",
                    end_date="2026-01-12",
                    strategy_name=name,
                    market_type="futures",
                    data_provider="tdx",
                    data_source="weighted",
                )
            self.assertNotIn("error", res, msg=f"{name} 回测报错: {res.get('error')}")
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["strategy_info"]["name"], name)
            self.assertIn("kline_data", res)
            self.assertGreater(res["metrics"]["total_trades"], 0)
            # 验证图表正确附带 MA20 / MA55
            self.assertEqual(res["kline_data"]["ma"].get("strategy_fast_label"), "MA20")
            self.assertEqual(res["kline_data"]["ma"].get("strategy_slow_label"), "MA55")

    def test_stop_triggers_reentry_rejection_branch(self):
        # 金叉开多后立刻大跌扫损，随后冷却并回踩 MA20 站稳触发补票逻辑，覆盖 MACD histo 计算路径。
        closes = (
            list(np.linspace(120.0, 95.0, 62))
            + [102.0, 108.0, 114.0, 118.0, 122.0, 126.0, 100.0, 112.0, 115.0, 118.0, 122.0, 125.0]
        )
        index = pd.date_range("2026-01-05 10:00:00", periods=len(closes), freq="1h")
        rows = []
        for i, c in enumerate(closes):
            o = closes[i - 1] if i > 0 else c + 0.3
            h = max(o, c) + 1.5
            l = min(o, c) - 1.5
            if i == 69:  # 冷却后回踩 MA20 并收阳站上
                o, l, h, c = 111.0, 106.0, 117.0, 116.5
            rows.append({"Open": o, "High": h, "Low": l, "Close": c, "Volume": 1000, "OpenInterest": 5000})
        df = pd.DataFrame(rows, index=index)
        engine = BacktestEngine()
        with patch("server.core.engine.fetch_data", return_value=df), \
             patch("server.core.engine.prepare_market", side_effect=_prepared_hourly_fixture):
            res = engine.run(
                symbol="JM0",
                period="60",
                strategy_params={"fixed_size": 2},
                initial_cash=1_000_000.0,
                start_date="2026-01-07",
                end_date="2026-01-12",
                strategy_name="FusionS1BEStrategy",
                market_type="futures",
                data_provider="tdx",
                data_source="weighted",
            )
        self.assertNotIn("error", res, msg=res.get("error"))
        self.assertEqual(res["status"], "success")

    def test_stop_cancels_delayed_half_exit_and_stays_active_for_an_immediate_half(self):
        df = _synthetic_trend_frame()
        touched_at = "2026-01-09 17:00:00"
        df.loc[pd.Timestamp(touched_at), "Low"] = 100.0
        for delay, expected in ((2, [-2]), (0, [-1, -1])):
            with self.subTest(exit_delay=delay), patch("server.core.engine.fetch_data", return_value=df.copy()):
                result = BacktestEngine().run(
                    "JM0", "60", {"fixed_size": 2, "exit_delay_bars": delay, "print_log": False},
                    start_date="2026-01-08", end_date="2026-01-12", strategy_name="FusionS1Strategy",
                )
                self.assertNotIn("error", result)
                fills = [row for row in result["trades"] if row["date"] == touched_at]
                self.assertEqual([row["size"] for row in fills], expected)
                self.assertEqual(fills[-1]["position"], 0)
                self.assertAlmostEqual(fills[-1]["price"], result["trades"][0]["price"])
                self.assertFalse(any(row["date"] == "2026-01-09 18:00:00" for row in result["trades"]))

    def test_s1_be_can_exit_at_breakeven_inside_the_same_hour_as_trigger(self):
        frame = _synthetic_trend_frame()
        opened_at = pd.Timestamp("2026-01-08 18:00:00")
        opening = frame.loc[opened_at, "Open"]
        frame.loc[opened_at, ["High", "Low"]] = [126, 116]

        def protect(fetch, **kwargs):
            result = _prepared_hourly_fixture(fetch, **kwargs)
            quarters = result.execution_quarters
            quarters[opened_at] = (
                (opened_at, opening, 125, opening, 124),
                (opened_at + pd.Timedelta(minutes=15), 124, 126, 116, 120),
            )
            return result

        with patch("server.core.engine.fetch_data", return_value=frame), \
             patch("server.core.engine.prepare_market", side_effect=protect):
            result = BacktestEngine().run(
                "JM0", "60", {"fixed_size": 2, "print_log": False},
                start_date="2026-01-08", end_date="2026-01-12", strategy_name="FusionS1BEStrategy",
            )
        self.assertNotIn("error", result)
        entry, stop = result["trades"][:2]
        self.assertEqual(stop["date"], "2026-01-08 18:30:00")
        self.assertEqual(stop["price"], entry["price"])
        self.assertEqual(stop["size"], -2)

    def test_odd_lots_rejected_before_fetch_for_partial_exit_strategies(self):
        for name in ("FusionS1Strategy", "FusionS1BEStrategy", "FusionS1WinStrategy"):
            with self.subTest(strategy=name), patch("server.core.engine.fetch_data") as fetch:
                result = BacktestEngine().run("JM0", "60", {"fixed_size": 3}, strategy_name=name)
                self.assertIn("偶数", result.get("error", ""))
                fetch.assert_not_called()
        strategy.FusionS2Strategy.validate_params({"fixed_size": 1})
