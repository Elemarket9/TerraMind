"""Integration tests for immutable cross-domain research and scoped evidence."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind import math_world, orbit_world, research_portfolio as portfolio, worlds
from terramind.peer import manifest_dependencies, replay_peer
from terramind.vault import IntegrityError, Vault

TS = "2026-12-29T10:00:00+00:00"


class ResearchPortfolioTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Vault(Path(tmp.name))

    def make(self):
        return portfolio.freeze(self.vault, [orbit_world.MODEL, math_world.MODEL], [11], TS)

    def test_checkpoint_resume_and_independent_replay(self):
        plan = self.make()
        self.assertEqual(plan, self.make())
        self.assertEqual(portfolio.status(self.vault, plan)["completed"], 0)
        (partial,) = portfolio.advance(self.vault, plan)
        self.assertEqual(portfolio.status(self.vault, partial)["completed"], 1)
        self.assertFalse(portfolio.status(self.vault, partial)["complete"])
        (complete,) = portfolio.advance(self.vault, partial)
        summary = portfolio.status(self.vault, complete)
        self.assertTrue(summary["complete"])
        self.assertEqual([x["lane"] for x in summary["jobs"]], ["FIRST_PRINCIPLES", "SIMULATION"])
        self.assertEqual(summary["jobs"][1]["verdict_counts"], {"SIMULATION_SUPPORTED": 5})
        self.assertEqual(list(portfolio.advance(self.vault, plan, 2)), [partial, complete])
        self.assertEqual(list(portfolio.advance(self.vault, complete)), [complete])
        self.assertEqual(replay_peer(self.vault, complete), complete)
        self.assertEqual(portfolio.replay(self.vault, partial), partial)
        self.assertEqual(
            set(manifest_dependencies(self.vault.manifest(complete))),
            {plan, *self.vault.manifest(complete)["summaries"]},
        )

    def test_omission_and_reordering_are_detected(self):
        plan = self.make()
        value = deepcopy(self.vault.manifest(plan))
        value["campaigns"].pop()
        with self.assertRaises(IntegrityError):
            self.vault.publish_manifest(value)
        value = deepcopy(self.vault.manifest(plan))
        value["campaigns"].reverse()
        wrong = self.vault.publish_manifest(value)
        with self.assertRaises(IntegrityError):
            self.vault.verify(wrong)
        last = list(portfolio.advance(self.vault, plan, 2))[-1]
        progress = deepcopy(self.vault.manifest(last))
        progress["summaries"].reverse()
        forged = self.vault.publish_manifest(progress)
        with self.assertRaises(IntegrityError):
            portfolio.status(self.vault, forged)

    def test_fabricated_checkpoint_must_not_resume(self):
        plan = self.make()
        (checkpoint,) = portfolio.advance(self.vault, plan)
        progress = self.vault.manifest(checkpoint)
        summary = self.vault.manifest(progress["summaries"][0])
        fake_report = deepcopy(self.vault.manifest(summary["reports"][0]))
        fake_report["scope"] = "Fabricated scope"
        summary["reports"][0] = self.vault.publish_manifest(fake_report)
        progress["summaries"][0] = self.vault.publish_manifest(summary)
        bad = self.vault.publish_manifest(progress)
        # Structural verification cannot certify the computation.
        self.vault.verify(bad)
        with self.assertRaises(IntegrityError):
            list(portfolio.advance(self.vault, bad))

    def test_selection_budget_and_unknown_models_fail_closed(self):
        for models, seeds in [
            ([math_world.MODEL] * 2, [1]),
            (["not-a-registered-model"], [1]),
            ([math_world.MODEL], [True]),
            ([math_world.MODEL], list(range(portfolio.MAX_CAMPAIGNS + 1))),
            ([math_world.MODEL, orbit_world.MODEL], list(range(portfolio.MAX_CAMPAIGNS // 2 + 1))),
        ]:
            with self.subTest(models=models, seeds=seeds), self.assertRaises(IntegrityError):
                portfolio.freeze(self.vault, models, seeds, TS)

    def test_orbital_interval_and_numerical_uncertainty(self):
        w = worlds.definition(
            orbit_world.MODEL,
            {"eccentricity": 0.3},
            orbit_world.protocol(),
            {"kind": "terminal_radius_interval", "lower": 1.4, "upper": 1.5},
            TS,
        )
        r = self.vault.verify(worlds.challenge(self.vault, worlds.create(self.vault, w)))
        self.assertEqual(r["verdict"], "CONTRADICTED_IN_SCOPE")
        self.assertAlmostEqual(r["metrics"]["terminal_radius"], 0.7)
        self.assertLess(r["metrics"]["refinements"][-1]["relative_energy_drift"], 0.0005)
        w = worlds.definition(
            orbit_world.MODEL,
            {"eccentricity": 0.7},
            {**orbit_world.protocol(), "steps": 16},
            {"kind": "trajectory_agreement"},
            TS,
        )
        r = self.vault.verify(worlds.challenge(self.vault, worlds.create(self.vault, w)))
        self.assertEqual(r["verdict"], "INCONCLUSIVE")
        self.assertEqual(r["evidence_kind"], "MODEL_GENERATED_NOT_OBSERVATION")
