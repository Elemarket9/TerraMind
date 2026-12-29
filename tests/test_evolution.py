"""Local model registry tests using a controlled changing-regime fixture."""

from datetime import date, timedelta
import importlib.util
import math
from pathlib import Path
import tempfile
import sqlite3
import unittest

from terramind.vault import Vault, digest
from terramind.solar import SOURCES, decode_solar
from terramind.oracle import fit_oracle
from terramind.evolution import retrain, assess, replay_assessment, ResearchRegistry


@unittest.skipUnless(importlib.util.find_spec("numpy") is not None, "Optional NumPy required")
class EvolutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.v = Vault(Path(self.tmp.name))
        start = date(2004, 10, 28)
        end = date(2016, 2, 1)
        lines = [
            "fluxdate fluxtime fluxjulian fluxcarrington fluxobsflux fluxadjflux fluxursi",
            "-- -- -- -- -- -- --",
        ]
        for i in range((end - start).days):
            day = start + timedelta(days=i)
            value = (
                100 + 10 * math.sin(i / 30)
                if day < date(2010, 1, 1)
                else 100 + 20 * math.sin(i * 2 * math.pi / 7) + 0.3 * math.sin(i * 1.37)
            )
            lines.append(f"{day:%Y%m%d} 200000 2450000 2000 {value:.6f} {value:.6f} {value:.6f}")
        raw = ("\n".join(lines) + "\n").encode()
        a = self.v.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": digest(raw)[:32],
                "started_at": "2016-02-01T21:00:00Z",
                "acquired_at": "2016-02-01T21:00:00Z",
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "source_uri": SOURCES["NRCan-DRAO"]["url"],
                "provider": "NRCan-DRAO",
                "dataset_version": "fixture",
                "format": "text",
                "rights": "fixture-only",
                "processing_level": "fixture",
                "content_type": "text/plain",
                "etag": "",
                "last_modified": "",
                "expected_sha256": None,
                "byte_size": len(raw),
                "sha256": self.v.put(raw),
            }
        )
        self.source = decode_solar(self.v, a)

    def test_real_evidence_gate_cas_and_append_only_rollback(self):
        old = fit_oracle(
            self.v,
            self.source,
            "2007-01-01",
            "2010-01-01",
            "2011-01-01",
            "2012-01-01",
            horizons=(1,),
            minimum=30,
        )
        new = retrain(
            self.v, old, self.source, "2010-01-01", "2013-01-01", "2014-01-01", "2015-01-01"
        )
        a = assess(self.v, old, new, self.source, "2015-01-01", "2016-01-01", minimum=60)
        report = self.v.verify(a)
        self.assertEqual(report["verdict"], "eligible_research_promotion", report["reports"])
        self.assertEqual(replay_assessment(self.v, a), a)
        reg = ResearchRegistry(self.v)
        first = reg.initialize(old)
        with self.assertRaises(ValueError):
            reg.apply("0" * 64, a)
        second = reg.apply(first["address"], a)
        self.assertEqual(second["action"], "promote")
        self.assertEqual(reg.status()["active"], new)
        with self.assertRaises(ValueError):
            reg.apply(first["address"], a)
        undone = reg.rollback(second["address"], "Controlled regression fixture")
        self.assertEqual(reg.status()["active"], old)
        self.assertEqual(
            [e["action"] for e in reg.status()["events"]], ["initialize", "promote", "rollback"]
        )
        with self.assertRaises(ValueError):
            reg.apply(undone["address"], a)
        with sqlite3.connect(reg.path) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM events WHERE sequence=1")

    def test_reject_insufficient_and_precalibration_comparison(self):
        old = fit_oracle(
            self.v,
            self.source,
            "2007-01-01",
            "2010-01-01",
            "2011-01-01",
            "2012-01-01",
            horizons=(1,),
            minimum=30,
        )
        new = retrain(
            self.v, old, self.source, "2010-01-01", "2013-01-01", "2014-01-01", "2015-01-01"
        )
        with self.assertRaises(ValueError):
            assess(self.v, old, new, self.source, "2014-01-01", "2015-01-01")
        a = assess(self.v, old, new, self.source, "2015-01-01", "2015-01-15", minimum=60)
        self.assertEqual(self.v.verify(a)["verdict"], "insufficient_evidence")
        reg = ResearchRegistry(self.v)
        first = reg.initialize(old)
        second = reg.apply(first["address"], a)
        self.assertEqual(second["action"], "reject")
        self.assertEqual(reg.status()["active"], old)
        with self.assertRaises(ValueError):
            reg.apply(second["address"], a)


if __name__ == "__main__":
    unittest.main()
