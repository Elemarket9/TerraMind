"""Exact algebra proof and rejection tests, not empirical validation."""

from pathlib import Path
from tempfile import TemporaryDirectory
from fractions import Fraction
import unittest
from copy import deepcopy

from terramind.vault import Vault, IntegrityError
from terramind.worlds import definition, create, generate, challenge, replay
from terramind.peer import replay_peer
from terramind import math_world as m

TS = "2026-12-29T09:31:00+00:00"


class MathWorldTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.v = Vault(Path(self.tmp.name))

    def run_claim(self, left, right, s=None):
        w = definition(
            m.MODEL,
            {"left": left, "right": right},
            s or m.protocol(),
            {"kind": "universal_rational_polynomial_identity"},
            TS,
        )
        return self.v.verify(challenge(self.v, create(self.v, w)))

    def test_campaign_exact_proofs_counterexamples_and_unresolved(self):
        c = generate(self.v, m.MODEL, 42, TS)
        self.assertEqual(len(self.v.verify(c)["worlds"]), 13)
        a = challenge(self.v, c)
        self.assertEqual(
            self.v.verify(a)["counts"],
            {"FORMALLY_ESTABLISHED": 6, "CONTRADICTED_IN_SCOPE": 6, "INCONCLUSIVE": 1},
        )
        self.assertEqual(replay_peer(self.v, a), a)
        for ref in self.v.manifest(a)["reports"]:
            r = self.v.verify(ref)
            self.assertEqual(r["lane"], "FIRST_PRINCIPLES")
            self.assertEqual(r["evidence_kind"], "EXACT_FORMAL_COMPUTATION_NOT_OBSERVATION")
            if r["verdict"] == "FORMALLY_ESTABLISHED":
                self.assertEqual(
                    r["metrics"]["checked_grid_points"], r["metrics"]["required_grid_points"]
                )
            if r["verdict"] == "CONTRADICTED_IN_SCOPE":
                witness = r["metrics"]["counterexample"]
                self.assertNotEqual(witness["left"], witness["right"])

    def test_rational_proof_and_nontrivial_witness(self):
        x = ["var", "x"]
        y = ["var", "y"]
        half = ["const", 1, 2]
        r = self.run_claim(m.add(m.mul(half, x), m.mul(half, x)), x)
        self.assertEqual(r["verdict"], "FORMALLY_ESTABLISHED")
        r = self.run_claim(m.mul(x, y), m.add(x, y))
        self.assertEqual(r["verdict"], "CONTRADICTED_IN_SCOPE")
        w = r["metrics"]["counterexample"]
        self.assertNotEqual((w["x"], w["y"]), (0, 0))
        self.assertNotEqual(Fraction(*w["left"]), Fraction(*w["right"]))

    def test_no_proof_from_incomplete_search_or_excess_complexity(self):
        x = ["var", "x"]
        high = m.power(m.power(x, 8), 8)
        r = self.run_claim(high, high)
        self.assertEqual(r["verdict"], "INCONCLUSIVE")
        r = self.run_claim(x, x, {**m.protocol(), "maximum_grid_points": 1})
        self.assertEqual(r["verdict"], "INCONCLUSIVE")
        # Constants can exhaust rational arithmetic independently of degrees.
        giant = m.power(m.power(m.power(m.const(1000000), 8), 8), 8)
        r = self.run_claim(giant, giant, {**m.protocol(), "coefficient_bit_limit": 64})
        self.assertEqual(r["verdict"], "INCONCLUSIVE")

    def test_unsupported_ast_and_forged_theorem(self):
        x = ["var", "x"]
        with self.assertRaises(IntegrityError):
            self.run_claim(["eval", "arbitrary code"], x)
        with self.assertRaises(IntegrityError):
            self.run_claim(["const", 1, 0], x)
        w = definition(
            m.MODEL,
            {"left": x, "right": m.add(x, m.const(1))},
            m.protocol(),
            {"kind": "universal_rational_polynomial_identity"},
            TS,
        )
        r = self.v.verify(challenge(self.v, create(self.v, w)))
        forged = deepcopy(r)
        forged["verdict"] = "FORMALLY_ESTABLISHED"
        a = self.v.publish_manifest(forged)
        with self.assertRaises(IntegrityError):
            replay(self.v, a)


if __name__ == "__main__":
    unittest.main()
