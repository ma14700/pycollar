import unittest
from copy import deepcopy

from server.core.keep_simple_v2 import apply_weights, metrics


class KeepSimpleCoolingTests(unittest.TestCase):
    def test_cooling_is_optional_and_b_grade_can_restore_a_weight(self):
        trades = [
            self.trade("A", -1, "2026-08-24"),
            self.trade("B", -1, "2026-08-24"),
            self.trade("A", -1, "2026-08-25"),
            self.trade("A", -1, "2026-08-25"),
            self.trade("B", 2, "2026-08-25"),
            self.trade("A", 1, "2026-08-26"),
        ]
        baseline, cooled = deepcopy(trades), deepcopy(trades)
        disabled = apply_weights(baseline, None)
        enabled = apply_weights(cooled, None, cooling_enabled=True)

        self.assertEqual(disabled["cooling_activations"], 0)
        self.assertEqual(enabled["cooling_activations"], 1)
        self.assertEqual(enabled["cooling_recoveries"], 1)
        self.assertEqual([row["cool_weight"] for row in baseline], [1, 0.4, 1, 1, 0.4, 1])
        self.assertEqual([row["cool_weight"] for row in cooled], [1, 0.4, 1, 0.5, 0.4, 1])
        self.assertEqual(metrics(baseline, None)["equal_r"], metrics(cooled, None)["equal_r"])
        self.assertAlmostEqual(metrics(cooled, None)["weighted_dd_reduction_r"], 0.5)

    def test_same_day_losses_and_open_mark_do_not_activate_cooling(self):
        trades = [self.trade("A", -1, "2026-08-24") for _ in range(3)]
        mark = {**self.trade("A", -1, "2026-08-25"), "reason": "OPEN_MARK"}
        self.assertEqual(apply_weights(trades, mark, cooling_enabled=True)["cooling_activations"], 0)
        self.assertEqual(mark["cool_weight"], 1)

    @staticmethod
    def trade(grade, pnl, session):
        return {"grade": grade, "pnl_r": pnl, "pnl_points": pnl * 10,
                "exit_session_key": session, "reason": "MA20_2_CLOSES"}
