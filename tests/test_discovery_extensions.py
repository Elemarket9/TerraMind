"""Regression fixtures; real candidate claims require archived source observations."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from terramind import bio_discovery, bio_lab, planet_catalog, online_research
from terramind.vault import Vault, canonical, IntegrityError
from terramind.peer import policy_check


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.v = Vault(self.root)

    def dataset(self, shift=0):
        rows = [",".join(bio_lab.SOURCES["penguins"].header)]
        for i in range(90):
            year = 2007 + i // 30
            x = 180 + i % 20
            y = 2800 + 50 * (x - 180) + (shift if year == 2009 else 0)
            rows.append(f"Adelie,Dream,{35 + i % 7}.0,{17 + i % 3}.0,{x},{y},NA,{year}")
        p = self.root / "data.csv"
        p.write_text("\n".join(rows) + "\n")
        return bio_lab.ingest(self.v, "penguins", p)

    def test_biology_selection_frozen_and_replayable(self):
        a = bio_discovery.discover(self.v, self.dataset())
        b = bio_discovery.discover(self.v, self.dataset(500))
        x, y = self.v.verify(a), self.v.verify(b)
        self.assertEqual(x["selected"], "flipper_length_mm")
        for k in ("selected", "candidates", "coefficients", "fit_indices", "selection_indices"):
            self.assertEqual(x[k], y[k])
        self.assertNotEqual(x["holdout_mae"], y["holdout_mae"])
        self.assertFalse(set(x["holdout_indices"]) & set(x["refit_indices"]))
        self.assertEqual(bio_discovery.replay(self.v, a), a)
        x["selected"] = "bill_length_mm"
        with self.assertRaises(IntegrityError):
            self.v.verify(self.v.publish_manifest(x))

    def test_candidate_must_beat_inner_and_outer_baselines(self):
        rows = [",".join(bio_lab.SOURCES["penguins"].header)]
        for year, count in ((2007, 60), (2008, 10), (2009, 20)):
            for i in range(count):
                x = i % 10
                y = 3900 - 100 * x if year == 2008 else 3000 + 100 * x
                rows.append(f"Adelie,Dream,35.0,17.0,{180 + x},{y},NA,{year}")
        p = self.root / "shift.csv"
        p.write_text("\n".join(rows) + "\n")
        dataset = bio_lab.ingest(self.v, "penguins", p)
        legacy = self.v.publish_manifest(
            bio_discovery.derive(self.v, dataset, bio_discovery.LEGACY_SCHEMA)
        )
        current = bio_discovery.discover(self.v, dataset)
        self.assertEqual(self.v.verify(legacy)["outcome"], "FOLLOWUP_CANDIDATE")
        self.assertEqual(self.v.verify(current)["outcome"], "REJECTED_BY_BASELINE")
        self.assertEqual(bio_discovery.replay(self.v, legacy), legacy)
        self.assertEqual(bio_discovery.replay(self.v, current), current)

    def test_koi_catalog_provenance_and_harmonics(self):
        row = {
            "kepid": 11446443,
            "kepoi_name": "K00001.01",
            "kepler_name": "Kepler-1 b",
            "koi_disposition": "CONFIRMED",
            "koi_period": 2.470613377,
        }
        ref = planet_catalog.acquire(
            self.v,
            11446443,
            fetcher=lambda *_: (canonical([row]), {"content-type": "application/json"}),
        )
        m = self.v.verify(ref)
        self.assertEqual(planet_catalog.replay(self.v, ref), ref)
        self.assertEqual(
            planet_catalog.compare(row["koi_period"] * 2, m["records"])[0]["period_ratio"], 2.0
        )
        self.assertFalse(planet_catalog.compare(3.7, m["records"]))
        with self.assertRaises(ValueError):
            policy_check(m)
        m["records"] = []
        with self.assertRaises(IntegrityError):
            self.v.verify(self.v.publish_manifest(m))

    def test_catalog_rejects_truncation_wrong_target_and_query(self):
        row = {
            "kepid": 2,
            "kepoi_name": "K00001.01",
            "kepler_name": None,
            "koi_disposition": "CANDIDATE",
            "koi_period": 1.5,
        }
        for rows in ([row] * 101, [row], [{**row, "kepid": 1, "koi_period": True}]):
            with self.assertRaises(IntegrityError):
                planet_catalog.parse(canonical(rows), 1)
        with self.assertRaises(IntegrityError):
            online_research.fetch(
                {
                    "provider": "koi",
                    "url": planet_catalog.ENDPOINT + "?query=select+*+from+cumulative",
                },
                2,
                1024,
            )

    def test_screen_requires_survived_challenge_and_catalog_target(self):
        # Isolate decision rule from optional astropy replay; existing astronomy
        # tests exercise full light-curve and challenge reproducibility.
        row = {
            "kepid": 1,
            "kepoi_name": "K00001.01",
            "kepler_name": None,
            "koi_disposition": "CANDIDATE",
            "koi_period": 2.0,
        }
        cat = planet_catalog.acquire(self.v, 1, fetcher=lambda *_: (canonical([row]), {}))
        real_manifest = self.v.manifest
        h = {"target": 1, "candidates": [{"period_days": 2.0}]}
        c = {
            "schema": "terramind.dimming-challenge.v1",
            "hypothesis": "h",
            "verdict": "survives_registered_checks",
        }

        def manifest(ref):
            return c if ref == "c" else h if ref == "h" else real_manifest(ref)

        with (
            patch.object(self.v, "manifest", side_effect=manifest),
            patch("terramind.astronomy.replay_dimming_challenge"),
        ):
            self.assertEqual(
                planet_catalog.screen_value(self.v, "c", cat)["outcome"],
                "CATALOG_PERIOD_OR_HARMONIC_MATCH",
            )
            h["candidates"][0]["period_days"] = 3.7
            self.assertEqual(
                planet_catalog.screen_value(self.v, "c", cat)["outcome"],
                "UNMATCHED_IN_SNAPSHOT_REQUIRES_FOLLOWUP",
            )
            c["verdict"] = "criteria_not_met"
            self.assertEqual(
                planet_catalog.screen_value(self.v, "c", cat)["outcome"], "CHALLENGE_NOT_SURVIVED"
            )
            h["target"] = 2
            with self.assertRaises(IntegrityError):
                planet_catalog.screen_value(self.v, "c", cat)
