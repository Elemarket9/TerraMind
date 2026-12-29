"""Controlled software and conservation tests, distinct from the public rainfall benchmark."""

from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import calendar
import json
import unittest

from terramind.ghcn import ingest
from terramind.vault import Vault, IntegrityError
from terramind.water import (
    audit_day,
    simulate,
    policy,
    reserve_ml,
    candidate_policies,
    baseline_policies,
    default_scenario,
    generate,
    screen,
    confirm,
    replay,
    partition,
    gates,
    variants,
)
from terramind.invention import replay as invention_replay
from terramind.peer import manifest_dependencies, replay_peer

TS = "2026-12-29T09:00:00+00:00"


def fixture(vault, station, first, last, missing=()):
    meta = f"{station} {35.0:8.4f} {139.0:9.4f} {10.0:6.1f}    {'TEST LOCATION':30s}".encode()
    lines = []
    for year in range(first, last + 1):
        for month in range(1, 13):
            cells = []
            for day in range(1, 32):
                if day > calendar.monthrange(year, month)[1] or (year, month, day) in missing:
                    cells.append("-9999   ")
                else:
                    rain = 0 if day % 5 else (month + day) * 3
                    cells.append(f"{rain:5d}  A")
            lines.append(f"{station}{year}{month:02d}PRCP" + "".join(cells))
    return ingest(vault, station, meta, ("\n".join(lines) + "\n").encode(), b"fixture")


class WaterTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.v = Vault(Path(self.temp.name))
        self.s = {
            "catchment_m2": 1,
            "tank_liters": 10,
            "capture_permille": 800,
            "priority_liters": 2,
            "flex_liters": 3,
            "deadline_days": 1,
        }

    def test_exact_capture_storage_demand_and_expiry(self):
        d = date(2020, 1, 1)
        metrics, rows = simulate(
            [[(d, 100), (d + timedelta(days=1), 0), (d + timedelta(days=2), 50)]],
            self.s,
            policy("static", 0),
            True,
        )
        self.assertEqual(metrics["rain_ml"], 15000)
        self.assertEqual(metrics["captured_ml"], 12000)
        self.assertEqual(metrics["capture_loss_ml"], 3000)
        self.assertEqual(metrics["priority_served_ml"], 6000)
        self.assertEqual(metrics["flex_served_ml"], 6000)
        self.assertEqual(metrics["flex_unmet_ml"], 3000)
        self.assertEqual(metrics["ending_storage_ml"], 0)
        self.assertEqual(rows[0]["end_ml"], 3000)
        self.assertEqual(rows[1]["queue_end_ml"], 2000)
        bad = deepcopy(rows[0])
        bad["end_ml"] += 1
        with self.assertRaises(IntegrityError):
            audit_day(bad, 10000, 2000, 3000)
        bad = deepcopy(rows[0])
        bad["flex_served_ml"] = -1
        with self.assertRaises(IntegrityError):
            audit_day(bad, 10000, 2000, 3000)
        with self.assertRaises(IntegrityError):
            audit_day(rows[0], 10000, 2000, 3000, 20000, 800)

    def test_overflow_and_missing_days_never_create_storage(self):
        d = date(2020, 1, 1)
        m, r = simulate(
            [[(d, 300)], [(d + timedelta(days=3), 0)]], self.s, policy("static", 0), True
        )
        self.assertEqual(r[0]["overflow_ml"], 14000)
        self.assertEqual(r[1]["start_ml"], 0)
        self.assertEqual(r[1]["priority_unmet_ml"], 2000)
        self.assertEqual(m["ending_storage_ml"], 5000)
        with self.assertRaises(IntegrityError):
            simulate([[(d, 100), (d + timedelta(days=2), 0)]], self.s, policy("static", 0))

    def test_causal_reserve_sensitivity_and_performance_gate(self):
        p = policy("adaptive", 100, 300, 3, 10)
        self.assertEqual(reserve_ml(10000, p, [100]), 4000)
        self.assertEqual(reserve_ml(10000, p, [100, 100, 100]), 1000)
        self.assertEqual(reserve_ml(10000, p, [0, 0, 0]), 4000)
        v = dict(variants(self.s))
        self.assertLess(v["reduced_capture"]["capture_permille"], self.s["capture_permille"])
        self.assertGreater(v["higher_demand"]["priority_liters"], self.s["priority_liters"])
        b = {
            "metrics": {
                "priority_unmet_ml": 100,
                "max_priority_shortage_run": 2,
                "total_unmet_ml": 1000,
                "overflow_ml": 200,
            }
        }
        a = {**b["metrics"], "total_unmet_ml": 900}
        self.assertEqual(gates(a, b, 30000)[0], "PASS")
        self.assertEqual(gates({**a, "priority_unmet_ml": 101}, b, 30000)[0], "REJECTED")
        self.assertEqual(gates({**a, "overflow_ml": 201}, b, 30000)[0], "REJECTED")
        self.assertEqual(gates({**a, "total_unmet_ml": 990}, b, 30000)[0], "REJECTED")

    def test_frozen_plan_screen_holdout_replay_and_tamper(self):
        s = fixture(self.v, "JA000000001", 2018, 2020)
        other = fixture(self.v, "JA000000002", 2018, 2020)
        tr = {"source": s, "start": "2018-01-01", "end": "2018-04-01"}
        ho = [
            {"source": s, "start": "2019-01-01", "end": "2019-04-01"},
            {"source": other, "start": "2019-01-01", "end": "2019-04-01"},
        ]
        pid = generate(self.v, tr, ho, created_at=TS)
        p = self.v.verify(pid)
        self.assertEqual(len(p["candidates"]), 108)
        self.assertEqual(len(list(candidate_policies())), 108)
        self.assertEqual(len(list(baseline_policies())), 77)
        self.assertEqual(set(manifest_dependencies(p)), set(p["candidates"] + [s, other]))
        sid = screen(self.v, pid)
        self.assertEqual(replay(self.v, sid), sid)
        cid = confirm(self.v, sid)
        self.assertEqual(invention_replay(self.v, cid), cid)
        self.assertEqual(replay_peer(self.v, cid), cid)
        c = self.v.verify(cid)
        self.assertGreater(c["trace"]["count"], 0)
        self.assertEqual(c["trace"]["count"], 3 * 2 * 90)
        rows = [json.loads(r) for r in self.v.get(c["rows"]["sha256"]).splitlines()]
        self.assertEqual(len([r for r in rows if "candidate" in r]), 6)
        fake = deepcopy(self.v.manifest(sid))
        if fake["selected"]:
            fake.update(selected=None, verdict="REJECTED")
        else:
            fake.update(selected=p["candidates"][0], verdict="SCREENED")
        forged = self.v.publish_manifest(fake)
        with self.assertRaises(IntegrityError):
            confirm(self.v, forged)
        with self.assertRaises(IntegrityError):
            replay(self.v, forged)
        with self.assertRaises(IntegrityError):
            generate(self.v, tr, [tr], created_at=TS)

    def test_missing_days_omit_short_segments_and_keep_coverage(self):
        missing = ((2018, 1, 5), (2018, 1, 20))
        s = fixture(self.v, "JA000000001", 2018, 2018, missing)
        _, days, segments = partition(
            self.v, {"source": s, "start": "2018-01-01", "end": "2018-02-01"}, 7
        )
        self.assertEqual(days, 31)
        self.assertEqual([len(seg) for seg in segments], [14, 11])
        self.assertEqual(sum(map(len, segments)), 25)


if __name__ == "__main__":
    unittest.main()
