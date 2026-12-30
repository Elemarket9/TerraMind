"""Regression fixtures for the estimator, not measured source evidence."""

import json
from contextlib import redirect_stdout
from fractions import Fraction
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from terramind import dream_loop, lab_gate, peer
from terramind import factorial_evidence as lab
from terramind.vault import IntegrityError, Vault, canonical, digest


def fixture():
    """Artificial complete observations for testing arithmetic only."""
    out = []
    for plant, (population, chilling) in sorted(lab.EXPECTED_PLANTS.items()):
        for i, level in enumerate(lab.CONCENTRATIONS):
            out.append(
                {
                    "plant": plant,
                    "population": population,
                    "chilling": chilling,
                    "concentration": level,
                    "uptake_tenths": 100
                    + 20 * i
                    + int(plant[-1])
                    - (5 * i if chilling == "chilled" else 0),
                }
            )
    return out


class FactorialEvidenceTest(TestCase):
    def test_missing_duplicate_control_and_combined_arm_reject(self):
        rows = fixture()
        for i in (0, 1):
            with self.assertRaises(IntegrityError):
                lab.parse(rows[:i] + rows[i + 1 :])
            mutated = rows.copy()
            mutated[i] = rows[-1]
            with self.assertRaises(IntegrityError):
                lab.parse(mutated)
        with self.assertRaises(IntegrityError):
            lab.observed_arms({}, lab.DISCOVERY, 175)

    def test_paired_four_arm_interaction_and_no_pseudoreplication(self):
        units = lab.parse(fixture())
        means, nonchilled, chilled, effect = lab.observed_arms(units, lab.DISCOVERY, 175)
        self.assertEqual(effect, Fraction(-5))
        self.assertEqual(
            effect, means["combined"] - means["A_only"] - means["B_only"] + means["control"]
        )
        self.assertEqual(len(nonchilled), 3)
        self.assertEqual(len(chilled), 3)
        self.assertEqual(lab.directional_p(chilled, nonchilled, -1), Fraction(1, 20))
        _, _, n = lab.uncertainty(chilled, nonchilled)
        self.assertEqual(n, 729)

    def test_discovery_isolated_from_holdout_and_direction_frozen(self):
        units = lab.parse(fixture())
        proposal = lab.discover(units)
        for plant, (origin, _) in lab.EXPECTED_PLANTS.items():
            if origin == lab.HOLDOUT:
                units[plant][175] += 100
        self.assertEqual(lab.discover(units), proposal)
        proposal["hypotheses"][0]["direction"] = 1
        with self.assertRaises(IntegrityError):
            lab.evaluate(units, proposal)

    def test_all_six_count_for_multiplicity_even_when_direction_replicates(self):
        units = lab.parse(fixture())
        results = lab.evaluate(units, lab.discover(units))
        self.assertEqual(len(results), 6)
        for r in results:
            self.assertEqual(r["bonferroni_adjusted_p"], 0.3)
            self.assertTrue(r["checks"]["direction_replicates"])
            self.assertTrue(r["checks"]["leave_one_plant_direction_stable"])
            self.assertTrue(r["checks"]["beats_no_interaction_baseline"])
            self.assertFalse(r["checks"]["passes_multiplicity_threshold"])
            self.assertEqual(r["frozen_discovery_interaction_prediction_absolute_error"], 0)
            self.assertEqual(r["verdict"], "INSUFFICIENT_DESIGN_RESOLUTION")
            resolution = r["permutation_resolution"]
            self.assertEqual(resolution["label_assignments"], 20)
            self.assertEqual(resolution["family_comparisons"], 6)
            self.assertEqual(resolution["minimum_theoretical_conditional_p_exact"], "1/20")
            self.assertEqual(resolution["minimum_theoretical_bonferroni_p_exact"], "3/10")
            self.assertEqual(resolution["alpha_exact"], "1/20")
            self.assertFalse(resolution["threshold_attainable_by_resolution"])
        summary = lab.summarize(results)
        self.assertEqual(summary["supported_in_scope"], 0)
        self.assertEqual(summary["insufficient_design_resolution"], 6)
        self.assertEqual(summary["not_supported"], 0)

    def test_resolution_uses_exact_design_counts_not_observations(self):
        for counts, expected, attainable in (
            ((3, 3, 1), "1/20", True),
            ((4, 4, 6), "3/35", False),
            ((5, 5, 6), "1/42", True),
        ):
            with self.subTest(counts=counts):
                resolution = lab.permutation_resolution(*counts)
                self.assertEqual(resolution["minimum_theoretical_bonferroni_p_exact"], expected)
                self.assertEqual(resolution["threshold_attainable_by_resolution"], attainable)
        for counts in ((0, 3, 6), (3, 3, 0), (True, 3, 6), (3.0, 3, 6)):
            with self.assertRaises(IntegrityError):
                lab.permutation_resolution(*counts)

    def test_direction_failure_and_worse_baseline_retained(self):
        units = lab.parse(fixture())
        proposal = lab.discover(units)
        for plant, (origin, treatment) in lab.EXPECTED_PLANTS.items():
            if origin == lab.HOLDOUT and treatment == "chilled":
                units[plant][175] += 20
        result = lab.evaluate(units, proposal)[0]
        self.assertFalse(result["checks"]["direction_replicates"])
        self.assertFalse(result["checks"]["beats_no_interaction_baseline"])
        # Observed failures are still retained separately from the structural
        # impossibility of the multiplicity-corrected significance threshold.
        self.assertEqual(result["verdict"], "INSUFFICIENT_DESIGN_RESOLUTION")
        self.assertFalse(result["permutation_resolution"]["threshold_attainable_by_resolution"])

    def test_historical_v1_bytes_replay_without_reinterpretation(self):
        with TemporaryDirectory() as d:
            v = Vault(Path(d))
            raw, table = b"unit test only", canonical(fixture())
            with patch.dict(
                lab.SOURCE, original_sha256=digest(raw), canonical_measurements_sha256=digest(table)
            ):
                proposal = lab.propose(v, raw, table)
                legacy = v.put(canonical(lab.make_report(v, proposal, report_schema=lab.REPORT_V1)))
                # Historical v1 fixture digest obtained before implementation of v2.
                self.assertEqual(
                    legacy, "2c39240afba445e04759a95b07aae0fbbb0dd1d22c09ee70d6fb273db3bcabcf"
                )
                result = lab.verify(v, legacy)
                self.assertEqual(result["schema"], lab.REPORT_V1)
                self.assertNotIn("insufficient_design_resolution", result["summary"])
                self.assertTrue(all(r["verdict"] == "NOT_SUPPORTED" for r in result["challenger"]))
                self.assertTrue(
                    all("permutation_resolution" not in r for r in result["challenger"])
                )
                current = lab.challenge(v, proposal)
                self.assertNotEqual(current, legacy)
                self.assertEqual(lab.verify(v, current)["schema"], lab.REPORT)

    def test_source_hash_and_schema_reject_unregistered_and_tampered(self):
        with self.assertRaises(IntegrityError):
            lab.decode(b"unregistered bytes")
        with self.assertRaises(IntegrityError):
            lab.source_units(b"fixture", canonical(fixture()))
        with TemporaryDirectory() as d:
            v = Vault(Path(d))
            raw, table = b"unit test only", canonical(fixture())
            # Explicit fixture adapter for this unit test only; real CLI has immutable pins.
            with patch.dict(
                lab.SOURCE, original_sha256=digest(raw), canonical_measurements_sha256=digest(table)
            ):
                proposal = lab.propose(v, raw, table)
                report = lab.challenge(v, proposal)
                self.assertEqual(lab.challenge(v, proposal), report)
                data = lab.verify(v, report)
                self.assertEqual(
                    data["summary"]["clinical_or_therapeutic_validation"], "NOT_ESTABLISHED"
                )
                data["summary"]["supported_in_scope"] = 6
                with self.assertRaises(IntegrityError):
                    lab.verify(v, v.put(canonical(data)))
                data = lab.verify(v, report)
                resolution = data["challenger"][0]["permutation_resolution"]
                resolution["threshold_attainable_by_resolution"] = True
                with self.assertRaises(IntegrityError):
                    lab.verify(v, v.put(canonical(data)))
                p = json.loads(v.get(proposal))
                p["alpha"] = "1"
                with self.assertRaises(IntegrityError):
                    lab.challenge(v, v.put(canonical(p)))
                result = lab_gate.report(
                    Path(d), [], factorial_root=Path(d), factorial_report=report
                )
                self.assertEqual(result["measured_factorial"]["summary"]["assessed"], 6)
                self.assertEqual(result["total_tested"], 0)
                with self.assertRaises(ValueError):
                    lab_gate.report(Path(d), [], factorial_root=Path(d))

    def test_native_runner_and_replay_are_idempotent_and_bounded(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            raw, table = b"unit test only", canonical(fixture())
            source, decoded = root / "source", root / "decoded"
            source.write_bytes(raw)
            decoded.write_bytes(table)
            v = Vault(root / "factorial")
            with patch.dict(
                lab.SOURCE, original_sha256=digest(raw), canonical_measurements_sha256=digest(table)
            ):
                args = [
                    "--vault",
                    str(root / "virtual"),
                    "--factorial-vault",
                    str(v.root),
                    "--factorial-source",
                    str(source),
                    "--factorial-measurements",
                    str(decoded),
                ]
                outputs = []
                for _ in range(2):
                    with redirect_stdout(StringIO()) as output:
                        self.assertEqual(dream_loop.main(args), 0)
                    outputs.append(json.loads(output.getvalue()))
                self.assertEqual(outputs[0], outputs[1])
                self.assertEqual(
                    lab.verify(v, outputs[0]["report_sha256"])["summary"]["assessed"], 6
                )
                self.assertFalse((root / "virtual").exists())
                with self.assertRaises(ValueError):
                    dream_loop.main(args + ["--rounds", "2"])

    def test_peer_export_is_not_allowed(self):
        for schema in (lab.PROPOSAL, lab.REPORT_V1, lab.REPORT):
            with self.assertRaises(ValueError):
                peer.policy_check({"schema": schema})
