"""Software and evidence-lineage tests; no simulated claim is empirical."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind.vault import Vault, IntegrityError
from terramind import (
    worlds,
    world_evolution as evo,
    math_world as mw,
    physics_world as pw,
    earth_world as ew,
)
from terramind.peer import manifest_dependencies, replay_peer

TS = "2026-12-29T09:41:00+00:00"


class WorldEvolutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.v = Vault(Path(self.tmp.name))

    def report(self, model, params, protocol, claim):
        w = worlds.definition(model, params, protocol, claim, TS)
        return worlds.challenge(self.v, worlds.create(self.v, w))

    def test_residual_repair_rejected_prior_false_parent_preserved(self):
        x, y = ["var", "x"], ["var", "y"]
        original = self.report(
            mw.MODEL,
            {"left": mw.mul(x, y), "right": mw.add(x, y)},
            mw.protocol(),
            {"kind": "universal_rational_polynomial_identity"},
        )
        chain = evo.run(self.v, original, generations=3, seed=19, created_at=TS)
        c = self.v.verify(chain)
        self.assertEqual(c["stop_reason"], "NO_SELECTED_REVISION")
        self.assertEqual(len(c["outcomes"]), 1)
        o = self.v.verify(c["outcomes"][0])
        self.assertEqual(o["decision"], "NO_PROMOTION")
        self.assertIsNone(o["selected"])
        self.assertEqual(
            [r["verdict"] for r in o["results"]],
            ["CONTRADICTED_IN_SCOPE", "CONTRADICTED_IN_SCOPE", "FORMALLY_ESTABLISHED"],
        )
        self.assertEqual(o["results"][-1]["status"], "REJECTED_TAUTOLOGICAL_REPAIR")
        self.assertEqual(self.v.manifest(original)["verdict"], "CONTRADICTED_IN_SCOPE")
        self.assertEqual(replay_peer(self.v, chain), chain)
        # Earlier version's formal-only result must remain reproducible and
        # separately audited, never silently rewritten.
        report = self.v.manifest(original)
        w = self.v.manifest(report["world"])
        legacy, definitions, predictions = evo.expected_plan(
            report, w, TS, 19, evo.LEGACY_ALGORITHM
        )
        self.assertFalse(predictions)
        for d in definitions:
            worlds.create(self.v, d)
        legacy_plan = self.v.publish_manifest(legacy)
        legacy_out = evo.assess(self.v, legacy_plan)
        self.assertEqual(self.v.manifest(legacy_out)["decision"], "FORMAL_REPAIR_ESTABLISHED")
        self.assertEqual(evo.replay(self.v, legacy_out), legacy_out)
        audit = evo.audit(self.v, legacy_out)
        self.assertEqual(
            self.v.manifest(audit)["records"][-1]["status"], "REJECTED_TAUTOLOGICAL_REPAIR"
        )
        self.assertEqual(replay_peer(self.v, audit), audit)

    def test_independent_binomial_repair_can_pass(self):
        x, y = ["var", "x"], ["var", "y"]
        original = self.report(
            mw.MODEL,
            {"left": mw.power(mw.add(x, y), 2), "right": mw.add(mw.power(x, 2), mw.power(y, 2))},
            mw.protocol(),
            {"kind": "universal_rational_polynomial_identity"},
        )
        plan = evo.plan(self.v, original, created_at=TS)
        outcome = self.v.verify(evo.assess(self.v, plan))
        self.assertEqual(outcome["decision"], "FORMAL_REPAIR_ESTABLISHED")
        selected = next(r for r in outcome["results"] if r["report"] == outcome["selected"])
        self.assertEqual(
            selected["comparison"]["usefulness_gate"]["reason"], "INDEPENDENT_STRUCTURAL_REWRITE"
        )
        self.assertTrue(
            any(r["status"] == "REJECTED_TAUTOLOGICAL_REPAIR" for r in outcome["results"])
        )

    def test_shape_normalization_distinguishes_valid_identity_from_shortcut(self):
        from terramind.world_repair import gate

        x, y = ["var", "x"], ["var", "y"]
        a = mw.mul(x, y)
        b = mw.add(x, y)
        self.assertFalse(
            gate({"left": a, "right": b}, {"left": a, "right": a}, "witness_residual")["accepted"]
        )
        self.assertFalse(
            gate(
                {"left": a, "right": b},
                {"left": a, "right": mw.add(b, mw.add(a, mw.neg(b)))},
                "witness_residual",
            )["accepted"]
        )

    def test_numerical_refinement_preserves_claim_and_tolerances(self):
        src = self.report(
            pw.MODEL,
            {**pw.defaults(), "stiffness_n_per_m": 4.0},
            {**pw.protocol(), "steps": 8},
            {"kind": "trajectory_agreement"},
        )
        self.assertEqual(self.v.manifest(src)["verdict"], "INCONCLUSIVE")
        p = evo.plan(self.v, src, seed=0, created_at=TS)
        self.assertEqual(evo.plan(self.v, src, seed=0, created_at=TS), p)
        o = self.v.manifest(evo.assess(self.v, p))
        self.assertEqual(o["decision"], "NUMERICAL_RESOLUTION")
        old = self.v.manifest(self.v.manifest(src)["world"])
        chosen = self.v.manifest(self.v.manifest(o["selected"])["world"])
        self.assertEqual(chosen["parameters"], old["parameters"])
        self.assertEqual(chosen["claim"], old["claim"])
        self.assertGreater(chosen["protocol"]["steps"], old["protocol"]["steps"])
        self.assertEqual(
            {k: v for k, v in chosen["protocol"].items() if k != "steps"},
            {k: v for k, v in old["protocol"].items() if k != "steps"},
        )

    def test_issued_models_are_frozen_and_mixed_transfer_cannot_promote(self):
        src = self.report(ew.MODEL, ew.defaults(), ew.protocol(), {"kind": "trajectory_agreement"})
        plan_id = evo.plan(self.v, src, created_at=TS)
        p = self.v.verify(plan_id)
        self.assertEqual(p["kind"], "MODEL_TRANSFER")
        for a in evo.proposed(p):
            pred = self.v.verify(a["prediction"])
            self.assertEqual(pred["lane"], "SIMULATION")
            self.assertEqual(pred["issued_at"], TS)
            self.assertIn(a["prediction"], manifest_dependencies(p))
            self.assertEqual(pred["world"], a["candidate"])
            bad = deepcopy(pred)
            bad["lane"] = "EMPIRICAL"
            with self.assertRaises(IntegrityError):
                self.v.publish_manifest(bad)
            bad = deepcopy(pred)
            bad["lower"] -= 1
            forged = self.v.publish_manifest(bad)
            with self.assertRaises(IntegrityError):
                self.v.verify(forged)
        o_id = evo.assess(self.v, plan_id)
        o = self.v.verify(o_id)
        self.assertEqual(o["decision"], "NO_PROMOTION")
        self.assertIsNone(o["selected"])
        self.assertTrue(any(r["status"] == "CONTRADICTED" for r in o["results"]))
        self.assertEqual(evo.replay(self.v, o_id), o_id)
        fake = deepcopy(o)
        fake.update(decision="MODEL_TRANSFER_SUPPORTED", selected=o["results"][0]["report"])
        f = self.v.publish_manifest(fake)
        with self.assertRaises(IntegrityError):
            evo.replay(self.v, f)
        cut = deepcopy(p)
        cut["attempts"].pop()
        f = self.v.publish_manifest(cut)
        with self.assertRaises(IntegrityError):
            self.v.verify(f)

    def test_positive_transfer_chain_and_generation_budget(self):
        src = self.report(
            ew.MODEL,
            {**ew.defaults(), "heat_capacity_j_m2_k": 2e8},
            ew.protocol(),
            {"kind": "trajectory_agreement"},
        )
        chain = evo.run(self.v, src, generations=2, created_at=TS)
        c = self.v.verify(chain)
        self.assertEqual(c["stop_reason"], "GENERATION_BUDGET")
        for oid in c["outcomes"]:
            o = self.v.verify(oid)
            self.assertEqual(o["decision"], "MODEL_TRANSFER_SUPPORTED")
            self.assertTrue(
                all(r["status"] == "SUPPORTED_AND_BEATS_PERSISTENCE" for r in o["results"])
            )
            self.assertTrue(
                all(r["comparison"]["scope"] == "SIMULATION_ONLY" for r in o["results"])
            )
        self.assertEqual(replay_peer(self.v, chain), chain)
        with self.assertRaises(IntegrityError):
            evo.run(self.v, src, generations=6)
        with self.assertRaises(IntegrityError):
            evo.run(self.v, src, generations=2, seed=2**63 - 1)

    def test_false_source_rejected_and_proof_budget_can_resolve(self):
        x = ["var", "x"]
        src = self.report(
            mw.MODEL,
            {"left": x, "right": x},
            {**mw.protocol(), "maximum_grid_points": 1},
            {"kind": "universal_rational_polynomial_identity"},
        )
        self.assertEqual(self.v.manifest(src)["verdict"], "INCONCLUSIVE")
        o = self.v.verify(evo.assess(self.v, evo.plan(self.v, src, created_at=TS)))
        self.assertEqual(o["decision"], "FORMAL_RESOLUTION")
        bogus = deepcopy(self.v.manifest(src))
        bogus["verdict"] = "FORMALLY_ESTABLISHED"
        invalid = self.v.publish_manifest(bogus)
        with self.assertRaises(IntegrityError):
            evo.plan(self.v, invalid, created_at=TS)


if __name__ == "__main__":
    unittest.main()
