import csv
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zipfile

from terramind import comparative_biology as biology
from terramind.vault import Vault, canonical, IntegrityError


def fixture(duplicate=False, invalid=False):
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=biology.FIELDS, delimiter="\t")
    writer.writeheader()
    for order in range(15):
        for i in range(12):
            row = dict.fromkeys(biology.FIELDS, "")
            row.update(
                {
                    "HAGRID": str(order * 12 + i),
                    "Class": "Example",
                    "Order": f"order{order}",
                    "Family": f"family{order}",
                    "Genus": f"genus{order}",
                    "Species": f"species{i}",
                    "Adult weight (g)": str(100 * (i + 1)),
                    "Maximum longevity (yrs)": str(i + 1),
                    "Data quality": "high",
                    "Sample size": "large",
                    "Specimen origin": "wild",
                }
            )
            if invalid and order == i == 0:
                row["Maximum longevity (yrs)"] = "NaN"
            writer.writerow(row)
    if duplicate:
        writer.writerow(row)
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as archive:
        archive.writestr("anage_data.txt", out.getvalue())
    return blob.getvalue()


class ComparativeBiologyTest(unittest.TestCase):
    def test_independent_fit_and_replay(self):
        with TemporaryDirectory() as root:
            vault = Vault(Path(root))
            ref = biology.run(vault, fixture())
            report = biology.verify(vault, ref)
            self.assertEqual(report["eagle_eye"]["records"], 180)
            self.assertEqual(report["challenger"]["human_therapy_status"], "NOT_EVALUATED")
            self.assertEqual(report["challenger"]["outcome"], "OBSERVATIONAL_MODEL_SUPPORTED")
            groups = report["challenger"]["partition_orders"]
            for a in groups:
                for b in groups:
                    if a != b:
                        self.assertFalse(set(groups[a]) & set(groups[b]))
            report["challenger"]["human_therapy_status"] = "APPROVED"
            with self.assertRaises(IntegrityError):
                biology.verify(vault, vault.put(canonical(report)))

    def test_no_infinite_or_duplicate_measurements(self):
        for raw in (fixture(duplicate=True), fixture(invalid=True), b"not a zip"):
            with self.assertRaises(IntegrityError):
                biology.parse(raw)

    def test_missing_lifespan_not_infinity(self):
        report = biology.describe(fixture())
        self.assertTrue(
            all(r["recorded_maximum_years"] is None for r in report["eagle_eye"]["focus_records"])
        )
        self.assertTrue(all(r["record"] == "MISSING" for r in report["eagle_eye"]["focus_records"]))
