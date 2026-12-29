"""Controlled follow-up fixtures; no real-world discovery is claimed."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import random
import subprocess
import sys
import unittest

from terramind import eagle_eye as eye, eagle_followup as follow, solar, live_empirical
from terramind.vault import Vault, IntegrityError, digest


class EagleFollowupTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.v = Vault(Path(temp.name) / "vault")

    def source(self, provider, raw, label):
        s = solar.SOURCES[provider]
        return solar.decode_solar(
            self.v,
            self.v.publish_manifest(
                {
                    "schema": "terramind.acquisition.v1",
                    "acquisition_id": digest(raw + label.encode())[:32],
                    "started_at": "2026-12-29T00:00:00Z",
                    "acquired_at": "2026-12-29T00:00:01Z",
                    "origin": "https",
                    "metadata_origin": "operator_supplied",
                    "source_uri": s["url"],
                    "provider": provider,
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
            ),
        )

    def solar_pair(self, start, n, seed, invert=False):
        rng = random.Random(seed)
        values = [rng.randrange(100) for _ in range(n + 4)]
        spot = []
        flux = [
            "fluxdate fluxtime fluxjulian fluxcarrington fluxobsflux fluxadjflux fluxursi",
            "-- -- -- -- -- -- --",
        ]
        for i in range(n):
            d = start + timedelta(days=i)
            s = values[i + 2]
            f = values[i] if not invert else 100 - values[i]
            spot.append(f"{d.year};{d.month};{d.day};{d.year}.0;{s};1.0;5;1")
            flux.append(f"{d:%Y%m%d} 200000 2450000.0 2000.0 {f + 90}.0 {f + 80}.0 {f + 70}.0")
        label = f"{start}-{seed}-{invert}"
        return [
            self.source("WDC-SILSO", ("\n".join(spot) + "\n").encode(), label),
            self.source("NRCan-DRAO", ("\n".join(flux) + "\n").encode(), label),
        ]

    def prior_pair(self):
        start = date(2008, 1, 1)
        refs = self.solar_pair(start, 1200, 913)
        discovery = eye.run(self.v, eye.freeze(self.v, refs))
        evidence = eye.results(self.v, discovery)
        index = next(i for i, q in enumerate(evidence["research_questions"]) if "identities" in q)
        stop = start + timedelta(days=1200)
        return discovery, index, stop, refs

    def coastal(self, current, signal_start=None, sparse=False):
        begin = datetime.combine(current - timedelta(days=62), datetime.min.time())
        rows = []
        for k in range(720):
            if sparse and k >= 80:
                continue
            val = Decimal(10) + (1 if k % 2 else -1)
            if signal_start is not None and signal_start <= k < signal_start + 8:
                val += Decimal("0.8")
            rows.append(
                {
                    "t": (begin + timedelta(minutes=6 * k)).strftime("%Y-%m-%d %H:%M"),
                    "v": str(val),
                    "s": "0.010",
                    "f": "0,0,0,0",
                    "q": "v",
                }
            )
        raw = json.dumps(
            {
                "metadata": {"id": "9414290", "name": "Test", "lat": "37.8", "lon": "-122.4"},
                "data": rows,
            }
        ).encode()
        return live_empirical.acquire(
            self.v,
            "noaa_coops_water_level",
            today=current,
            fetcher=lambda *args: (raw, {"content-type": "application/json"}),
        )

    def test_frozen_lag_survives_then_counterexample_refutes(self):
        discovery, index, stop, refs = self.prior_pair()
        plan = follow.freeze(self.v, discovery, index, stop.toordinal(), stop.toordinal() + 400)
        future = self.solar_pair(stop, 400, 142)
        result = follow.run(self.v, plan, future)
        out = follow.results(self.v, result)["result"]
        self.assertEqual(out["status"], "LAG_REOBSERVED")
        self.assertTrue(all(h["passed"] for h in out["halves"]))
        self.assertEqual(follow.replay(self.v, result), result)
        bad = follow.run(self.v, plan, self.solar_pair(stop, 400, 142, invert=True))
        self.assertEqual(
            follow.results(self.v, bad)["result"]["status"], "LAG_NOT_SUPPORTED_IN_FOLLOWUP"
        )
        self.assertEqual(follow.results(self.v, bad)["result"]["frozen_lag"], out["frozen_lag"])
        with self.assertRaises(ValueError):
            follow.run(self.v, plan, refs)

    def test_no_overlap_no_changed_window_and_no_identity_swap(self):
        discovery, index, stop, _ = self.prior_pair()
        with self.assertRaises(IntegrityError):
            follow.freeze(self.v, discovery, index, stop.toordinal() - 1, stop.toordinal() + 400)
        p = follow.freeze(self.v, discovery, index, stop.toordinal(), stop.toordinal() + 400)
        short = self.solar_pair(stop, 300, 7)
        with self.assertRaises(IntegrityError):
            follow.run(self.v, p, short)
        with self.assertRaises(IntegrityError):
            follow.run(self.v, p, [short[0], short[0]])
        with self.assertRaises(IntegrityError):
            follow.freeze(self.v, discovery, 9999, stop.toordinal(), stop.toordinal() + 400)

    def test_new_manifest_with_identical_raw_measurements_is_not_new_evidence(self):
        discovery, index, stop, refs = self.prior_pair()
        plan = follow.freeze(self.v, discovery, index, stop.toordinal(), stop.toordinal() + 400)
        copies = []
        for ref in refs:
            m = self.v.manifest(ref)
            acquisition = self.v.manifest(m["source_acquisition"])
            acquisition["acquisition_id"] = "b" * 32
            copied = solar.decode_solar(self.v, self.v.publish_manifest(acquisition))
            self.assertNotEqual(ref, copied)
            copies.append(copied)
        with self.assertRaisesRegex(IntegrityError, "new source bytes"):
            follow.run(self.v, plan, copies)

    def test_weak_recurrence_and_missingness(self):
        current = date(2024, 12, 29)
        earlier = self.coastal(current, 504)
        report = eye.run(self.v, eye.freeze(self.v, [earlier]))
        questions = eye.results(self.v, report)["research_questions"]
        index = next(i for i, q in enumerate(questions) if q["kind"] == "COHERENT_WEAK_SIGNAL")
        start = eye.load(self.v, earlier).stop
        plan = follow.freeze(self.v, report, index, start, start + 720)
        future = current + timedelta(days=3)
        hit = follow.run(self.v, plan, [self.coastal(future, 80)])
        self.assertEqual(follow.results(self.v, hit)["result"]["status"], "RECURRENCE_OBSERVED")
        absent = follow.run(self.v, plan, [self.coastal(future)])
        self.assertEqual(
            follow.results(self.v, absent)["result"]["status"], "NO_RECURRENCE_IN_ELIGIBLE_WINDOW"
        )
        sparse = follow.run(self.v, plan, [self.coastal(future, sparse=True)])
        self.assertEqual(
            follow.results(self.v, sparse)["result"]["status"], "INSUFFICIENT_FOLLOWUP"
        )

    def test_autonomous_queue_restarts_and_never_reschedules_missed_window(self):
        from terramind import service, dossier

        current = date(2024, 12, 29)
        earlier = self.coastal(current, 504)
        report = eye.run(self.v, eye.freeze(self.v, [earlier]))
        self.v.root.chmod(0o700)
        with service.state(self.v) as db:
            service._advance_eye_followups(self.v, db, earlier, report)
            service._advance_eye_followups(self.v, db, earlier, report)
            rows = db.execute("SELECT * FROM eagle_followups").fetchall()
            self.assertEqual(len(rows), 1)
            plan = rows[0]["plan"]
            self.assertEqual(rows[0]["state"], "WAITING")
        later = self.coastal(current + timedelta(days=3), 80)
        later_report = eye.run(self.v, eye.freeze(self.v, [later]))
        with service.state(self.v) as db:
            service._advance_eye_followups(self.v, db, later, later_report)
            done = db.execute("SELECT * FROM eagle_followups WHERE plan=?", (plan,)).fetchone()
            self.assertEqual(done["state"], "COMPLETE")
            self.assertEqual(
                follow.results(self.v, done["result"])["result"]["status"], "RECURRENCE_OBSERVED"
            )
            # A second call cannot replace the result or duplicate a plan.
            service._advance_eye_followups(self.v, db, later, later_report)
            self.assertEqual(
                db.execute("SELECT result FROM eagle_followups WHERE plan=?", (plan,)).fetchone()[
                    0
                ],
                done["result"],
            )
        self.assertTrue(
            any(
                j["plan"] == plan and j["state"] == "COMPLETE"
                for j in service.status(self.v)["eagle_followups"]
            )
        )
        self.assertIn(
            "EAGLE EYE later-observation challenges", dossier.render_markdown(dossier.build(self.v))
        )

    def test_queue_missed_window_remains_visible(self):
        from terramind import service

        current = date(2024, 12, 29)
        earlier = self.coastal(current, 504)
        report = eye.run(self.v, eye.freeze(self.v, [earlier]))
        self.v.root.chmod(0o700)
        with service.state(self.v) as db:
            service._advance_eye_followups(self.v, db, earlier, report)
            plan = db.execute("SELECT plan FROM eagle_followups").fetchone()[0]
        late = self.coastal(current + timedelta(days=4))
        late_report = eye.run(self.v, eye.freeze(self.v, [late]))
        with service.state(self.v) as db:
            service._advance_eye_followups(self.v, db, late, late_report)
            row = db.execute(
                "SELECT state,result FROM eagle_followups WHERE plan=?", (plan,)
            ).fetchone()
            self.assertEqual((row["state"], row["result"]), ("WINDOW_MISSED", None))

    def test_cli_and_tampered_report(self):
        discovery, index, stop, _ = self.prior_pair()
        cmd = [sys.executable, "-m", "terramind", "--vault", str(self.v.root)]
        plan = subprocess.check_output(
            cmd
            + [
                "eagle-followup-plan",
                discovery,
                str(index),
                str(stop.toordinal()),
                str(stop.toordinal() + 400),
            ],
            text=True,
        ).strip()
        r = subprocess.check_output(
            cmd + ["eagle-followup-run", plan, *self.solar_pair(stop, 400, 12)], text=True
        ).strip()
        self.assertIn(r, subprocess.check_output(cmd + ["eagle-followup-replay", r], text=True))
        m = self.v.manifest(r)
        fake = b'{"status":"fabricated"}\n'
        m["evidence"] = {"sha256": self.v.put(fake), "bytes": len(fake)}
        with self.assertRaises(IntegrityError):
            follow.replay(self.v, self.v.publish_manifest(m))


if __name__ == "__main__":
    unittest.main()
