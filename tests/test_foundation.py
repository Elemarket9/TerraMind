"""Synthetic records test software behavior only, not scientific validity."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from terramind.ghcn import ingest, parse_daily, replay, station_metadata, validate_station
from terramind.vault import IntegrityError, Vault

STATION = "JA000000001"
META = f"{STATION} {35.0:8.4f} {139.0:9.4f} {10.0:6.1f}    {'TEST LOCATION':30s}".encode()
VERSION = b"fixture version: not real observations"


def daily(element="PRCP", *, year=2024, month=2, first=42, quality="X"):
    return (f"{STATION}{year:04d}{month:02d}{element}"
            + f"{first:5d} {quality}A" + "-9999   " * 30 + "\n").encode()


class FoundationTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.vault = Vault(Path(self.tempdir.name))

    def test_immutable_snapshot_and_replay(self):
        raw = daily()
        address = ingest(self.vault, STATION, META, raw, VERSION)
        self.assertEqual(address, ingest(self.vault, STATION, META, raw, VERSION))
        self.assertEqual(address, replay(self.vault, address))
        m = self.vault.verify(address)
        self.assertEqual(self.vault.get(m["inputs"]["daily"]["sha256"]), raw)
        self.assertEqual(m["observations"]["count"], 29)
        self.assertEqual(m["observations"]["missing_count"], 28)
        self.assertEqual(m["observations"]["provider_flagged_count"], 1)
        observations = [json.loads(line) for line in self.vault.get(m["observations"]["sha256"]).splitlines()]
        self.assertEqual(observations[0]["normalized_value"], "4.2")
        self.assertEqual(observations[0]["quality_flag"], "X")
        self.assertIsNone(observations[0]["timezone"])
        self.assertTrue(observations[1]["missing"])
        self.assertEqual(observations[1]["raw_value"], -9999)
        self.assertEqual(observations[-1]["observation_date"], "2024-02-29")

    def test_unknown_unit_kept_without_guessing(self):
        obs = next(parse_daily(daily("ZZZZ"), STATION))
        self.assertIsNone(obs["unit"])
        self.assertIsNone(obs["normalized_value"])
        self.assertEqual(obs["raw_value"], 42)

    def test_negative_anomaly_preserved(self):
        obs = next(parse_daily(daily(first=-6), STATION))
        self.assertEqual(obs["raw_value"], -6)
        self.assertEqual(obs["local_quality_flags"], ["negative_nonnegative_quantity"])

    def test_invalid_and_duplicate_records_rejected(self):
        for raw in (daily()[:-8], daily() * 2, daily(month=13)):
            with self.subTest(raw=raw[:21]), self.assertRaises(ValueError):
                list(parse_daily(raw, STATION))

    def test_changed_input_new_snapshot(self):
        first = ingest(self.vault, STATION, META, daily(first=42), VERSION)
        second = ingest(self.vault, STATION, META, daily(first=43), VERSION)
        self.assertNotEqual(first, second)
        self.vault.verify(first)
        self.vault.verify(second)

    def test_tampering_is_not_overwritten(self):
        address = self.vault.put(b"original")
        path = self.vault._path("objects", address)
        path.write_bytes(b"tampered")
        with self.assertRaises(IntegrityError):
            self.vault.get(address)
        with self.assertRaises(IntegrityError):
            self.vault.put(b"original")

    def test_missing_blob_fails_verification(self):
        address = ingest(self.vault, STATION, META, daily(), VERSION)
        m = self.vault.manifest(address)
        self.vault._path("objects", m["inputs"]["daily"]["sha256"]).unlink()
        with self.assertRaises(FileNotFoundError):
            self.vault.verify(address)

    def test_station_validation_and_geo_bounds(self):
        self.assertEqual(station_metadata(META, STATION)["longitude"], "139.0000")
        for bad in ("../data", "US", "x"*11):
            with self.assertRaises(ValueError):
                validate_station(bad)
        with self.assertRaises(ValueError):
            station_metadata(META, "USW00023183")

    def test_snapshot_portable(self):
        import shutil
        with tempfile.TemporaryDirectory() as another:
            address = ingest(self.vault, STATION, META, daily(), VERSION)
            shutil.copytree(self.vault.root, Path(another)/"node")
            self.assertEqual(replay(Vault(Path(another)/"node"), address), address)

    def test_nonleap_day_and_provenance_metadata(self):
        obs = list(parse_daily(daily(year=2023), STATION))
        self.assertEqual(len(obs), 28)
        self.assertIsNone(obs[0]["uncertainty"])
        self.assertIsNone(obs[0]["calibration"])

    def test_traversal_address_rejected(self):
        with self.assertRaises(ValueError):
            self.vault.get("../data")


if __name__ == "__main__":
    unittest.main()
