"""Engineering fixtures only; no catalogue measurements or discoveries."""

import math
import unittest
from copy import deepcopy

from terramind.question_challenger import MODEL, evaluate


def rows(periods, first=2):
    return [
        {
            "ordinal": ordinal,
            "identity": f"Fixture {chr(ord('a') + ordinal - 1)}",
            "period_days": period,
        }
        for ordinal, period in enumerate(periods, first)
    ]


def three_point_proposal(periods=(2.0, 4.0, 6.0)):
    # Closed-form equally spaced 3-point regression, independent of implementation.
    a, b, c = periods
    slope = (c - a) / 2
    mean = (a + b + c) / 3
    loga, logb, logc = map(math.log, periods)
    logslope = (logc - loga) / 2
    logmean = (loga + logb + logc) / 3
    return {
        "model": MODEL,
        "scope": "engineering fixture",
        "training": rows(periods),
        "hypotheses": [
            {"family": "constant_period", "coefficients": [mean]},
            {"family": "linear_period", "coefficients": [mean - 3 * slope, slope]},
            {"family": "geometric_period", "coefficients": [logmean - 3 * logslope, logslope]},
        ],
    }


class QuestionChallengerTests(unittest.TestCase):
    def test_frozen_candidates_compete_on_disjoint_holdout(self):
        proposal = three_point_proposal()
        holdout = rows((8.0, 10.0), first=5)
        before = deepcopy(proposal)
        report = evaluate(proposal, holdout)
        self.assertEqual(proposal, before)
        self.assertEqual(report["status"], "DESCRIPTIVE_HOLDOUT_EVALUATED")
        self.assertEqual(report["replication"], "NOT_INDEPENDENT_SAME_CATALOGUE")
        self.assertEqual(report["scientific_discovery"], "NOT_ESTABLISHED")
        self.assertEqual((report["training_count"], report["holdout_count"]), (3, 2))
        scored = {item["family"]: item for item in report["hypotheses"]}
        linear = scored["linear_period"]
        self.assertAlmostEqual(linear["rmse_days"], 0.0)
        self.assertAlmostEqual(linear["mae_days"], 0.0)
        self.assertTrue(linear["beats_both_baselines"])
        baselines = {item["family"]: item for item in report["baselines"]}
        self.assertAlmostEqual(baselines["last_training_period"]["rmse_days"], math.sqrt(10))
        self.assertAlmostEqual(baselines["median_training_period"]["mae_days"], 5.0)
        self.assertFalse(scored["constant_period"]["beats_both_baselines"])

    def test_tampered_coefficients_and_missing_models_rejected(self):
        holdout = rows((8.0, 10.0), first=5)
        proposal = three_point_proposal()
        proposal["hypotheses"][1]["coefficients"][1] += 0.01
        with self.assertRaisesRegex(ValueError, "do not reproduce"):
            evaluate(proposal, holdout)
        proposal = three_point_proposal()
        proposal["hypotheses"][1] = deepcopy(proposal["hypotheses"][2])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            evaluate(proposal, holdout)

    def test_leakage_and_invalid_designations_rejected(self):
        proposal = three_point_proposal()
        with self.assertRaisesRegex(ValueError, "Duplicate or overlapping"):
            evaluate(proposal, rows((6.0, 8.0), first=4))
        holdout = rows((8.0, 10.0), first=5)
        holdout[0]["identity"] = "Fixture d"
        with self.assertRaisesRegex(ValueError, "Ordinal must match"):
            evaluate(proposal, holdout)
        holdout = rows((8.0, 10.0), first=5)
        holdout[0]["identity"] = "Other e"
        with self.assertRaisesRegex(ValueError, "single host"):
            evaluate(proposal, holdout)
        with self.assertRaisesRegex(ValueError, "contiguous"):
            evaluate(proposal, rows((8.0, 10.0), first=6))
        holdout = rows((8.0, 10.0), first=5)
        with self.assertRaisesRegex(ValueError, "contiguous"):
            evaluate(proposal, list(reversed(holdout)))

    def test_insufficient_data_explicitly_inconclusive(self):
        report = evaluate(three_point_proposal(), rows((8.0,), first=5))
        self.assertEqual(report["status"], "INCONCLUSIVE_INSUFFICIENT_DATA")
        self.assertEqual(report["hypotheses"], [])
        self.assertEqual(report["baselines"], [])
        report = evaluate(
            {"model": MODEL, "training": rows((2, 4)), "hypotheses": []},
            rows((6, 8), first=4),
        )
        self.assertEqual(report["status"], "INCONCLUSIVE_INSUFFICIENT_DATA")

    def test_nonfinite_nonpositive_data_and_predictions(self):
        proposal = three_point_proposal()
        for invalid in (float("nan"), float("inf"), -1.0, 0.0, True):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                evaluate(proposal, rows((invalid, 10), first=5))
        report = evaluate(three_point_proposal((12.0, 8.0, 4.0)), rows((2.0, 1.0), first=5))
        linear = report["hypotheses"][1]
        self.assertEqual(linear["family"], "linear_period")
        self.assertEqual(linear["status"], "INVALID_PREDICTION")
        self.assertIsNone(linear["rmse_days"])
        self.assertFalse(linear["beats_both_baselines"])

    def test_ties_do_not_beat_baselines(self):
        report = evaluate(three_point_proposal((5.0, 5.0, 5.0)), rows((5.0, 5.0), first=5))
        self.assertTrue(all(not item["beats_both_baselines"] for item in report["hypotheses"]))


if __name__ == "__main__":
    unittest.main()
