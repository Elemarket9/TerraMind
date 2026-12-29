from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind import cs_two_sat as cs
from terramind.vault import Vault, IntegrityError
from terramind.worlds import generate, challenge, replay, definition, create
from terramind.peer import replay_peer

TS = "2026-12-29T10:08:00+00:00"


class TwoSatTests(unittest.TestCase):
    def test_small_exact_calibration_and_negative_controls(self):
        for family, expected in (("canonical_two", 2052), ("canonical_three", 1798)):
            seen = 0
            for f in cs.cases(family, 47):
                cert, work = cs.solve(f)
                self.assertTrue(cs.verify_certificate(f, cert))
                self.assertEqual(cert["kind"] == "SAT", cs.truth_table(f))
                self.assertTrue(cs.graph_work_valid(f, work, "scc"))
                seen += 1
            self.assertEqual(seen, expected)
        for alg in cs.ALGORITHMS[1:]:
            w = definition(
                cs.MODEL,
                {"family": "canonical_two", "algorithm": alg},
                cs.protocol(),
                {"kind": "correct_decisions_on_frozen_instances"},
                TS,
            )
            verdict, _, metrics, _ = cs.challenge(w)
            self.assertEqual(verdict, "CONTRADICTED_IN_SCOPE")
            self.assertGreater(metrics["invalid_certificates"], 0)

    def test_paths_and_tampering(self):
        f = {"variables": 3, "clauses": [[1], [-1, 2], [-2, 3], [-3]]}
        c, work = cs.solve(f)
        self.assertEqual(c["kind"], "UNSAT_PATHS")
        self.assertTrue(cs.verify_certificate(f, c))
        other = deepcopy(c)
        other["positive_to_negative"] = [c["variable"], -c["variable"]]
        # At least one of the paths cannot be replaced with an unsupported edge.
        other["negative_to_positive"] = [-c["variable"], c["variable"]]
        self.assertFalse(cs.verify_certificate(f, other))
        self.assertFalse(cs.verify_certificate(f, {"kind": "SAT", "assignment": [True] * 3}))
        self.assertFalse(
            cs.verify_certificate(f, {"kind": "UNSAT_EMPTY_CLAUSE", "clause_index": 0})
        )
        self.assertTrue(cs.graph_work_valid(f, work, "scc"))

    def test_input_and_certificate_validation(self):
        for f in (
            {"variables": True, "clauses": []},
            {"variables": 2, "clauses": [[0]]},
            {"variables": 2, "clauses": [[3]]},
            {"variables": 2, "clauses": [[True]]},
            {"variables": 2, "clauses": [[1, 1, 1]]},
            {"variables": 10001, "clauses": []},
        ):
            with self.assertRaises(IntegrityError):
                cs.solve(f)
        f = {"variables": 1, "clauses": [[1]]}
        self.assertFalse(cs.verify_certificate(f, {"kind": "SAT", "assignment": [1]}))
        self.assertTrue(cs.verify_certificate(f, {"kind": "SAT", "assignment": [True]}))
        self.assertFalse(cs.verify_certificate(f, {"kind": "SAT", "assignment": [False]}))
        for f, expect in (
            ({"variables": 0, "clauses": [[]]}, False),
            ({"variables": 0, "clauses": []}, True),
        ):
            c, _ = cs.solve(f)
            self.assertEqual(c["kind"] == "SAT", expect)
            self.assertTrue(cs.verify_certificate(f, c))

    def test_large_without_recursion(self):
        cases = list(cs.cases("seeded_large", 47))
        self.assertEqual(len(cases), 8)
        for i, f in enumerate(cases):
            c, work = cs.solve(f)
            self.assertIsNone(cs.truth_table(f))
            self.assertEqual(c["kind"] == "SAT", i % 2 == 0)
            self.assertTrue(cs.verify_certificate(f, c))
            self.assertTrue(cs.graph_work_valid(f, work, "scc"))

    def test_world_replay_rejects_forged_claim(self):
        with TemporaryDirectory() as td:
            v = Vault(Path(td))
            world = definition(
                cs.MODEL,
                {"algorithm": "scc", "formula": {"variables": 2, "clauses": [[1], [-1, 2], [-2]]}},
                cs.protocol(),
                {"kind": "correct_decisions_on_frozen_instances"},
                TS,
            )
            a = challenge(v, create(v, world))
            m = v.verify(a)
            self.assertEqual(m["verdict"], "FORMALLY_ESTABLISHED")
            self.assertEqual(replay_peer(v, a), a)
            m["metrics"]["sat"] = 1
            false = v.publish_manifest(m)
            with self.assertRaises(IntegrityError):
                replay(v, false)
            world["lane"] = "SIMULATION"
            with self.assertRaises(IntegrityError):
                create(v, world)

    def test_frozen_campaign(self):
        with TemporaryDirectory() as td:
            v = Vault(Path(td))
            campaign = generate(v, cs.MODEL, 47, TS)
            self.assertEqual(campaign, generate(v, cs.MODEL, 47, TS))
            summary = challenge(v, campaign)
            self.assertEqual(
                v.verify(summary)["counts"], {"FORMALLY_ESTABLISHED": 3, "CONTRADICTED_IN_SCOPE": 2}
            )
            self.assertEqual(replay(v, summary), summary)
