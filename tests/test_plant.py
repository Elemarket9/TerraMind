from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from terramind import plant as p
from terramind.vault import Vault, IntegrityError
from terramind.peer import replay_peer, manifest_dependencies
from test_water import fixture

TS = "2026-12-29T10:28:00Z"


class PlantTests(unittest.TestCase):
    def test_exact_balance_and_causal_prefix(self):
        d = date(2020, 1, 1)
        s = p.default_scenario()
        q = p.policy("adaptive", 400, 900, 3, 200)
        a = [(d + timedelta(days=i), 0) for i in range(8)]
        b = a + [(d + timedelta(days=8), 1000)]
        m, trace = p.simulate([a], s, q, True)
        _, long = p.simulate([b], s, q, True)
        self.assertEqual(trace, long[: len(a)])
        self.assertGreater(m["unmet"], 0)
        row = {k: v for k, v in trace[0].items() if k not in ("date", "requested")}
        p.audit_day(row, s, 0, s["soil_capacity"] // 2, 0, trace[0]["requested"])
        bad = deepcopy(row)
        bad["uptake"] += 1
        with self.assertRaises(IntegrityError):
            p.audit_day(bad, s, 0, s["soil_capacity"] // 2, 0, trace[0]["requested"])
        with self.assertRaises(IntegrityError):
            p.simulate([[(d, 0), (d + timedelta(days=2), 0)]], s, q)
        with self.assertRaises(IntegrityError):
            p.simulate([[(d, -1)]], s, q)
        self.assertEqual(
            p.simulate([[(d, 1000)], [(d + timedelta(days=3), 0)]], s, q, True)[1][1]["root_start"],
            s["soil_capacity"] // 2,
        )

    def test_frozen_policies_and_protective_gates(self):
        self.assertEqual(len(p.candidates(42)), 108)
        self.assertEqual(len(list(p.baselines())), 68)
        self.assertEqual(p.candidates(42), p.candidates(42))
        base = {
            "unmet": 100,
            "max_stress_run": 4,
            "stress_days": 6,
            "irrigation": 100,
            "drainage": 100,
        }
        self.assertEqual(p.gates({**base, "unmet": 90}, base, 30000)[0], "PASS")
        self.assertEqual(
            p.gates({**base, "unmet": 90, "irrigation": 101}, base, 30000)[0], "REJECTED"
        )
        self.assertEqual(
            p.gates({**base, "unmet": 90, "stress_days": 7}, base, 30000)[0], "REJECTED"
        )

    def test_source_bound_plan_replay(self):
        with TemporaryDirectory() as td:
            v = Vault(Path(td))
            s = fixture(v, "JA000000001", 2018, 2020)
            training = dict(source=s, start="2018-01-01", end="2018-02-01")
            holdout = [dict(source=s, start="2019-01-01", end="2019-02-01")]
            plan = p.generate(v, training, holdout, 42, created_at=TS)
            self.assertEqual(manifest_dependencies(v.verify(plan)), [s])
            result = p.screen(v, plan)
            final = p.confirm(v, result)
            self.assertEqual(replay_peer(v, final), final)
            self.assertEqual(p.replay(v, result), result)
            r = v.verify(final)
            self.assertEqual(r["lane"], p.LANE)
            self.assertGreater(r["trace"]["count"], 0)
            bad = deepcopy(v.manifest(plan))
            bad["policies"].pop()
            with self.assertRaises(IntegrityError):
                v.publish_manifest(bad)
            with self.assertRaises(IntegrityError):
                p.generate(v, training, [training], 42, created_at=TS)
            fake = deepcopy(v.verify(result))
            if fake["selected"]:
                fake.update(selected=None, verdict="REJECTED")
            else:
                fake.update(selected=p.candidates(42)[0], verdict="SCREENED")
            a = v.publish_manifest(fake)
            with self.assertRaises(IntegrityError):
                p.replay(v, a)

    def test_missing_coverage_rejects_promotion(self):
        with TemporaryDirectory() as td:
            v = Vault(Path(td))
            s = fixture(v, "JA000000001", 2018, 2019, [(2018, 1, i) for i in range(1, 29)])
            plan = p.generate(
                v,
                dict(source=s, start="2018-01-01", end="2018-02-01"),
                [dict(source=s, start="2019-01-01", end="2019-02-01")],
                created_at=TS,
            )
            screen = p.screen(v, plan)
            self.assertEqual(v.verify(screen)["verdict"], "INCONCLUSIVE")
            confirm = p.confirm(v, screen)
            self.assertEqual(v.verify(confirm)["verdict"], "INCONCLUSIVE")
