"""Controlled software tests. Empirical results are documented separately."""

from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from terramind.vault import Vault, IntegrityError
from terramind.invention import (
    PROPOSAL,
    KINDS,
    manual,
    assess_unregistered,
    generate,
    screen,
    confirm,
    replay,
    policy_metrics,
    evaluate_candidate,
    adapter_record,
    telemetry_graph,
    candidate_policies,
    baselines,
    timestamp,
    parse_timestamp,
)
from terramind.peer import manifest_dependencies as dependencies, replay_peer
from test_temporal import fixture

TS = "2026-12-29T09:00:00+00:00"


class InventionTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.v = Vault(Path(self.temp.name))

    def test_iso_timestamp_compatibility_and_timezone_required(self):
        z = "2026-12-29T09:00:00Z"
        explicit = "2026-12-29T09:00:00+00:00"
        self.assertTrue(timestamp(z))
        self.assertEqual(parse_timestamp(z), parse_timestamp(explicit))
        self.assertFalse(timestamp("2026-12-29T09:00:00"))
        self.assertFalse(timestamp("2026-12-29T09:00:00ZZ"))
        self.assertFalse(timestamp(None))

    def proposal(self, kind):
        return {
            "schema": PROPOSAL,
            "type": kind,
            "domains": ["test"],
            "generator": "manual.v1",
            "created_at": TS,
            "seed": 0,
            "question": "A question",
            "claim": "An untested candidate",
            "graph": telemetry_graph(),
            "assumptions": [],
            "prediction": "A measurable outcome",
            "falsification": "Fails test",
            "parameters": {},
            "evidence": [],
            "parents": [],
        }

    def test_all_types_are_inert_and_unknown_validator_never_passes(self):
        for kind in KINDS:
            p = self.proposal(kind)
            address = manual(self.v, p)
            self.assertEqual(manual(self.v, p), address)
            a = assess_unregistered(self.v, address)
            self.assertEqual(self.v.verify(a)["verdict"], "INCONCLUSIVE")
            self.assertEqual(replay_peer(self.v, a), a)
            self.assertEqual(dependencies(self.v.manifest(a)), [address])
            self.assertEqual(self.v.manifest(address)["type"], kind)
        p = self.proposal("MATERIAL")
        p["verdict"] = "PASS"
        with self.assertRaises(IntegrityError):
            manual(self.v, p)
        p = self.proposal("SYSTEM")
        p["parameters"] = {"code": "untrusted executable"}
        with self.assertRaises(IntegrityError):
            manual(self.v, p)

    def test_parent_and_graph_integrity(self):
        p = self.proposal("SYSTEM")
        parent = manual(self.v, p)
        p["claim"] = "Revised candidate"
        p["parents"] = [parent]
        child = manual(self.v, p)
        self.assertNotEqual(parent, child)
        self.assertEqual(dependencies(self.v.verify(child)), [parent])
        p["graph"]["edges"][0]["to"] = "absent"
        with self.assertRaises(IntegrityError):
            manual(self.v, p)
        self.v._path("manifests", parent).unlink()
        with self.assertRaises(FileNotFoundError):
            self.v.verify(child)

    def test_causal_packet_metrics_and_missing_day(self):
        d = date(2020, 1, 1)
        samples = [(d + timedelta(days=i), x) for i, x in enumerate([0, 20, 20, 30])]
        p = {"mode": "delta", "heartbeat": 3, "floor": 15, "multiplier_half": 0}
        self.assertEqual(
            policy_metrics(samples, p),
            {
                "observations": 4,
                "packets": 2,
                "abs_error_sum_tenths": 10,
                "p95_error_tenths": 10,
                "max_age_days": 2,
            },
        )
        self.assertEqual(policy_metrics(samples + [(d + timedelta(days=8), 99)], p)["packets"], 3)
        with self.assertRaises(IntegrityError):
            policy_metrics(samples[::-1], p)
        adaptive = {"mode": "adaptive", "heartbeat": 3, "floor": 5, "multiplier_half": 2}
        prefix = policy_metrics(samples, adaptive)
        # Future readings cannot change past transmissions/errors.
        extended = policy_metrics(samples + [(d + timedelta(days=4), 1000)], adaptive)
        self.assertEqual(extended["packets"], prefix["packets"] + 1)
        self.assertEqual(extended["abs_error_sum_tenths"], prefix["abs_error_sum_tenths"])

    def test_strong_baseline_gate_and_no_false_pass(self):
        plan = {
            "minimum_coverage_ppm": 800000,
            "minimum_savings_ppm": 200000,
            "minimum_gain_ppm": 50000,
        }
        a = {
            "observations": 100,
            "packets": 50,
            "abs_error_sum_tenths": 80,
            "p95_error_tenths": 5,
            "max_age_days": 2,
        }
        b = {
            "policy": {"mode": "delta", "heartbeat": 3, "floor": 10, "multiplier_half": 0},
            "metrics": {**a, "abs_error_sum_tenths": 100},
        }
        self.assertEqual(evaluate_candidate(a, [b], plan, 100)[0], "PASS")
        self.assertEqual(evaluate_candidate(a, [b], plan, 200)[0], "INCONCLUSIVE")
        self.assertEqual(evaluate_candidate({**a, "packets": 90}, [b], plan, 100)[0], "REJECTED")
        self.assertEqual(
            evaluate_candidate(a, [{**b, "metrics": {**a, "abs_error_sum_tenths": 0}}], plan, 100)[
                0
            ],
            "REJECTED",
        )
        self.assertEqual(
            evaluate_candidate({**a, "p95_error_tenths": 6}, [b], plan, 100)[0], "REJECTED"
        )
        self.assertEqual(
            evaluate_candidate({**a, "max_age_days": 3}, [b], plan, 100)[0], "REJECTED"
        )
        self.assertEqual(evaluate_candidate(a, [], plan, 100)[0], "INCONCLUSIVE")

    def test_full_frozen_campaign_replay_and_false_screen_rejected(self):
        source = fixture(self.v, "JA000000001", 2018, 2020)
        other = fixture(self.v, "JA000000002", 2018, 2020, offset=10)
        train = {"source": source, "start": "2018-01-01", "end": "2019-01-01"}
        hold = [
            {"source": source, "start": "2019-01-01", "end": "2020-01-01"},
            {"source": other, "start": "2019-01-01", "end": "2020-01-01"},
        ]
        p = generate(self.v, train, hold, created_at=TS, seed=19)
        m = self.v.verify(p)
        self.assertEqual(len(m["candidates"]), len(list(candidate_policies())))
        self.assertEqual(len(list(baselines())), 314)
        self.assertEqual(generate(self.v, train, hold, created_at=TS, seed=19), p)
        self.assertEqual(set(dependencies(m)), set(m["candidates"] + [source, other]))
        s = screen(self.v, p)
        self.assertEqual(replay(self.v, s), s)
        c = confirm(self.v, s)
        self.assertEqual(replay_peer(self.v, c), c)
        result = self.v.verify(c)
        rows = [json.loads(r) for r in self.v.get(result["rows"]["sha256"]).splitlines()]
        self.assertEqual(len([r for r in rows if "candidate" in r]), 2)
        sm = self.v.manifest(s)
        altered = deepcopy(sm)
        altered.update(selected=m["candidates"][-1], verdict="SCREENED")
        if altered == sm:
            altered.update(selected=None, verdict="REJECTED")
        forged = self.v.publish_manifest(altered)
        with self.assertRaises(IntegrityError):
            confirm(self.v, forged)
        with self.assertRaises(IntegrityError):
            replay(self.v, forged)
        cut = deepcopy(m)
        cut["candidates"].pop()
        broken = self.v.publish_manifest(cut)
        with self.assertRaises(IntegrityError):
            self.v.verify(broken)
        with self.assertRaises(IntegrityError):
            generate(self.v, train, [train], created_at=TS)
        same_station = fixture(self.v, "JA000000001", 2018, 2021)
        with self.assertRaises(IntegrityError):
            generate(self.v, train, [{**train, "source": same_station}], created_at=TS)

    def test_adapter_preserves_original_verdict_and_limits(self):
        source = "a" * 64
        m = {"schema": "terramind.symbolic-challenge.v1", "verdict": "no_complex_formula_selected"}
        self.assertEqual(adapter_record(source, m)["verdict"], "INCONCLUSIVE")
        m["verdict"] = "criteria_not_met"
        self.assertEqual(adapter_record(source, m)["verdict"], "REJECTED")
        m = {"schema": "terramind.dream-challenge.v1", "verdict": "survives_registered_checks"}
        self.assertEqual(adapter_record(source, m)["type"], "THEORY")
        self.assertEqual(adapter_record(source, m)["verdict"], "CONFIRMED_RETROSPECTIVE")
        with self.assertRaises(IntegrityError):
            adapter_record(source, {"schema": "unverified", "verdict": "PASS"})


if __name__ == "__main__":
    unittest.main()
