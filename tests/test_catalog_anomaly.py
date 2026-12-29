"""Test fixtures validate mechanics only, not source access or discoveries."""

import json
import tempfile
import unittest
from pathlib import Path
from decimal import Decimal
from dataclasses import replace

from terramind.vault import Vault, canonical, IntegrityError
from terramind.catalog import CatalogQuery, discover, entries, replay_catalog, NASA, CDSE
from terramind.anomaly import analyze, replay_analysis, RollingRobustBaseline
from terramind.ghcn import ingest, DATASET, TRANSFORM


def cmr(identifier, updated="2024-05-04"):
    return {
        "id": identifier,
        "producer_granule_id": identifier,
        "updated": updated,
        "time_start": "2024-05-03T01:00:00Z",
        "boxes": ["1 2 3 4"],
        "links": [
            {
                "rel": "http://esipfed.org/ns/fedsearch/1.1/data#",
                "href": "https://example.test/file.bin",
            },
            {
                "rel": "http://esipfed.org/ns/fedsearch/1.1/data#",
                "href": "https://example.test/file.bin?token=fixture",
            },
            {
                "rel": "http://esipfed.org/ns/fedsearch/1.1/data#",
                "href": "https://example.test/inherited",
                "inherited": True,
            },
            {
                "rel": "http://esipfed.org/ns/fedsearch/1.1/metadata#",
                "href": "https://example.test/metadata",
            },
        ],
    }


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.vault = Vault(Path(self.temp.name))
        self.query = CatalogQuery(
            "nasa",
            "MOD021KM",
            "2024-05-03T00:00:00Z",
            "2024-05-04T00:00:00Z",
            ("-5", "45", "10", "55"),
            3,
            2,
            3,
        )

    def test_cmr_search_after_archive_and_dedup(self):
        calls = []

        def fetch(url, headers):
            calls.append((url, headers))
            row = [cmr("G1"), cmr("G2")] if len(calls) == 1 else [cmr("G2"), cmr("G3")]
            return canonical({"feed": {"entry": row}}), {"cmr-search-after": "next"} if len(
                calls
            ) == 1 else {}

        address = discover(self.vault, self.query, fetch)
        result = self.vault.verify(address)
        self.assertEqual(len(result["pages"]), 2)
        self.assertEqual(calls[1][1], {"CMR-Search-After": "next"})
        self.assertEqual([r["id"] for r in entries(self.vault, address)], ["G1", "G2", "G3"])
        self.assertEqual(
            entries(self.vault, address)[0]["download_candidates"],
            ["https://example.test/file.bin"],
        )
        self.assertEqual(result["stop_reason"], "record_limit")
        self.assertEqual(replay_catalog(self.vault, address), address)
        page = self.vault.manifest(result["pages"][0])
        self.assertEqual(page["processing_level"], "catalog-metadata")
        self.assertEqual(json.loads(self.vault.get(page["sha256"]))["feed"]["entry"][0]["id"], "G1")

    def test_catalog_change_detected(self):
        calls = 0

        def fetch(url, headers):
            nonlocal calls
            calls += 1
            return canonical({"feed": {"entry": [cmr("G1", str(calls))]}}), {
                "cmr-search-after": str(calls)
            }

        with self.assertRaisesRegex(ValueError, "revised"):
            discover(self.vault, self.query, fetch)

    def test_cdse_nextlink_scope_and_metadata(self):
        query = replace(self.query, provider="copernicus", collection="SENTINEL-2")

        def product(identifier):
            return {
                "Id": identifier,
                "Name": "fixture",
                "ContentDate": {"Start": "2024-05-03T01:00:00Z"},
                "Online": True,
                "ContentLength": 23,
                "GeoFootprint": {"type": "Point", "coordinates": [1, 2]},
            }

        ids = ["00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002"]
        calls = []

        def fetch(url, headers):
            calls.append(url)
            return canonical(
                {
                    "value": [product(ids[len(calls) - 1])],
                    "@odata.nextLink": CDSE + "?$skip=1" if len(calls) == 1 else None,
                }
            ), {}

        address = discover(self.vault, query, fetch)
        records = entries(self.vault, address)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["access"], "token_required")
        self.assertEqual(records[0]["spatial"]["coordinates"], [1, 2])
        self.assertEqual(calls[1], CDSE + "?$skip=1")
        self.assertEqual(replay_catalog(self.vault, address), address)
        with self.assertRaisesRegex(ValueError, "left"):
            discover(
                self.vault,
                query,
                lambda *_: (
                    canonical({"value": [], "@odata.nextLink": "https://example.test/data"}),
                    {},
                ),
            )

    def test_query_rejects_unsafe_bounds(self):
        with self.assertRaises(ValueError):
            replace(self.query, bbox=("170", "0", "-170", "1")).endpoint()
        with self.assertRaises(ValueError):
            replace(self.query, collection="x' or true").endpoint()


class AnomalyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.vault = Vault(Path(self.temp.name))

    def test_baseline_causal(self):
        baseline = RollingRobustBaseline(4)
        for value in ("1", "1", "1", "2"):
            baseline.add(Decimal(value))
        center, mad, z = baseline.score(Decimal("10"), 3)
        self.assertEqual(center, 1)
        self.assertEqual(mad, 0)
        self.assertIsNone(z)
        self.assertEqual(len(baseline.history), 4)
        baseline.add(Decimal("10"))
        self.assertEqual(list(baseline.history), [Decimal(1), Decimal(1), Decimal(2), Decimal(10)])

    def test_anomalies_do_not_use_future_or_flagged_data(self):
        # Build a small validated GHCN fixture via the actual input parser.
        station = "JA000000001"
        meta = f"{station} {35.0:8.4f} {139.0:9.4f} {10.0:6.1f}    {'TEST LOCATION':30s}".encode()
        cells = [f"{v:5d}  A" for v in (10, 10, 10, 100)]
        cells.append(f"{999:5d} XA")
        cells += ["-9999   "] * (31 - len(cells))
        daily = (f"{station}202401TMAX" + "".join(cells) + "\n").encode()
        snapshot = ingest(self.vault, station, meta, daily, b"fixture")
        result = analyze(self.vault, snapshot, window=4, min_history=3, threshold="4")
        m = self.vault.verify(result)
        rows = [json.loads(x) for x in self.vault.get(m["candidates"]["sha256"]).splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["date"], "2024-01-04")
        self.assertEqual(rows[0]["kind"], "zero_dispersion_deviation")
        self.assertEqual(rows[0]["history_size"], 3)
        self.assertEqual(m["counts"]["quality_flagged"], 1)
        self.assertEqual(replay_analysis(self.vault, result), result)
        self.vault._path("manifests", snapshot).unlink()
        with self.assertRaises(FileNotFoundError):
            self.vault.verify(result)


if __name__ == "__main__":
    unittest.main()
