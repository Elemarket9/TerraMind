import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind import botanical_evidence as lab
from terramind.vault import Vault, canonical, IntegrityError

try:
    import openpyxl
    import defusedxml  # noqa: F401
except ImportError:
    openpyxl = None


def fixture(n=60, reverse=False, flagged=False, duplicate=False):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = lab.SHEET
    sheet.append(
        [
            "Code",
            "Food name in English",
            "Food name in French",
            "Scientific name",
            "BiblioID/Source",
            *lab.FIELDS,
        ]
    )
    sheet.append([""] * 14)
    sheet.append([None] * 5 + list(lab.FIELDS))
    for index in range(n):
        genus = "Example" + chr(97 + index // 26) + chr(97 + index % 26)
        value = index + 1
        second = n - value + 1 if reverse and lab.fold(genus) == 0 else value
        code = f"04_{index:03}"
        if duplicate and index == n - 1:
            code = "04_000"
        sheet.append(
            [
                code,
                "Example leaves, fresh, raw",
                None,
                genus + " example",
                None,
                value,
                value,
                second,
                value,
                value,
                value,
                second,
                value,
                value,
            ]
        )
        sheet.append(
            ["Non-African data", None, None, None, None] + (["X"] * 9 if flagged else [None] * 9)
        )
        sheet.append(["n", None, None, None, None] + [3] * 9)
    out = io.BytesIO()
    book.save(out)
    book.close()
    return out.getvalue()


@unittest.skipUnless(openpyxl, "optional botanical requirements not installed")
class BotanicalEvidenceTest(unittest.TestCase):
    def test_provenance_and_independent_group_holdout(self):
        with TemporaryDirectory() as d:
            v = Vault(Path(d))
            ref = lab.run(v, fixture())
            r = lab.verify(v, ref)
            self.assertEqual(r["eagle_eye"]["food_reference_records"], 60)
            first = r["challenger"]["pairs"][0]
            self.assertEqual(first["verdict"], "OBSERVATIONAL_ASSOCIATION_SUPPORTED")
            self.assertEqual(first["heldout_rho"], 1)
            r["challenger"]["human_therapy_status"] = "APPROVED"
            with self.assertRaises(IntegrityError):
                lab.verify(v, v.put(canonical(r)))

    def test_holdout_can_reject_exploratory_relationship(self):
        r = lab.describe(fixture(reverse=True))
        self.assertEqual(r["challenger"]["pairs"][0]["verdict"], "NOT_SUPPORTED")

    def test_provenance_and_small_sample_fail_closed(self):
        for payload in (fixture(n=5), fixture(flagged=True)):
            r = lab.describe(payload)
            self.assertEqual(
                r["challenger"]["pairs"][0]["verdict"], "INSUFFICIENT_INDEPENDENT_GROUPS"
            )
        with self.assertRaises(IntegrityError):
            lab.describe(fixture(duplicate=True))

    def test_reject_invalid_workbook(self):
        with self.assertRaises(IntegrityError):
            lab.describe(b"not a workbook")

    def test_ambiguous_species_not_assigned(self):
        self.assertIsNone(lab.genus_of("Example alpha/Other beta"))
        self.assertEqual(lab.genus_of("Example alpha/Example beta"), "Example")


if __name__ == "__main__":
    unittest.main()
