"""Controlled signals validate the engine, not real-world discovery."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
import json
import random
import subprocess
import sys
import tempfile
import unittest

from terramind import eagle_eye as eye, live_empirical
from terramind.vault import Vault, IntegrityError


class EagleEyeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Vault(Path(tmp.name) / "vault")

    def coastal(self, *, station="9414290", missing=(), flagged=(), shift=False):
        current = date(2024, 12, 29)
        start = current - timedelta(days=62)
        t0 = datetime.combine(start, datetime.min.time())
        rows = []
        for k in range(720):
            if k in missing:
                continue
            val = Decimal(10) + (1 if k % 2 else -1)
            if shift and k >= 504:
                val += Decimal("0.8")
            rows.append(
                {
                    "t": (t0 + timedelta(minutes=6 * k)).strftime("%Y-%m-%d %H:%M"),
                    "v": str(val),
                    "s": "0.01",
                    "f": "0,0,0,0",
                    "q": "p" if k in flagged else "v",
                }
            )
        payload = json.dumps(
            {
                "metadata": {"id": station, "name": "TEST", "lat": "37.8", "lon": "-122.4"},
                "data": rows,
            }
        ).encode()
        return live_empirical.acquire(
            self.vault,
            "noaa_coops_water_level",
            today=current,
            fetcher=lambda *args: (payload, {"content-type": "application/json"}),
        )

    def test_subthreshold_coherent_shift_and_replay(self):
        data = self.coastal(shift=True)
        plan = eye.freeze(self.vault, [data])
        ref = eye.run(self.vault, plan)
        result = eye.results(self.vault, ref)
        weak = result["weak_signal"][0]
        self.assertEqual(weak["status"], "SCORED")
        self.assertTrue(any(r["candidate"] == "COHERENT_WEAK_SIGNAL" for r in weak["holdout"]))
        self.assertTrue(all(Decimal(r["max_point_score"]) < 3 for r in weak["holdout"]))
        self.assertEqual(eye.replay(self.vault, ref), ref)
        self.assertEqual(eye.run(self.vault, plan), ref)
        self.assertIn("not independent replication", result["interpretation"])

    def test_missing_and_provisional_are_not_zero(self):
        data = self.coastal(missing=(0, 289, 505), flagged=(1, 290, 506))
        plan = eye.freeze(self.vault, [data])
        report = eye.results(self.vault, eye.run(self.vault, plan))
        self.assertEqual(report["coverage"][0]["expected"], 720)
        self.assertEqual(report["coverage"][0]["eligible"], 714)
        row = report["weak_signal"][0]["holdout"][0]
        self.assertIsNone(row["score"])
        self.assertIsNone(row["candidate"])
        self.assertEqual(row["observed"], 6)

    def test_blindspots_account_for_gaps_and_unscored_holdout(self):
        source = self.coastal(missing=(505, 506))
        plan = eye.freeze(self.vault, [source], scales=(1, 4, 7))
        ref = eye.run(self.vault, plan)
        report = eye.blindspots(self.vault, ref)
        row = report["streams"][0]
        self.assertEqual(row["missing_ticks"], 2)
        self.assertEqual(len(row["missing_ranges"]), 1)
        self.assertGreaterEqual(row["unassessed_holdout_ticks"], 7)
        self.assertEqual(row["assessed_holdout_ticks"] + row["unassessed_holdout_ticks"], 216)

    def test_sparse_and_constant_remain_unresolved(self):
        data = self.coastal(missing=tuple(range(20, 720)))
        plan = eye.freeze(self.vault, [data])
        result = eye.results(self.vault, eye.run(self.vault, plan))
        self.assertEqual(result["weak_signal"][0]["status"], "INSUFFICIENT_TRAINING")
        p = {"bounds": [0, 200, 400, 600], "scales": [1, 4, 8], "tail_rank": "0.1"}
        constant = eye.Series(
            "test", "provider-date", "unit", 0, 600, {i: Decimal(2) for i in range(600)}
        )
        self.assertEqual(eye._weak(constant, p)["status"], "ZERO_TRAINING_DISPERSION")

    def test_trained_lag_frozen_and_negative_holdout_rejected(self):
        rng = random.Random(913)
        n = 1200
        x = {i: Decimal(rng.randrange(-100, 100)) for i in range(n)}
        y = {i + 2: v for i, v in x.items()}
        p = {"bounds": [0, 480, 840, n], "max_lag": 3, "minimum": 30}
        a = eye.Series("a", "provider-date", "u", 0, n, x)
        b = eye.Series("b", "provider-date", "v", 0, n, y)
        strong = eye._pair(a, b, p)
        self.assertEqual(strong["selected_lag"], 2)
        self.assertEqual(strong["status"], "HOLDOUT_SCREEN_SURVIVOR")
        y_bad = {k: v if k < 840 else -v for k, v in y.items()}
        bad = eye._pair(a, eye.Series("b", "provider-date", "v", 0, n, y_bad), p)
        self.assertEqual(bad["training_scores"], strong["training_scores"])
        self.assertEqual(bad["selected_lag"], 2)
        self.assertEqual(bad["status"], "CHALLENGED_OR_UNRESOLVED")

    def test_common_support_does_not_interpolate(self):
        x = {i: Decimal(i) for i in range(100)}
        y = x.copy()
        del y[50]
        rows, possible = eye._difference_rows(x, y, [-2, 0, 2], 10, 90)
        self.assertEqual(possible, 75)
        self.assertEqual(len(rows), possible - 6)
        self.assertTrue(all(10 <= i - 3 and i + 2 < 90 for i in rows))

    def test_cli_replay_and_corrupt_evidence(self):
        source = self.coastal()
        cmd = [sys.executable, "-m", "terramind", "--vault", str(self.vault.root)]
        p = subprocess.check_output(cmd + ["eagle-eye-plan", source], text=True).strip()
        r = subprocess.check_output(cmd + ["eagle-eye-run", p], text=True).strip()
        raw = subprocess.check_output(cmd + ["eagle-eye-results", r], text=True)
        self.assertEqual(json.loads(raw)["sources"], [source])
        self.assertIn(r, subprocess.check_output(cmd + ["eagle-eye-replay", r], text=True))
        m = self.vault.manifest(r)
        fake = b'{"claim":"invented"}\n'
        m["evidence"] = {"sha256": self.vault.put(fake), "bytes": len(fake)}
        forged = self.vault.publish_manifest(m)
        with self.assertRaises(IntegrityError):
            self.vault.verify(forged)
        with self.assertRaises(IntegrityError):
            eye.replay(self.vault, forged)
        with self.assertRaises(IntegrityError):
            eye.freeze(self.vault, [source, source])
        with self.assertRaises(IntegrityError):
            eye.freeze(self.vault, [source], scales=(8, 1))

    def test_private_mode_has_local_commands(self):
        from terramind.private_node import require_local_command

        for command in ("eagle-eye-plan", "eagle-eye-run", "eagle-eye-results", "eagle-eye-replay"):
            require_local_command(command)


if __name__ == "__main__":
    unittest.main()
