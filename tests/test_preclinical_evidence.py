import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind import lab_gate, peer, preclinical_evidence as lab
from terramind.botanical_evidence import SHEET
from terramind.vault import Vault, canonical, IntegrityError

try:
    import openpyxl
    import defusedxml  # noqa: F401
except ImportError:
    openpyxl = None


def workbook(n=60, reverse=False, flagged=False, duplicate=False, missing=False):
    """Synthetic unit-test fixture, never an empirical report."""
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = SHEET
    sheet.append(
        [
            "Code",
            "Food name in English",
            "Food name in French",
            "Scientific name",
            "BiblioID/Source",
            "MG",
            "CA",
            "ZN",
            "FE",
        ]
    )
    sheet.append([""] * 9)
    sheet.append([None] * 5 + ["MG", "CA", "ZN", "FE"])
    for i in range(n):
        genus = "Example" + chr(97 + i // 26) + chr(97 + i % 26)
        value = i + 1
        other = n + 1 - value if reverse and lab.fold(genus) < 2 else value
        code = "04_000" if duplicate and i == n - 1 else f"04_{i:03}"
        sheet.append([code, "Test food", None, genus + " test", None, value, other, value, other])
        if not missing:
            sheet.append(
                ["Non-African data", None, None, None, None]
                + (["X"] * 4 if flagged else [None] * 4)
            )
        sheet.append(["n", None, None, None, None] + [3] * 4)
    result = io.BytesIO()
    book.save(result)
    book.close()
    return result.getvalue()


@unittest.skipUnless(openpyxl, "optional botanical requirements not installed")
class PreclinicalEvidenceTest(unittest.TestCase):
    def test_holdout_model_beats_training_baseline_but_never_promotes_therapy(self):
        with TemporaryDirectory() as d:
            vault = Vault(Path(d))
            src = workbook()
            ref = lab.run(vault, src)
            report = lab.verify(vault, ref)
            self.assertEqual(report["eagle_eye"]["food_reference_records"], 60)
            for e in report["challenger"]["endpoints"]:
                self.assertEqual(e["overlap_genus_groups"], 0)
                self.assertEqual(e["verdict"], "SUPPORTED_ON_HELD_OUT_COMPILATION")
                self.assertEqual(e["candidate_mae"], 0)
                self.assertGreater(e["training_median_baseline_mae"], 0)
            self.assertEqual(
                lab.readiness(report)["clinical_or_therapeutic_validation"], "NOT_ESTABLISHED"
            )
            self.assertEqual(lab.run(vault, src), ref)
            report["readiness"]["status"] = "CLINICALLY_PROVEN"
            with self.assertRaises(IntegrityError):
                lab.verify(vault, vault.put(canonical(report)))

    def test_holdout_failure_not_rescued_by_training_fit(self):
        report = lab.describe(workbook(reverse=True))
        for e in report["challenger"]["endpoints"]:
            self.assertEqual(e["verdict"], "NOT_SUPPORTED")

    def test_quality_and_partition_minimums(self):
        for raw in (workbook(n=5), workbook(flagged=True), workbook(missing=True)):
            r = lab.describe(raw)
            self.assertTrue(
                all(
                    e["verdict"] == "INSUFFICIENT_INDEPENDENT_GROUPS"
                    for e in r["challenger"]["endpoints"]
                )
            )
        with self.assertRaises(IntegrityError):
            lab.describe(workbook(duplicate=True))

    def test_private_source_and_mismatched_reference_fails_closed(self):
        with self.assertRaises(ValueError):
            peer.policy_check({"schema": lab.SCHEMA})
        with TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                lab_gate.report(Path(d), [], preclinical_root=Path(d))
            v = Vault(Path(d))
            forged = v.put(canonical({"schema": lab.SCHEMA, "source_sha256": v.put(b"invalid")}))
            with self.assertRaises(IntegrityError):
                lab_gate.report(Path(d), [], preclinical_root=Path(d), preclinical_report=forged)


if __name__ == "__main__":
    unittest.main()
