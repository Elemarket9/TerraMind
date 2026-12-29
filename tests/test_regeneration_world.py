from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from terramind import regeneration_world as rw
from terramind.vault import Vault, IntegrityError
from terramind.worlds import definition, create, generate, challenge, replay
from terramind.peer import replay_peer

TS = "2026-12-29T10:53:00Z"


class RegenerationWorldTests(unittest.TestCase):
    def test_safe_fixed_capacity_and_prefix(self):
        e = rw.environment("central_damage", 17, 60)
        p = rw.candidates(17)[0]
        m, rows = rw.simulate(e, p, True)
        self.assertEqual(m["steps"], 60)
        self.assertTrue(all(r["intact_after"] + len(r["damaged_after"]) == rw.SIZE for r in rows))
        self.assertEqual(rw.simulate(e[:30], p, True)[1], rows[:30])
        with self.assertRaises(IntegrityError):
            rw.independent_audit({}, [], 2, [[0, 1]], {}, 0)
        with self.assertRaises(IntegrityError):
            rw.independent_audit({}, [0], 0, [[0, 1]], {}, 0)
        with self.assertRaises(IntegrityError):
            rw.simulate([([1000], 1)], p)
        self.assertEqual(len(rw.candidates(17)), 64)
        self.assertEqual(rw.candidates(17), rw.candidates(17))

    def test_world_distinguishes_feasibility_and_perfect_repair(self):
        with TemporaryDirectory() as td:
            v = Vault(Path(td))
            p = {"profile": "resource_scarcity", "policy": rw.candidates(17)[0]}
            w = definition(rw.MODEL, p, rw.protocol(), {"kind": "bounded_feasibility"}, TS)
            a = challenge(v, create(v, w))
            m = v.verify(a)
            self.assertEqual(m["verdict"], "SIMULATION_SUPPORTED")
            self.assertEqual(m["evidence_kind"], "MODEL_GENERATED_NOT_OBSERVATION")
            self.assertGreater(m["metrics"]["metrics"]["final_damage"], 0)
            self.assertEqual(replay_peer(v, a), a)
            w["claim"] = {"kind": "perfect_recovery"}
            self.assertEqual(
                v.verify(challenge(v, create(v, w)))["verdict"], "CONTRADICTED_IN_SCOPE"
            )
            w["lane"] = "FIRST_PRINCIPLES"
            with self.assertRaises(IntegrityError):
                create(v, w)

    def test_campaign_and_forged_results(self):
        with TemporaryDirectory() as td:
            v = Vault(Path(td))
            c = generate(v, rw.MODEL, 20261229, TS)
            a = challenge(v, c)
            m = v.verify(a)
            results = [v.verify(x) for x in m["reports"]]
            self.assertEqual(len(results), 11)
            self.assertEqual(
                sum(
                    r["verdict"] == "SIMULATION_SUPPORTED"
                    and r["metrics"].get("claim_scope") == "bounded_feasibility"
                    for r in results
                ),
                9,
            )
            self.assertEqual(results[-1]["metrics"]["candidates"], 64)
            self.assertEqual(replay(v, a), a)
            f = deepcopy(results[-1])
            f["metrics"]["candidates"] = 1000
            with self.assertRaises(IntegrityError):
                replay(v, v.publish_manifest(f))
