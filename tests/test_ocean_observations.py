"""Source-shaped fixtures test decoder behavior, not marine discoveries."""

from contextlib import redirect_stdout
from io import StringIO
from terramind.__main__ import main
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind import ocean_observations as ocean
from terramind.peer import manifest_dependencies, replay_peer
from terramind.vault import Vault, IntegrityError, canonical, digest


class OceanObservationsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.v = Vault(Path(tmp.name))
        self.spec = ocean.request("9414290", "20250101", "20250101")

    def payload(self):
        return {
            "metadata": {"id": "9414290", "name": "Test station", "lat": "37.8", "lon": "-122.4"},
            "data": [
                {"t": "2025-01-01 00:00", "v": "0.12", "s": "0.05", "f": "0,0,0,0", "q": "v"},
                {"t": "2025-01-01 00:06", "v": "0.22", "s": "0.05", "f": "1,0,0,0", "q": "v"},
                {"t": "2025-01-01 00:12", "v": "", "s": "", "f": "0,0,0,0", "q": "p"},
            ],
        }

    def acquire(self, payload, url=None):
        raw = canonical(payload)
        return self.v.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": digest(raw)[:32],
                "started_at": "2026-01-01T00:00:00Z",
                "acquired_at": "2026-01-01T00:00:00Z",
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "source_uri": url or self.spec.url,
                "provider": ocean.PROVIDER,
                "dataset_version": "fixture",
                "format": "json",
                "rights": "fixture",
                "processing_level": "fixture",
                "content_type": "application/json",
                "etag": "",
                "last_modified": "",
                "expected_sha256": None,
                "byte_size": len(raw),
                "sha256": self.v.put(raw),
            }
        )

    def test_quality_and_missingness_preserved(self):
        source = self.acquire(self.payload())
        ref = ocean.decode(self.v, source)
        m = self.v.verify(ref)
        self.assertEqual(
            m["counts"],
            {"expected": 240, "present": 3, "usable": 1, "unusable": 2, "missing_timestamps": 237},
        )
        rows = [json.loads(line) for line in self.v.get(m["rows"]["sha256"]).splitlines()]
        self.assertEqual(rows[0]["level_m"], "0.12")
        self.assertIn("provider_flagged", rows[1]["quality_reasons"])
        self.assertIsNone(rows[2]["level_m"])
        self.assertIn("preliminary", rows[2]["quality_reasons"])
        self.assertEqual(manifest_dependencies(m), [source])
        self.assertEqual(replay_peer(self.v, ref), ref)
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(main(["--vault", str(self.v.root), "ocean-replay", ref]), 0)
        self.assertIn(ref, output.getvalue())

    def test_duplicate_timestamp_wrong_station_and_query_rejected(self):
        for alter in (
            lambda p: p["data"].append(p["data"][0]),
            lambda p: p["metadata"].update(id="0000000"),
            lambda p: p["data"][0].update(t="2025-01-02 00:00"),
            lambda p: p["data"][0].update(v="NaN"),
        ):
            p = self.payload()
            alter(p)
            with self.assertRaises(IntegrityError):
                ocean.decode(self.v, self.acquire(p))
        for url in (
            self.spec.url.replace("water_level", "predictions"),
            self.spec.url.replace("units=metric", "units=english"),
            self.spec.url + "&station=9414290",
        ):
            with self.assertRaises(IntegrityError):
                ocean.decode(self.v, self.acquire(self.payload(), url))

    def test_forged_derived_data_fails_replay(self):
        ref = ocean.decode(self.v, self.acquire(self.payload()))
        m = deepcopy(self.v.manifest(ref))
        rows = [json.loads(line) for line in self.v.get(m["rows"]["sha256"]).splitlines()]
        rows[0]["level_m"] = "999"
        m["rows"]["sha256"] = self.v.put(b"".join(canonical(row) for row in rows))
        forged = self.v.publish_manifest(m)
        with self.assertRaises(IntegrityError):
            ocean.replay(self.v, forged)

    def test_acquisition_window_bound(self):
        with self.assertRaises(IntegrityError):
            ocean.request("9414290", "20250101", "20250108")
