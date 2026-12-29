from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from terramind import plant_world as pw
from terramind import plant
from terramind.vault import Vault, IntegrityError
from terramind.worlds import definition, create, generate, challenge, replay
from terramind.peer import replay_peer

TS = "2026-12-29T10:32:00Z"


class VirtualPlantTests(unittest.TestCase):
    def test_no_observations_required_and_false_claim(self):
        with TemporaryDirectory() as td:
            v = Vault(Path(td))
            p = {"profile": "scarce_supply", "policy": plant.policy("adaptive", 450, 850, 7, 200)}
            w = definition(pw.MODEL, p, pw.protocol(), {"kind": "conservation_feasible"}, TS)
            a = challenge(v, create(v, w))
            r = v.verify(a)
            self.assertEqual(r["verdict"], "SIMULATION_SUPPORTED")
            self.assertEqual(r["evidence_kind"], "MODEL_GENERATED_NOT_OBSERVATION")
            self.assertGreater(r["metrics"]["metrics"]["unmet"], 0)
            self.assertEqual(replay_peer(v, a), a)
            bad = definition(pw.MODEL, p, pw.protocol(), {"kind": "stress_free"}, TS)
            self.assertEqual(
                v.verify(challenge(v, create(v, bad)))["verdict"], "CONTRADICTED_IN_SCOPE"
            )
            fake = deepcopy(r)
            fake["metrics"]["metrics"]["unmet"] = 0
            with self.assertRaises(IntegrityError):
                replay(v, v.publish_manifest(fake))
            for k in ("EMPIRICAL", "FIRST_PRINCIPLES"):
                w["lane"] = k
                with self.assertRaises(IntegrityError):
                    create(v, w)

    def test_campaign_separates_feasibility_and_improvement(self):
        with TemporaryDirectory() as td:
            v = Vault(Path(td))
            c = generate(v, pw.MODEL, 20261229, TS)
            a = challenge(v, c)
            m = v.verify(a)
            self.assertEqual(len(m["reports"]), 11)
            results = [v.verify(x) for x in m["reports"]]
            self.assertEqual(
                sum(
                    x["verdict"] == "SIMULATION_SUPPORTED"
                    and x["metrics"].get("claim_scope") == "conservation_feasible"
                    for x in results
                ),
                9,
            )
            r = results[-1]
            self.assertEqual(r["metrics"]["candidates"], 108)
            self.assertEqual(r["metrics"]["training_worlds"], 3)
            self.assertEqual(r["metrics"]["confirmation_worlds"], 6)
            if r["metrics"]["selected"] is None:
                self.assertEqual(r["verdict"], "CONTRADICTED_IN_SCOPE")
                self.assertEqual(r["metrics"]["confirmation_role"], "negative_control")
            self.assertEqual(replay(v, a), a)

    def test_world_seed_and_unsupported_inputs(self):
        s, a = pw.weather("burst_rain", 1, 180)
        self.assertEqual((s, a), pw.weather("burst_rain", 1, 180))
        self.assertNotEqual(a, pw.weather("burst_rain", 2, 180)[1])
        for bad in ("real-data", "pathogen"):
            with self.assertRaises(IntegrityError):
                pw.weather(bad, 1, 180)
        # No user-supplied real data, biology, arbitrary equations or code.
        with self.assertRaises(IntegrityError):
            definition(
                pw.MODEL,
                {
                    "profile": "steady_dry",
                    "policy": plant.policy("daily"),
                    "observations": [1, 2, 3],
                },
                pw.protocol(),
                {"kind": "conservation_feasible"},
                TS,
            )
