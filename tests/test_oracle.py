"""Forecast mechanics and no-future-leakage checks on isolated fixtures."""

from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
import importlib.util
import math

from terramind.vault import Vault, digest
from terramind.solar import decode_solar, SOURCES
from terramind.oracle import (
    fit_oracle,
    evaluate,
    evaluate_adaptive,
    _issue,
    resolve,
    replay_oracle,
    features,
    quantile_radius,
    metrics,
    rolling_error_history,
    rolling_radii,
)

SCIENCE = importlib.util.find_spec("numpy") is not None


@unittest.skipUnless(SCIENCE, "ORACLE optional NumPy")
class OracleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.v = Vault(Path(self.tmp.name))

    def source(self, end, acquired, alter_after=None):
        start = date(2004, 10, 28)
        rows = [
            "fluxdate fluxtime fluxjulian fluxcarrington fluxobsflux fluxadjflux fluxursi",
            "-- -- -- -- -- -- --",
        ]
        for i in range((end - start).days + 1):
            day = start + timedelta(days=i)
            value = 100.0 + 10 * math.sin(i / 4.3) + 2 * math.cos(i / 17)
            if alter_after and day >= alter_after:
                value += 100.0
            rows.append(f"{day:%Y%m%d} 200000 2450000 2000 {value:.4f} {value:.4f} {value:.4f}")
        raw = ("\n".join(rows) + "\n").encode()
        source = self.v.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": digest(raw + acquired.encode())[:32],
                "started_at": acquired,
                "acquired_at": acquired,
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
        return decode_solar(self.v, source)

    def fit(self, source):
        return fit_oracle(
            self.v,
            source,
            "2007-01-01",
            "2010-01-01",
            "2011-01-01",
            "2012-01-01",
            horizons=(1, 7),
            minimum=30,
        )

    def test_selection_calibration_and_future_mutation(self):
        a = self.source(date(2014, 12, 31), "2014-12-31T21:00:00Z")
        b = self.source(date(2014, 12, 31), "2014-12-31T21:00:00Z", date(2012, 1, 1))
        x, y = self.fit(a), self.fit(b)
        self.assertEqual(self.v.verify(x)["models"], self.v.verify(y)["models"])
        self.assertEqual(replay_oracle(self.v, x), x)
        result = evaluate(self.v, x, a, "2015-01-01")
        adaptive = evaluate_adaptive(
            self.v, x, a, "2015-01-01", window_days=180, minimum_resolved=60
        )
        self.assertEqual(replay_oracle(self.v, result), result)
        self.assertEqual(replay_oracle(self.v, adaptive), adaptive)
        self.assertGreater(self.v.verify(adaptive)["reports"]["1"]["matched"], 500)
        with self.assertRaises(ValueError):
            evaluate(self.v, x, a, "2011-01-01")

    def test_prospective_issuance_and_later_resolution(self):
        a = self.source(date(2014, 12, 31), "2014-12-31T21:00:00Z")
        m = self.fit(a)
        f = _issue(self.v, m, a, "2015-01-01T08:00:00Z", 180, 60)
        self.assertEqual(replay_oracle(self.v, f), f)
        rows = self.v.verify(f)["forecasts"]
        self.assertEqual([r["target"] for r in rows], ["2015-01-01", "2015-01-07"])
        with self.assertRaises(ValueError):
            resolve(self.v, f, a)
        b = self.source(date(2015, 1, 7), "2015-01-07T21:00:00Z")
        report = resolve(self.v, f, b)
        self.assertEqual(replay_oracle(self.v, report), report)
        self.assertEqual(
            [r["status"] for r in self.v.verify(report)["results"]], ["observed", "observed"]
        )
        with self.assertRaises(ValueError):
            _issue(self.v, m, b, "2015-01-01T08:00:00Z")

    def test_only_resolved_targets_enter_rolling_radius(self):
        start = date(2010, 1, 1)
        data = {start + timedelta(days=i): float(i % 19) for i in range(1500)}
        origin = start + timedelta(days=1400)
        model = {
            "intercept": 0.0,
            "means": [0.0] * 8,
            "scales": [1.0] * 8,
            "coefficients": [0.0] * 8,
        }
        h1 = rolling_error_history(
            data, {"ridge": model}, 7, start + timedelta(days=1100), start + timedelta(days=1500)
        )
        changed = {d: v if d <= origin else v + 9999 for d, v in data.items()}
        h2 = rolling_error_history(
            changed, {"ridge": model}, 7, start + timedelta(days=1100), start + timedelta(days=1500)
        )
        self.assertEqual(
            rolling_radii(h1, origin, 180, 60, 0.1), rolling_radii(h2, origin, 180, 60, 0.1)
        )
        self.assertEqual(features(data, origin, 7), features(changed, origin, 7))
        self.assertEqual(quantile_radius(list(range(10)), 0.2), 8)
        self.assertAlmostEqual(metrics([0.0], [2.0], 1.0, 0.1)["mean_interval_score"], 22.0)


if __name__ == "__main__":
    unittest.main()
