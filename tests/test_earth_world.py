"""Counterfactual Earth model tests, not climate observation verification."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind.vault import Vault, IntegrityError
from terramind.worlds import create, definition, generate, challenge, replay
from terramind.peer import replay_peer
from terramind import earth_world as earth

TS = "2026-12-29T09:28:00+00:00"


class EarthWorldTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.v = Vault(Path(self.tmp.name))

    def run_world(self, p=None, s=None, c=None):
        m = definition(
            earth.MODEL,
            p or earth.defaults(),
            s or earth.protocol(),
            c or {"kind": "trajectory_agreement"},
            TS,
        )
        return self.v.verify(challenge(self.v, create(self.v, m)))

    def test_campaign_reference_and_counterfactuals(self):
        c = generate(self.v, earth.MODEL, 91, TS)
        m = self.v.verify(c)
        self.assertEqual(len(m["worlds"]), 9)
        a = challenge(self.v, c)
        result = self.v.verify(a)
        self.assertEqual(result["counts"], {"SIMULATION_SUPPORTED": 9})
        self.assertEqual(replay_peer(self.v, a), a)
        for r in result["reports"]:
            report = self.v.verify(r)
            self.assertEqual(report["lane"], "SIMULATION")
            self.assertEqual(report["evidence_kind"], "MODEL_GENERATED_NOT_OBSERVATION")
            self.assertTrue(all(x["status"] == "PASS" for x in report["checks"]))
            if self.v.manifest(report["world"])["parent"]:
                self.assertIn("delta_anomaly_k", report["metrics"]["reference"])

    def test_linear_limiting_cases_and_energy(self):
        a = self.run_world()
        b = self.run_world({**earth.defaults(), "forcing_w_m2": 4.0})
        self.assertAlmostEqual(
            b["metrics"]["terminal_anomaly_k"], 2 * a["metrics"]["terminal_anomaly_k"]
        )
        z = self.run_world({**earth.defaults(), "forcing_w_m2": 0.0})
        self.assertEqual(z["metrics"]["terminal_anomaly_k"], 0.0)
        self.assertLess(a["metrics"]["rk4_energy_residual"], earth.protocol()["balance_tolerance"])
        self.assertGreater(
            a["metrics"]["refinements"][0]["normalized_analytic_error"],
            a["metrics"]["refinements"][-1]["normalized_analytic_error"],
        )

    def test_scoped_contradiction_and_unsupported_actual_claim(self):
        bad = self.run_world(
            c={"kind": "terminal_anomaly_interval", "lower_k": 15.0, "upper_k": 16.0}
        )
        self.assertEqual(bad["verdict"], "CONTRADICTED_IN_SCOPE")
        coarse = self.run_world(
            s={**earth.protocol(), "steps": 8, "horizon_days": 36500.0},
            p={**earth.defaults(), "heat_capacity_j_m2_k": 1e7, "feedback_w_m2_k": 10.0},
        )
        self.assertEqual(coarse["verdict"], "INCONCLUSIVE")
        with self.assertRaises(IntegrityError):
            definition(
                earth.MODEL,
                earth.defaults(),
                earth.protocol(),
                {"kind": "real_climate_prediction"},
                TS,
            )


if __name__ == "__main__":
    unittest.main()
