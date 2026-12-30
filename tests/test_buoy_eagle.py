"""Adversarial implementation tests; fixtures are not observational discoveries."""

from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind import eagle_eye, eagle_followup, live_empirical, ocean, online_research
from terramind.vault import IntegrityError, Vault


class BuoyEagleTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Vault(Path(tmp.name))

    def acquire(
        self,
        station="46042",
        *,
        begin=datetime(2024, 1, 1),
        n=240,
        missing=(),
        flagged=(),
        shift=False,
    ):
        raw = "#YY MM DD hh mm WTMP ATMP\n#yr mo dy hr mn degC degC\n"
        for i in range(n):
            t = begin + timedelta(hours=i)
            if i in missing:
                continue
            v = Decimal(20 + (1 if i % 2 else -1))
            if shift and i >= n * 7 // 10:
                v += Decimal("0.8")
            for minute, delta in ((10, Decimal("-0.2")), (50, Decimal("0.2"))):
                sample = "999" if i in flagged else str(v + delta)
                raw += f"{t:%Y %m %d %H} {minute} {sample} 14.0\n"
        return ocean.acquire(
            self.vault, station, fetcher=lambda *_: (raw.encode(), {"content-type": "text/plain"})
        )

    def test_hourly_aggregation_and_missingness(self):
        ref = self.acquire(missing=(30,), flagged=(31,))
        series = eagle_eye.load(self.vault, ref)
        self.assertEqual(series.stop - series.first, 240)
        self.assertEqual(len(series.values), 238)
        self.assertEqual(series.values[series.first], Decimal("19"))
        self.assertNotIn(series.first + 30, series.values)
        self.assertNotIn(series.first + 31, series.values)
        plan = eagle_eye.freeze(self.vault, [ref])
        report = eagle_eye.run(self.vault, plan)
        self.assertEqual(eagle_eye.replay(self.vault, report), report)
        self.assertEqual(eagle_eye.results(self.vault, report)["coverage"][0]["eligible"], 238)
        self.assertEqual(eagle_eye.run(self.vault, plan), report)

    def test_coherent_signal_detected_and_later_evidence_replayed(self):
        ref = self.acquire(n=720, shift=True)
        series = eagle_eye.load(self.vault, ref)
        report = eagle_eye.run(self.vault, eagle_eye.freeze(self.vault, [ref]))
        qs = eagle_eye.results(self.vault, report)["research_questions"]
        self.assertTrue(qs)
        plan = eagle_followup.freeze(self.vault, report, 0, series.stop, series.stop + 720)
        later = self.acquire(begin=datetime(2024, 1, 31), n=720)
        result = eagle_followup.run(self.vault, plan, [later])
        self.assertEqual(eagle_followup.replay(self.vault, result), result)
        with self.assertRaises((ValueError, IntegrityError)):
            eagle_followup.run(self.vault, plan, [ref])

    def test_allowlisted_transport_rejects_modified_url_and_budget(self):
        for url in (
            "https://evil.example/data/realtime2/46042.txt",
            ocean.source_url("46042") + "?extra=1",
            "https://www.ndbc.noaa.gov/data/realtime2/../../secret.txt",
        ):
            with self.assertRaises(IntegrityError):
                online_research.fetch({"provider": "ndbc", "url": url}, 2, ocean.MAX_BYTES)
        with self.assertRaises(IntegrityError):
            online_research.fetch(
                {"provider": "ndbc", "url": ocean.source_url("46042")}, 2, ocean.MAX_BYTES + 1
            )

    def test_no_verified_coastal_rows_never_certified(self):
        import json
        from datetime import date

        t0 = datetime(2024, 10, 28)
        data = [
            {
                "t": (t0 + timedelta(minutes=i * 6)).strftime("%Y-%m-%d %H:%M"),
                "v": str(1 + i % 3),
                "s": "0.1",
                "f": "0,0,0,0",
                "q": "p",
            }
            for i in range(60)
        ]
        raw = json.dumps(
            {
                "metadata": {"id": "9414290", "name": "TEST", "lat": "37.8", "lon": "-122.4"},
                "data": data,
            }
        ).encode()
        ref = live_empirical.acquire(
            self.vault,
            "noaa_coops_water_level",
            today=date(2024, 12, 29),
            fetcher=lambda *_: (raw, {}),
        )
        current = live_empirical.analyze(self.vault, "noaa_coops_water_level", ref)
        result = self.vault.verify(current)
        self.assertEqual(result["outcome"], "INSUFFICIENT_OBSERVATIONS")
        self.assertEqual(result["summary"]["observations_usable"], 0)
        # Historical reports remain reproducible rather than changing identity.
        legacy = live_empirical.derive(
            self.vault, "noaa_coops_water_level", ref, live_empirical.ALGORITHM
        )
        self.assertEqual(self.vault.verify(self.vault.publish_manifest(legacy)), legacy)
        self.assertEqual(legacy["summary"]["observations_usable"], 60)

    def test_forged_empirical_receipt_rejected_for_training(self):
        from terramind import training_data

        ref = self.acquire()
        report = live_empirical.analyze(self.vault, "noaa_ndbc_temperature", ref)
        verified, counts = training_data.extract_examples(self.vault)
        self.assertEqual(counts["live_empirical"], 1)
        self.assertIn("require review", verified[0]["metadata"]["license"])
        fake = self.vault.manifest(report)
        fake["analysis"]["anomaly_count"] = 1
        self.vault.publish_manifest(fake)
        with self.assertRaises(IntegrityError):
            training_data.extract_examples(self.vault)
