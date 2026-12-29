from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from terramind import dream_loop, research_cycle, worlds
from terramind import preclinical_world as lab
from terramind.vault import Vault


class PreclinicalWorldTest(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.v = Vault(self.root / "vault")

    def test_both_reference_cohorts_independent_solves_and_controls(self):
        campaign = worlds.generate(self.v, lab.MODEL, 42)
        summary = worlds.challenge(self.v, campaign)
        m = self.v.verify(summary)
        self.assertEqual(m["counts"], {"SIMULATION_SUPPORTED": 6, "CONTRADICTED_IN_SCOPE": 4})
        profiles = set()
        for ref in m["reports"]:
            r = self.v.verify(ref)
            metrics = r["metrics"]
            profiles.add(metrics["profile"])
            self.assertEqual(r["lane"], "SIMULATION")
            self.assertEqual(metrics["real_subjects"], 0)
            self.assertEqual(metrics["external_validation"], "NOT_VALIDATED_FOR_EITHER_SPECIES")
            self.assertEqual(metrics["control_error"], 0.0)
            self.assertLess(metrics["max_mass_error"], 1e-10)
            self.assertLess(metrics["reference_errors"][-1], 1e-6)
            self.assertEqual(r["trace"]["count"], 5 * 2 * 33)
            self.assertEqual(r["scope"], lab.SCOPE)
        self.assertEqual(profiles, {"ANIMAL_REFERENCE", "HUMAN_REFERENCE"})
        self.assertEqual(worlds.replay(self.v, summary), summary)

    def test_validation_rejects_real_drug_dose_and_weakened_gate(self):
        valid = next(lab.generate(0, "2026-12-29T00:00:00+00:00"))
        for field, value in (("dose_mg", 10), ("compound", "unknown"), ("profile", ["not valid"])):
            w = deepcopy(valid)
            w["parameters"][field] = value
            with self.assertRaises(ValueError):
                worlds.create(self.v, w)
        w = deepcopy(valid)
        w["protocol"]["reference_tolerance"] = 1.0
        with self.assertRaises(ValueError):
            worlds.create(self.v, w)
        w = deepcopy(valid)
        w["parameters"]["clearance"] = float("nan")
        with self.assertRaises(ValueError):
            worlds.create(self.v, w)

    def test_reference_solvers_at_allowed_boundaries(self):
        for a, b, c in ((0.05, 0.05, 0.05), (1.5, 1.5, 1.5), (0.05, 1.5, 0.05), (1.5, 0.05, 1.5)):
            p = {
                "profile": "HUMAN_REFERENCE",
                "transfer": a,
                "return_rate": b,
                "clearance": c,
                "duration": 5.0,
            }
            w = worlds.definition(
                lab.MODEL,
                p,
                deepcopy(lab.PROTOCOL),
                {"kind": "reference_agreement"},
                "2026-12-29T00:00:00+00:00",
            )
            r = self.v.verify(worlds.challenge(self.v, worlds.create(self.v, w)))
            self.assertEqual(r["verdict"], "SIMULATION_SUPPORTED")
            self.assertLess(r["metrics"]["reference_errors"][-1], 1e-6)

    def test_empirical_promotion_cannot_be_forged(self):
        w = next(lab.generate(0, "2026-12-29T00:00:00+00:00"))
        r = self.v.verify(worlds.challenge(self.v, worlds.create(self.v, w)))
        r["verdict"] = "EMPIRICALLY_VALIDATED"
        with self.assertRaises(ValueError):
            self.v.publish_manifest(r)
        r = self.v.verify(worlds.challenge(self.v, worlds.create(self.v, w)))
        r["metrics"]["external_validation"] = "CLINICALLY_VALIDATED"
        with self.assertRaises(ValueError):
            self.v.publish_manifest(r)

    def test_integrated_default_portfolio_and_dream_worker(self):
        plan = self.v.verify(research_cycle.freeze(self.v))
        p = self.v.verify(plan["portfolio"])
        online = self.v.verify(plan["online"])
        self.assertIn(lab.MODEL, p["models"])
        self.assertIn(lab.DOMAIN, online["domains"])
        self.assertEqual(len(online["jobs"]), 2 * len(p["models"]))
        result = dream_loop.advance_model(self.root / "dream", lab.MODEL)
        self.assertEqual(result["action"], "ASSESSED")
        self.assertTrue(
            dream_loop.status(self.root / "dream", [lab.MODEL], verify=True)["verified"]
        )
