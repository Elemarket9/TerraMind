"""Controlled fixtures; empirical validity must be evaluated separately."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
import calendar
import json
import tempfile
import unittest

from terramind.ghcn import ingest
from terramind.temporal import temporal, associate, replay_temporal, spearman, calendar_slot
from terramind.vault import Vault, IntegrityError


def fixture(vault, station, first, last, offset=0, late_jump=False, missing=()):
    meta = f"{station} {35.0:8.4f} {139.0:9.4f} {10.0:6.1f}    {'TEST LOCATION':30s}".encode()
    lines = []
    for year in range(first, last + 1):
        for month in range(1, 13):
            cells = []
            for day in range(1, 32):
                if day > calendar.monthrange(year, month)[1] or (year, month, day) in missing:
                    cells.append("-9999   ")
                    continue
                value = month * 100 + offset + (day % 5)
                if year == last and month >= 6 and late_jump:
                    value += 200
                cells.append(f"{value:5d}  A")
            lines.append(f"{station}{year}{month:02d}TMAX" + "".join(cells))
    return ingest(vault, station, meta, ("\n".join(lines) + "\n").encode(), b"fixture")


class TemporalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.vault = Vault(Path(self.temp.name))

    def rows(self, address):
        m = self.vault.verify(address)
        return {
            r["date"]: r for r in map(json.loads, self.vault.get(m["rows"]["sha256"]).splitlines())
        }

    def test_leap_alignment_and_tied_ranks(self):
        self.assertEqual(calendar_slot(date(2020, 3, 1)), calendar_slot(date(2021, 3, 1)))
        self.assertEqual(spearman([(1, 4), (1, 4), (3, 2), (4, 1)], 4), Decimal(-1))
        self.assertIsNone(spearman([(1, 2)] * 10, 10))
        self.assertIsNone(spearman([(1, 1)], 2))

    def test_seasonal_and_shift_are_past_only(self):
        a = fixture(self.vault, "JA000000001", 2018, 2022, late_jump=True)
        m = temporal(self.vault, a, "TMAX", years=4, radius=3, min_years=2, scales=(7, 30))
        rows = self.rows(m)
        self.assertIsNone(rows["2019-05-15"]["seasonal"])
        self.assertEqual(rows["2022-06-15"]["seasonal"]["years"], [2018, 2019, 2020, 2021])
        self.assertTrue(rows["2022-07-15"]["seasonal"]["candidate"])
        self.assertTrue(any(s["candidate"] for s in rows["2022-06-15"]["shifts"]))
        longer = fixture(self.vault, "JA000000001", 2018, 2023, late_jump=False)
        # Compare dates before the differing future observations.
        n = temporal(self.vault, longer, "TMAX", years=4, radius=3, min_years=2, scales=(7, 30))
        other = self.rows(n)
        self.assertEqual(rows["2022-05-15"], other["2022-05-15"])
        self.assertEqual(replay_temporal(self.vault, m), m)

    def test_match_by_date_and_separate_holdout(self):
        a = fixture(self.vault, "JA000000001", 2018, 2022)
        b = fixture(self.vault, "JA000000002", 2018, 2022, offset=50, missing=((2022, 5, 1),))
        x = temporal(self.vault, a, "TMAX", years=4, radius=3, min_years=2)
        y = temporal(self.vault, b, "TMAX", years=4, radius=3, min_years=2)
        addr = associate(self.vault, x, y, "2021-01-01", "2022-01-01", "2023-01-01", minimum=10)
        m = self.vault.verify(addr)
        self.assertEqual(m["partitions"]["earlier"]["matched_days"], 365)
        self.assertEqual(m["partitions"]["holdout"]["matched_days"], 364)
        self.assertEqual(m["partitions"]["holdout"]["left_only"], 1)
        self.assertEqual(m["partitions"]["earlier"]["spearman"], "1")
        self.assertEqual(replay_temporal(self.vault, addr), addr)
        with self.assertRaises(ValueError):
            associate(self.vault, x, x, "2021-01-01", "2022-01-01", "2023-01-01", 10)
        self.vault._path("manifests", a).unlink()
        with self.assertRaises(FileNotFoundError):
            self.vault.verify(addr)

    def test_sparse_year_does_not_supply_seasonal_baseline(self):
        a = fixture(
            self.vault, "JA000000001", 2018, 2020, missing=tuple((2019, 6, d) for d in range(1, 31))
        )
        m = temporal(self.vault, a, "TMAX", years=2, radius=3, min_years=2)
        self.assertIsNone(self.rows(m)["2020-06-15"]["seasonal"])

    def test_eagle_eye_uses_replayed_seasonal_residuals(self):
        from terramind import eagle_eye

        source = fixture(self.vault, "JA000000001", 2018, 2022)
        residual = temporal(self.vault, source, "TMAX", years=4, radius=3, min_years=2)
        plan = eagle_eye.freeze(self.vault, [residual])
        ref = eagle_eye.run(self.vault, plan)
        data = eagle_eye.results(self.vault, ref)
        self.assertEqual(data["axis"], "provider-date")
        self.assertIn("seasonal-residual", data["coverage"][0]["identity"])
        self.assertEqual(eagle_eye.replay(self.vault, ref), ref)

    def test_invalid_parameters(self):
        a = fixture(self.vault, "JA000000001", 2018, 2019)
        with self.assertRaises(ValueError):
            temporal(self.vault, a, "TMAX", scales=(30, 7))
        with self.assertRaises(ValueError):
            temporal(self.vault, a, "TMAX", threshold="NaN")
        with self.assertRaises(ValueError):
            temporal(self.vault, a, "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
