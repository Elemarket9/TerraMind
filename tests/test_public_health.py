import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind import public_health as lab
from terramind.vault import Vault, canonical, IntegrityError


def response(rows):
    return json.dumps([{"pages": 1, "total": len(rows), "lastupdated": "fixture"}, rows]).encode()


def fixture(missing=False, reverse=False, corrupt=None):
    countries, coverage = [], []
    for i in range(20):
        code = f"X{i:02}"
        countries.append({"id": code, "iso2Code": code[-2:], "region": {"value": "Example"}})
        for year in range(2015, 2026):
            value = 20 + i + (year - 2015) * 2
            if reverse and year >= 2024:
                value = 20 + i + 8 * 2 - (year - 2023) * 3
            if missing and year == 2025 and i == 0:
                value = None
            coverage.append(
                {
                    "countryiso3code": code,
                    "date": str(year),
                    "value": value,
                    "indicator": {"id": lab.INDICATOR},
                }
            )
    if corrupt == "duplicate":
        coverage.append(coverage[-1])
    if corrupt == "range":
        coverage[0]["value"] = 101
    if corrupt == "unknown":
        coverage[0]["countryiso3code"] = "ZZZ"
    if corrupt == "wrong_indicator":
        coverage[0]["indicator"]["id"] = "other"
    if corrupt == "bool":
        coverage[0]["value"] = True
    return response(coverage), response(countries)


class PublicHealthTest(unittest.TestCase):
    def test_real_protocol_baseline_and_replay(self):
        with TemporaryDirectory() as d:
            v = Vault(Path(d))
            ref = lab.run(v, *fixture(missing=True))
            report = lab.verify(v, ref)
            self.assertEqual(report["dream"]["selected"], "four_year_trend")
            self.assertEqual(report["challenger"]["verdict"], "OBSERVATIONAL_MODEL_SUPPORTED")
            self.assertEqual(report["challenger"]["candidate_mae_pp"], 0)
            self.assertEqual(report["eagle_eye"]["missing_holdout_economies"], 1)
            self.assertEqual(report["dream"]["selection_economies"], 20)
            report["challenger"]["human_therapy_status"] = "APPROVED"
            with self.assertRaises(IntegrityError):
                lab.verify(v, v.put(canonical(report)))

    def test_holdout_cannot_change_frozen_predictions_or_selection(self):
        a = lab.describe(*fixture())
        b = lab.describe(*fixture(reverse=True))
        self.assertEqual(a["dream"], b["dream"])
        self.assertEqual(b["challenger"]["verdict"], "NOT_SUPPORTED")

    def test_bad_rows_fail_closed(self):
        for corrupt in ("duplicate", "range", "unknown", "wrong_indicator", "bool"):
            with self.subTest(corrupt=corrupt), self.assertRaises(IntegrityError):
                lab.describe(*fixture(corrupt=corrupt))

    def test_missing_aggregate_codes_are_not_imputed(self):
        data, country = fixture()
        a = json.loads(data)
        b = json.loads(country)
        b[1].append({"id": "AGG", "iso2Code": "AG", "region": {"value": "Aggregates"}})
        a[1].append(
            {
                "countryiso3code": "",
                "country": {"id": "AG"},
                "date": "2025",
                "indicator": {"id": lab.INDICATOR},
                "value": 80,
            }
        )
        report = lab.describe(response(a[1]), response(b[1]))
        self.assertEqual(report["eagle_eye"]["total_economies"], 20)
        self.assertEqual(report["eagle_eye"]["reporting_2025"], 20)


if __name__ == "__main__":
    unittest.main()
