"""Deterministic tests for USGS earthquakes, live empirical Challenger pipeline,
hardened service retries, Prometheus metrics, and offline Discovery Dossiers."""

from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import unittest

from terramind import (
    dossier,
    earthquakes,
    live_empirical,
    online_research as online,
    service,
)
from terramind.vault import IntegrityError, Vault, canonical


def _fake_usgs_payload(count=25):
    features = []
    base_ms = 1733011200000
    for i in range(count):
        # Inject one clear high-magnitude anomaly near the end
        mag = 7.4 if i == count - 2 else round(4.2 + (i % 5) * 0.1, 1)
        features.append(
            {
                "type": "Feature",
                "id": f"us7000{i:04d}",
                "properties": {
                    "mag": mag,
                    "magType": "mb",
                    "time": base_ms + i * 3600_000,
                    "place": f"Test Ridge #{i}",
                    "status": "reviewed",
                    "tsunami": 1 if mag >= 7.0 else 0,
                },
                "geometry": {
                    "type": "Point",
                    "coordinates": [-122.4, 37.8, 10.5],
                },
            }
        )
    return json.dumps({"type": "FeatureCollection", "features": features}).encode()


def _fake_coops_payload(station="9414290", start="20241028", rows_n=60):
    t0 = datetime.strptime(start, "%Y%m%d")
    data = []
    for i in range(rows_n):
        ts = (t0 + timedelta(minutes=6 * i)).strftime("%Y-%m-%d %H:%M")
        val = "4.850" if i == rows_n - 3 else f"{1.200 + (i % 4) * 0.02:.3f}"
        data.append({"t": ts, "v": val, "s": "0.010", "f": "0,0,0,0", "q": "v"})
    return json.dumps(
        {
            "metadata": {
                "id": station,
                "name": "San Francisco",
                "lat": "37.8063",
                "lon": "-122.4659",
            },
            "data": data,
        }
    ).encode()


def _fake_gbif_payload(total=294301661):
    return json.dumps({"offset": 0, "limit": 0, "count": total, "results": []}).encode()


def _mock_fetcher(job, timeout, limit):
    p = job["provider"]
    if p == "usgs":
        return _fake_usgs_payload(), {"content-type": "application/json"}
    if p == "coops":
        return _fake_coops_payload(), {"content-type": "application/json"}
    if p == "ndbc":
        return (
            b"#YY MM DD hh mm WTMP ATMP\n#yr mo dy hr mn degC degC\n"
            + "".join(
                f"{(datetime(2024, 12, 1) + timedelta(hours=i)):%Y %m %d %H %M} {15 + i % 5 / 10:.1f} 14.0\n"
                for i in range(120)
            ).encode(),
            {"content-type": "text/plain"},
        )
    if p == "gbif":
        return _fake_gbif_payload(), {"content-type": "application/json"}
    if p == "crossref":
        return canonical({"status": "ok", "message": {"items": []}}), {
            "content-type": "application/json"
        }
    return canonical({"data": []}), {"content-type": "application/json"}


class ProductionUpgradeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.v = Vault(Path(tmp.name))

    def test_usgs_earthquake_acquire_and_replay(self):
        ref = earthquakes.acquire(
            self.v,
            "2024-12-01",
            "2024-12-14",
            min_magnitude="4.0",
            limit=50,
            timeout=10,
            fetcher=_mock_fetcher,
        )
        m = self.v.verify(ref)
        self.assertEqual(m["schema"], earthquakes.SCHEMA)
        self.assertEqual(m["event_count"], 25)
        self.assertEqual(m["max_magnitude"], "7.4")
        self.assertEqual(earthquakes.replay(self.v, ref), ref)

    def test_usgs_rejects_unapproved_url_and_window(self):
        with self.assertRaises(IntegrityError):
            earthquakes.request_url("2024-01-01", "2024-05-01")
        with self.assertRaises(IntegrityError):
            earthquakes.request_params("https://evil.example/fdsnws/event/1/query?format=geojson")

    def test_live_empirical_streams_detect_anomalies_and_replay(self):
        fixed_today = date(2024, 12, 29)
        for stream in live_empirical.STREAMS:
            ds_ref = live_empirical.acquire(
                self.v, stream, timeout=10, fetcher=_mock_fetcher, today=fixed_today
            )
            rep_ref = live_empirical.analyze(self.v, stream, ds_ref)
            rep = self.v.verify(rep_ref)
            self.assertEqual(live_empirical.replay(self.v, rep_ref), rep_ref)
            if stream in ("usgs_earthquakes", "noaa_coops_water_level"):
                self.assertEqual(rep["outcome"], "EMPIRICAL_ANOMALY_CANDIDATES")
                self.assertGreaterEqual(rep["analysis"]["anomaly_count"], 1)
                self.assertGreater(rep["analysis"]["holdout_points"], 0)
            else:
                self.assertEqual(rep["outcome"], "ARCHIVE_RECORDED")
                if stream == "gbif_biodiversity":
                    self.assertEqual(rep["summary"]["record_count"], 294301661)
                else:
                    self.assertEqual(rep["summary"]["hourly_eligible"], 120)

    def test_service_runs_empirical_streams_metrics_and_dossier(self):
        cfg = service.Config(
            poll=5,
            models=("math.rational-polynomial-identity.v1",),
            biology=False,
            empirical=True,
            online_attempts=3,
            local_batch=1,
            online_batch=2,
            rows=1,
            reserve=1024**2,
        )
        actual_advance = online.advance

        def patched_advance(vault, root, limit, attempts, timeout, byte_limit):
            self.assertEqual(attempts, 3)
            return actual_advance(
                vault, root, limit, attempts, timeout, byte_limit, fetcher=_mock_fetcher
            )

        fixed_today = date(2024, 12, 29)
        actual_acquire = live_empirical.acquire

        def patched_acquire(vault, name, timeout=20):
            return actual_acquire(
                vault, name, timeout=timeout, fetcher=_mock_fetcher, today=fixed_today
            )

        with (
            patch.object(online, "advance", side_effect=patched_advance),
            patch.object(live_empirical, "acquire", side_effect=patched_acquire),
        ):
            with service.state(self.v) as db:
                # Four distinct empirical streams, one per tick
                self.assertEqual(service.tick(self.v, db, cfg, now=10000), "RUNNING")
                self.assertEqual(service.tick(self.v, db, cfg, now=10010), "RUNNING")
                self.assertEqual(service.tick(self.v, db, cfg, now=10020), "RUNNING")
                self.assertEqual(service.tick(self.v, db, cfg, now=10030), "COMPLETE")

        st = service.status(self.v)
        self.assertEqual(len(st["empirical"]), 4)
        self.assertTrue(all(j["state"] == "COMPLETE" for j in st["empirical"]))
        coast = next(j for j in st["empirical"] if j["name"] == "noaa_coops_water_level")
        from terramind.eagle_eye import replay as replay_eagle

        self.assertEqual(replay_eagle(self.v, coast["eagle_eye"]), coast["eagle_eye"])

        buoy = next(j for j in st["empirical"] if j["name"] == "noaa_ndbc_temperature")
        self.assertEqual(replay_eagle(self.v, buoy["eagle_eye"]), buoy["eagle_eye"])

        m = dossier.metrics(self.v)
        self.assertEqual(m["empirical_states"].get("COMPLETE"), 4)
        prom = dossier.render_prometheus(m)
        self.assertIn('terramind_empirical_jobs_total{state="COMPLETE"} 4', prom)

        d = dossier.build(self.v)
        md = dossier.render_markdown(d)
        self.assertIn("# TerraMind Discovery Dossier", md)
        self.assertIn("usgs_earthquakes", md)
        self.assertIn("EAGLE EYE", md)
        self.assertIn("noaa_coops_water_level", md)
        self.assertIn("gbif_biodiversity", md)


if __name__ == "__main__":
    unittest.main()
