"""Exact model fixtures, not measurements or validation of human levitation."""

from fractions import Fraction
import json
from pathlib import Path
import tempfile
import unittest

from terramind import mechanics_reasoning as m, question_discovery as d, question_research as q
from terramind.vault import IntegrityError, Vault, canonical


class MechanicsReasoningTests(unittest.TestCase):
    def test_reusable_mechanics_route_not_entity_specific(self):
        for question in (
            "Can a new theorem explain human levitation in air?",
            "Can a particle maintain static equilibrium?",
            "How can a block maintain force balance?",
            "What is the restoring force near equilibrium?",
            "Can a suspended body hover in air?",
        ):
            self.assertTrue(m.applicable(question), question)
        for question in (
            "What is malaria?",
            "What is chemical equilibrium?",
            "What is a stationary orbit?",
            "Can a missile hover?",
            "How does a market reach equilibrium?",
        ):
            self.assertFalse(m.applicable(question), question)

    def test_complete_search_and_false_controls(self):
        protocol = m.design("fixture")
        proposal = m.dream(protocol, "design")
        result = m.challenge(proposal, protocol)
        self.assertEqual(result["status"], "FORMAL_MODEL_CHECKED")
        self.assertEqual(result["model_hypotheses"], 405)
        self.assertEqual(result["verified_hypotheses"], 405)
        self.assertEqual(result["negative_control_count"], 5)
        self.assertEqual(result["negative_controls_rejected"], 5)
        self.assertEqual(
            result["counts"],
            {
                "NOT_EQUILIBRIUM": 338,
                "RESTORING": 26,
                "REPELLING": 26,
                "ONE_SIDED": 10,
                "NEUTRAL": 5,
            },
        )
        self.assertEqual(result["scientific_discovery"], "NOT_ESTABLISHED")
        for hypothesis, proof in zip(proposal["hypotheses"], result["proofs"]):
            # Direct polynomial evaluations independently sample the proven region.
            radius = Fraction(*proof["certified_radius"])
            for direction, sign in zip((-1, 1), proof["left_right_force_sign"]):
                point = Fraction(hypothesis["position"]) + direction * radius / 3
                value = sum(c * point**i for i, c in enumerate(hypothesis["force"]))
                self.assertEqual((value > 0) - (value < 0), sign)

    def test_arbitrary_translated_cubic_and_even_force(self):
        # -(x-3)^3 has a restoring root not present in the generated grid.
        outcome = m.prove({"force": [27, -27, 9, -1], "position": 3, "claim": "RESTORING"})
        self.assertTrue(outcome["claim_verified"])
        self.assertEqual(outcome["leading_order"], 3)
        outcome = m.prove({"force": [9, -6, 1], "position": 3, "claim": "RESTORING"})
        self.assertFalse(outcome["claim_verified"])
        self.assertEqual(outcome["actual"], "ONE_SIDED")
        # A large tail still has a bounded sign certificate.
        proof = m.prove({"force": [0, -1, 99], "position": 0, "claim": "RESTORING"})
        self.assertEqual(proof["certified_radius"], [1, 198])

    def test_missing_models_and_mutated_claim_fail(self):
        protocol = m.design("fixture")
        p = m.dream(protocol, "design")
        p["hypotheses"].pop()
        with self.assertRaises(ValueError):
            m.challenge(p, protocol)
        p = m.dream(protocol, "design")
        p["hypotheses"][0]["claim"] = "NEUTRAL"
        self.assertEqual(m.challenge(p, protocol)["status"], "FORMAL_MODEL_CHECK_FAILED")
        p = m.dream(protocol, "design")
        p["negative_controls"].pop()
        with self.assertRaises(ValueError):
            m.challenge(p, protocol)

    def test_source_snapshot_and_pre_upgrade_reports_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            vault = Vault(Path(directory) / "vault")
            ref = q.freeze(vault, "Can a human suspend in air?")
            # Formal reasoning may run without observations, but never calls
            # them proof. Old archived results retain the old contract.
            snap = d.snapshot(vault, ref)
            old, legacy = d._report(vault, snap, publish=True, mechanics_enabled=False)
            self.assertEqual(legacy["reason"], "NO_REGISTERED_CLAIM_TEST")
            address, report = d.investigate(vault, ref)
            self.assertEqual(report["assessment"]["counts"]["RESTORING"], 26)
            self.assertEqual(report["reason"], "NO_EMPIRICAL_REALIZATION_EVIDENCE")
            self.assertEqual(report["scientific_discovery"], "NOT_ESTABLISHED")
            self.assertEqual(report["replayed_source_receipts"], 0)
            self.assertEqual(d.replay(vault, address), report)
            self.assertEqual(d.replay(vault, old), legacy)
            wrong = dict(report, scientific_discovery="ESTABLISHED")
            with self.assertRaises(IntegrityError):
                d.replay(vault, vault.put(canonical(wrong)))
            challenge = json.loads(vault.get(report["challenger"]))
            self.assertEqual(challenge["proposal"], report["dream"])
            self.assertEqual(len(challenge["results"]["proofs"]), 405)


if __name__ == "__main__":
    unittest.main()
