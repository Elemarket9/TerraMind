"""Engineering fixtures for the question handoff, not scientific observations."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from terramind import question_discovery as d, question_research as q
from terramind.vault import IntegrityError, Vault, canonical
from test_question_research import fixtures, JSON_HEADERS

QUESTION = "What is the orbital period pattern of Kepler-999?"


def catalogue(periods, letters=None):
    letters = letters or "bcdefgh"[: len(periods)]
    rows = []
    for letter, period in zip(letters, periods):
        row = dict.fromkeys(q.NASA_FIELDS)
        row.update(
            pl_name="Kepler-999 " + letter,
            hostname="Kepler-999",
            pl_refname="Fixture publisher",
            pl_orbper=period,
            pl_orbpererr1=0.01,
            pl_orbpererr2=-0.01,
            pl_orbperlim=0,
        )
        rows.append(row)
    return rows


class QuestionDiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Vault(Path(tmp.name) / "vault")

    def collect(self, question, periods, letters=None, stamp=1000):
        ref = q.freeze(self.vault, question)

        def fetch(spec, timeout):
            if spec["provider"] == q.NASA:
                return canonical(catalogue(periods, letters)), JSON_HEADERS
            return fixtures(spec, timeout)

        # Virtual clock controls only provider pacing for the unit fixture.
        for now in range(stamp, stamp + 20, 3):
            result = q.run(self.vault, ref, timeout=2, fetcher=fetch, clock=lambda: now)
            if result["complete"]:
                break
        self.assertTrue(result["complete"])
        return ref

    def test_real_pipeline_replay_and_no_unsupported_claim(self):
        ref = self.collect(QUESTION, [1, 2, 4, 8, 16, 32, 64])
        address, report = d.investigate(self.vault, ref)
        self.assertEqual(report["state"], "DESCRIPTIVE_HOLDOUT_EVALUATED")
        self.assertEqual(report["scientific_discovery"], "NOT_ESTABLISHED")
        assessment = report["assessment"]
        self.assertEqual((assessment["training_count"], assessment["holdout_count"]), (4, 3))
        self.assertTrue(assessment["hypotheses"][2]["beats_both_baselines"])
        self.assertEqual(assessment["replication"], "NOT_INDEPENDENT_SAME_CATALOGUE")
        self.assertEqual(d.replay(self.vault, address), report)
        # Offline replay does not consult the mutable source checkpoint.
        (self.vault.root / "question-research.sqlite3").unlink()
        self.assertEqual(d.replay(self.vault, address), report)

    def test_holdout_changes_never_change_fitted_coefficients(self):
        # DREAM receives only the selected training rows; it cannot see or fit
        # the held-out periods even when they change radically.
        a = self.collect(QUESTION, [1, 2, 4, 8, 16, 32, 64])
        _, one = d.investigate(self.vault, a)
        self.assertIsNotNone(one["dream"])
        # Construct a separately timestamped question so the archive cannot
        # simply refer to the first immutable plan.
        b = self.collect(QUESTION + " ", [1, 2, 4, 8, 1000, 5, 8], stamp=2000)
        _, two = d.investigate(self.vault, b)
        p1, p2 = [json.loads(self.vault.get(r["dream"])) for r in (one, two)]
        self.assertEqual(p1["hypotheses"], p2["hypotheses"])
        self.assertNotEqual(one["assessment"], two["assessment"])

    def test_lookup_alone_never_launches_registered_test(self):
        ref = self.collect("What is Kepler-999?", [1, 2, 4, 8, 16])
        _, report = d.investigate(self.vault, ref)
        self.assertEqual(report["reason"], "NO_REGISTERED_CLAIM_TEST")
        self.assertIsNone(report["dream"])

    def test_gapped_or_insufficient_designations_rejected(self):
        for periods, letters, reason in (
            ([1, 2, 4, 8], "bcde", "INSUFFICIENT_CATALOGUE_DESIGN_RESOLUTION"),
            ([1, 2, 4, 8, 16], "bcdfg", "NONCONTIGUOUS_OR_DUPLICATE_DESIGNATIONS"),
        ):
            ref = self.collect(QUESTION + " " * len(periods), periods, letters, stamp=2000)
            _, report = d.investigate(self.vault, ref)
            self.assertEqual(report["reason"], reason)
            self.assertIsNone(report["assessment"])

    def test_multi_host_request_cannot_silently_select_one_host(self):
        ref = q.freeze(self.vault, "Compare orbital period patterns of Kepler-999 and TRAPPIST-1")
        plan = q.load_plan(self.vault, ref)
        self.assertEqual(sum(j["provider"] == q.NASA for j in plan["jobs"]), 2)
        # The first host might return before the other one. Even a valid
        # receipt cannot make a two-host question eligible for this screen.
        one = self.collect(QUESTION, [1, 2, 4, 8, 16])
        snap = json.loads(self.vault.get(d.snapshot(self.vault, one)))
        _, evidence = d._load_sources(self.vault, snap)
        design, reason = d._design(plan, evidence, "fixture")
        self.assertIsNone(design)
        self.assertEqual(reason, "INSUFFICIENT_OR_AMBIGUOUS_HOST_EVIDENCE")

    def test_extreme_finite_period_explicitly_inconclusive(self):
        ref = self.collect(QUESTION, [1, 2, 1e308, 8, 16])
        _, report = d.investigate(self.vault, ref)
        self.assertEqual(report["reason"], "INCONCLUSIVE_NUMERIC_SCALE")
        self.assertIsNone(report["dream"])

    def test_tampered_report_or_foreign_receipt_rejected(self):
        ref = self.collect(QUESTION, [1, 2, 4, 8, 16])
        address, report = d.investigate(self.vault, ref)
        corrupted = dict(report, scientific_discovery="ESTABLISHED")
        with self.assertRaises(IntegrityError):
            d.replay(self.vault, self.vault.put(canonical(corrupted)))
        self.assertEqual(d.replay(self.vault, address), report)
        second = self.collect("What is Kepler-999?", [1, 2, 4], stamp=2000)
        snap = json.loads(self.vault.get(report["evidence_snapshot"]))
        snap["question"] = second
        with self.assertRaises(IntegrityError):
            d._load_sources(self.vault, snap)

    def test_follow_has_no_fixed_iteration_cap_and_sleeps(self):
        pending = {"complete": False, "jobs": [{"state": "PENDING", "retry_not_before_unix": 100}]}
        settled = {"complete": True, "jobs": []}
        sleeps = []
        with (
            patch.object(q, "run", side_effect=[pending] * 12 + [settled]),
            patch.object(d, "investigate", return_value=("receipt", {})),
        ):
            results = list(
                d.run(self.vault, "plan", follow=True, sleeper=sleeps.append, clock=lambda: 0)
            )
        self.assertEqual(len(results), 13)
        self.assertEqual(sleeps, [30] * 12)


if __name__ == "__main__":
    unittest.main()
