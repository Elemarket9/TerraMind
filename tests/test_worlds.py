"""Controlled world-engine tests; evidence lane cannot be escalated."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind.vault import Vault, IntegrityError
from terramind.worlds import definition, create, generate, challenge, replay, capabilities
from terramind import physics_world as p
from terramind.peer import manifest_dependencies, replay_peer

TS = "2026-12-29T09:24:00+00:00"


class WorldTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.v = Vault(Path(self.tmp.name))

    def test_counterfactual_campaign_and_exact_replay(self):
        c = generate(self.v, p.MODEL, 42, TS)
        m = self.v.verify(c)
        self.assertEqual(len(m["worlds"]), 7)
        self.assertEqual(generate(self.v, p.MODEL, 42, TS), c)
        self.assertEqual(set(manifest_dependencies(m)), set(m["worlds"]))
        a = challenge(self.v, c)
        report = self.v.verify(a)
        self.assertEqual(report["counts"], {"SIMULATION_SUPPORTED": 7})
        self.assertEqual(replay_peer(self.v, a), a)
        self.assertEqual(replay(self.v, a), a)
        for ref in report["reports"]:
            r = self.v.verify(ref)
            self.assertEqual(r["lane"], "SIMULATION")
            self.assertEqual(r["evidence_kind"], "MODEL_GENERATED_NOT_OBSERVATION")
            self.assertTrue(all(x["status"] == "PASS" for x in r["checks"]))
            self.assertEqual(r["trace"]["count"], 2049)
        fake = deepcopy(m)
        fake["worlds"].pop()
        missing = self.v.publish_manifest(fake)
        with self.assertRaises(IntegrityError):
            self.v.verify(missing)

    def test_scoped_contradiction_and_unstable_step(self):
        w = definition(
            p.MODEL,
            p.defaults(),
            p.protocol(),
            {"kind": "terminal_position_interval", "lower_m": -100, "upper_m": -99},
            TS,
        )
        a = challenge(self.v, create(self.v, w))
        self.assertEqual(self.v.verify(a)["verdict"], "CONTRADICTED_IN_SCOPE")
        coarse = definition(
            p.MODEL,
            {**p.defaults(), "stiffness_n_per_m": 100},
            {**p.protocol(), "steps": 8},
            {"kind": "trajectory_agreement"},
            TS,
        )
        b = challenge(self.v, create(self.v, coarse))
        self.assertEqual(self.v.verify(b)["verdict"], "INCONCLUSIVE")
        self.assertEqual(replay(self.v, b), b)

    def test_invalid_data_and_false_claim_prevented(self):
        w = definition(p.MODEL, p.defaults(), p.protocol(), {"kind": "trajectory_agreement"}, TS)
        f = deepcopy(w)
        f["lane"] = "EMPIRICAL"
        with self.assertRaises(IntegrityError):
            create(self.v, f)
        f = deepcopy(w)
        f["parameters"]["mass_kg"] = 0
        with self.assertRaises(IntegrityError):
            create(self.v, f)
        f = deepcopy(w)
        f["parameters"]["code"] = "run anything"
        with self.assertRaises(IntegrityError):
            create(self.v, f)
        with self.assertRaises(IntegrityError):
            generate(self.v, "unknown")
        a = challenge(self.v, create(self.v, w))
        r = self.v.manifest(a)
        f = deepcopy(r)
        f["verdict"] = "FORMALLY_ESTABLISHED"
        with self.assertRaises(IntegrityError):
            self.v.publish_manifest(f)
        f = deepcopy(r)
        f["metrics"]["period_s"] = 123.0
        forged = self.v.publish_manifest(f)
        with self.assertRaises(IntegrityError):
            replay(self.v, forged)

    def test_period_ratio_and_refinement(self):
        w = definition(
            p.MODEL,
            {**p.defaults(), "stiffness_n_per_m": 4},
            p.protocol(),
            {"kind": "trajectory_agreement"},
            TS,
        )
        r = self.v.verify(challenge(self.v, create(self.v, w)))
        self.assertAlmostEqual(r["metrics"]["period_s"], 3.141592653589793)
        e = [v["normalized_state_error"] for v in r["metrics"]["refinements"]]
        self.assertGreater(e[0], e[1])
        self.assertGreater(e[1], e[2])

    def test_registry(self):
        self.assertIn(p.MODEL, [x["name"] for x in capabilities()["models"]])


if __name__ == "__main__":
    unittest.main()
