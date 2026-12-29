from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from terramind import mineral_world as mw
from terramind.minerals import atlas
from terramind.vault import Vault, IntegrityError
from terramind.worlds import definition, create, generate, challenge, replay
from terramind.peer import replay_peer

TS = "2026-12-29T10:48:00Z"


class MineralWorldTests(unittest.TestCase):
    def test_abstract_balance_and_tampering(self):
        d = [0, 1, 2, 3]
        seq = mw.inputs("disturbance", 11, 30)
        m, rows = mw.simulate(seq, d, True)
        self.assertEqual(m["incoming"], m["outgoing"] + m["stored"])
        self.assertEqual(len(rows), 30)
        self.assertGreater(m["released_total"], 0)
        row = rows[0]["stages"][0]
        bad = deepcopy(row)
        bad["outgoing"] += 1
        with self.assertRaises(IntegrityError):
            mw.audit_stage(bad, 0, row["initial"], row["incoming"], row["disturbance"])
        with self.assertRaises(IntegrityError):
            mw.simulate([(-1, 0)], d)
        with self.assertRaises(IntegrityError):
            mw.simulate(seq, [0, 1, 2, 4])
        self.assertEqual(mw.simulate(seq + [(99, 1000)], d, True)[1][:30], rows)

    def test_frozen_space(self):
        a = mw.designs(3)
        b = mw.baselines()
        self.assertEqual(len(a), 168)
        self.assertEqual(len(b), 88)
        self.assertEqual(len(set(tuple(x) for x in a + b)), 256)
        self.assertEqual(a, mw.designs(3))
        self.assertTrue(all(len(set(x)) >= 3 for x in a))
        self.assertTrue(all(len(set(x)) <= 2 for x in b))
        self.assertEqual(mw.inputs("fluctuating", 3, 30), mw.inputs("fluctuating", 3, 30))

    def test_virtual_and_negative_claim_no_empirical_escalation(self):
        with TemporaryDirectory() as td:
            v = Vault(Path(td))
            w = definition(
                mw.MODEL,
                {"profile": "persistent_load", "design": [0, 1, 2, 3]},
                mw.protocol(),
                {"kind": "feasibility"},
                TS,
            )
            a = challenge(v, create(v, w))
            r = v.verify(a)
            self.assertEqual(r["verdict"], "SIMULATION_SUPPORTED")
            self.assertEqual(r["evidence_kind"], "MODEL_GENERATED_NOT_OBSERVATION")
            self.assertEqual(replay_peer(v, a), a)
            w["claim"] = {"kind": "zero_emission"}
            self.assertEqual(
                v.verify(challenge(v, create(v, w)))["verdict"], "CONTRADICTED_IN_SCOPE"
            )
            w["lane"] = "FIRST_PRINCIPLES"
            with self.assertRaises(IntegrityError):
                create(v, w)

    def test_actual_complete_campaign_and_peer_replay(self):
        with TemporaryDirectory() as td:
            v = Vault(Path(td))
            a = challenge(v, generate(v, mw.MODEL, 20261229, TS))
            s = v.verify(a)
            self.assertEqual(len(s["reports"]), 11)
            reports = [v.verify(x) for x in s["reports"]]
            self.assertEqual(
                sum(
                    x["verdict"] == "SIMULATION_SUPPORTED"
                    and x["metrics"].get("claim_scope") == "feasibility"
                    for x in reports
                ),
                9,
            )
            search = reports[-1]
            self.assertEqual(search["metrics"]["candidates"], 168)
            if search["metrics"]["selected"] is None:
                self.assertEqual(search["verdict"], "CONTRADICTED_IN_SCOPE")
            self.assertEqual(replay(v, a), a)
            forged = deepcopy(search)
            forged["metrics"]["candidates"] += 1
            with self.assertRaises(IntegrityError):
                replay(v, v.publish_manifest(forged))

    def test_atlas_is_context_not_medical_validator(self):
        a = atlas()
        self.assertEqual(a["evidence_kind"], "REFERENCE_CONTEXT_NOT_NEW_DISCOVERY")
        self.assertGreaterEqual(len(a["coverage"]), 19)
        self.assertEqual(len(a["established_medical_context"]), 4)
        self.assertTrue(
            all(r["source"].startswith("https://") for r in a["established_medical_context"])
        )
        self.assertTrue(all(r["status"] == "SOURCE_DISCOVERY_NEEDED" for r in a["coverage"]))
        a["established_medical_context"][0]["compound"] = "tampered"
        self.assertNotEqual(a, atlas())
