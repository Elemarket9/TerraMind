"""Synthetic source-shaped fixtures exercise logic, not scientific discovery."""

from datetime import date, timedelta
import json
from pathlib import Path
import random
import tempfile
import unittest

from terramind.vault import Vault, canonical, digest, IntegrityError
from terramind.solar import SOURCES, decode_solar, replay_solar, flux_rows, silso_rows
from terramind.challenger import (
    register_plan,
    challenge,
    replay_challenge,
    validate_plan,
    partition,
)
from decimal import Decimal


class ChallengerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.v = Vault(Path(self.tmp.name))

    def acquisition(self, provider, payload):
        return self.v.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": digest(payload)[:32],
                "started_at": "2026-01-01T00:00:00Z",
                "acquired_at": "2026-01-01T00:00:00Z",
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "source_uri": SOURCES[provider]["url"],
                "provider": provider,
                "dataset_version": "fixture",
                "format": "text",
                "rights": "fixture-only",
                "processing_level": "fixture",
                "content_type": "text/plain",
                "etag": "",
                "last_modified": "",
                "expected_sha256": None,
                "byte_size": len(payload),
                "sha256": self.v.put(payload),
            }
        )

    def plan(self, direction=1):
        return {
            "schema": "terramind.challenge-plan.v1",
            "algorithm": "challenger.daily-association.v1",
            "question": "Does a controlled test association survive?",
            "left_id": "silso-daily-sunspot-v2",
            "right_id": "penticton-adjusted-f107-2000utc",
            "start": "2005-01-01",
            "split": "2008-01-01",
            "end": "2011-01-01",
            "direction": direction,
            "minimum_pairs": 90,
            "minimum_coverage": "0.8",
            "minimum_level_rho": "0.5",
            "minimum_difference_rho": "0.1",
            "minimum_control_margin": "0.1",
            "control_shifts": [-30, 30],
            "minimum_year_blocks": 1,
            "minimum_year_fraction": "0.75",
            "study_kind": "retrospective_exploratory",
        }

    def series(self):
        rng = random.Random(137)
        start = date(2005, 1, 1)
        end = date(2011, 1, 1)
        spots = []
        flux = [
            "fluxdate fluxtime fluxjulian fluxcarrington fluxobsflux fluxadjflux fluxursi",
            "-- -- -- -- -- -- --",
        ]
        for i in range((end - start).days):
            d = start + timedelta(days=i)
            s = rng.randrange(0, 100)
            spots.append(f"{d.year};{d.month};{d.day};{d.year}.0;{s};1.0;5;1")
            flux.append(f"{d:%Y%m%d} 200000 2450000.0 2000.0 {s + 90}.0 {s + 80}.0 {s + 70}.0")
        a = decode_solar(self.v, self.acquisition("WDC-SILSO", ("\n".join(spots) + "\n").encode()))
        b = decode_solar(self.v, self.acquisition("NRCan-DRAO", ("\n".join(flux) + "\n").encode()))
        return a, b

    def test_eagle_eye_cross_source_solar_screen(self):
        from terramind import eagle_eye

        a, b = self.series()
        plan = eagle_eye.freeze(self.v, [a, b])
        ref = eagle_eye.run(self.v, plan)
        evidence = eagle_eye.results(self.v, ref)
        pair = evidence["associations"][0]
        self.assertEqual(pair["selected_lag"], 0)
        self.assertEqual(pair["status"], "HOLDOUT_SCREEN_SURVIVOR")
        self.assertEqual(
            evidence["research_questions"][-1]["status"], "AWAITING_INDEPENDENT_CHALLENGER"
        )
        self.assertEqual(eagle_eye.replay(self.v, ref), ref)

    def test_solar_duplicate_and_provisional_are_excluded(self):
        rows = list(silso_rows(b"2020;01;01;2020.001;0;1.0;5;1\n2020;01;02;2020.004;44;1.0;5;0\n"))
        self.assertTrue(rows[0]["usable"])
        self.assertFalse(rows[1]["usable"])
        flux = b"fluxdate fluxtime fluxjulian fluxcarrington fluxobsflux fluxadjflux fluxursi\n-- -- -- -- -- -- --\n20200101 200000 2450000 2000 100 105 90\n20200101 200000 2450000 2000 101 106 91\n20200102 170000 2450001 2000 100 105 90\n"
        out = list(flux_rows(flux))
        self.assertEqual(len(out), 1)
        self.assertFalse(out[0]["usable"])
        self.assertIsNone(out[0]["value"])
        self.assertEqual(len(out[0]["observations"]), 2)
        with self.assertRaises(IntegrityError):
            list(silso_rows(b"2020;01;01;2020.001;0;1.0;5;1\n2020;01;01;2020.001;0;1.0;5;1\n"))

    def test_registered_challenge_refutes_wrong_sign_and_replays(self):
        plan = register_plan(self.v, self.plan())
        a, b = self.series()
        report = challenge(self.v, plan, a, b)
        m = self.v.verify(report)
        self.assertEqual(m["verdict"], "survives_registered_checks")
        self.assertEqual(replay_solar(self.v, a), a)
        self.assertEqual(replay_challenge(self.v, report), report)
        reverse = register_plan(self.v, self.plan(-1))
        bad = self.v.verify(challenge(self.v, reverse, a, b))
        self.assertEqual(bad["verdict"], "criteria_not_met")
        with self.assertRaises(ValueError):
            challenge(self.v, plan, b, a)
        # Forging a new hash does not validate a fabricated derived value.
        original = self.v.manifest(a)
        rows = list(map(json.loads, self.v.get(original["rows"]["sha256"]).splitlines()))
        rows[0]["value"] = "999999"
        original["rows"]["sha256"] = self.v.put(b"".join(canonical(r) for r in rows))
        forged = self.v.publish_manifest(original)
        with self.assertRaises(IntegrityError):
            challenge(self.v, plan, forged, b)

    def test_no_cross_partition_or_missing_date_bridging(self):
        p = self.plan()
        lo = date(2008, 1, 1)
        hi = date(2009, 1, 1)
        x = {lo + timedelta(days=i): Decimal(i) for i in range(365)}
        y = dict(x)
        x.pop(lo + timedelta(days=100))
        r, days = partition(x, y, lo, hi, p, "holdout")
        self.assertNotIn(lo + timedelta(days=100), days)
        self.assertNotIn(lo + timedelta(days=101), days)
        self.assertGreaterEqual(days[0], lo + timedelta(days=31))
        self.assertLess(days[-1], hi - timedelta(days=30))
        c = {a["test"]: a["status"] for a in r["checks"]}
        self.assertEqual(c["first_difference"], "insufficient")  # constant differences
        with self.assertRaises(ValueError):
            validate_plan(dict(p, control_shifts=[1, 30]))

    def test_low_coverage_abstains(self):
        p = self.plan()
        lo = date(2008, 1, 1)
        hi = date(2009, 1, 1)
        x = {lo + timedelta(days=i): Decimal(i) for i in range(40)}
        r, dates = partition(x, x, lo, hi, p, "holdout")
        self.assertEqual(dates, [])
        self.assertEqual(r["checks"][0]["status"], "insufficient")


if __name__ == "__main__":
    unittest.main()
