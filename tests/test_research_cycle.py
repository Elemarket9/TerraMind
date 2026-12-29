"""Exercise the real world validators; network fixtures are not discoveries."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from terramind import online_research as online, research_cycle as cycle, worlds
from terramind.peer import policy_check
from terramind.vault import Vault, IntegrityError, canonical

MATH = "math.rational-polynomial-identity.v1"
PHYSICS = "physics.harmonic-oscillator.v1"
TS = "2026-12-29T12:00:00+00:00"


def fixture(job, timeout, limit):
    if job["provider"] == "crossref":
        response = {
            "status": "ok",
            "message": {
                "items": [{"DOI": "10.1234/fixture", "title": ["Paper title"], "type": "dataset"}]
            },
        }
    else:
        response = {
            "data": [
                {
                    "attributes": {
                        "doi": "10.1234/fixture",
                        "titles": [{"title": "Dataset title"}],
                        "types": {"resourceTypeGeneral": "Dataset"},
                    }
                }
            ]
        }
    return canonical(response), {"content-type": "application/json"}


class ResearchCycleTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.v = Vault(Path(tmp.name))
        real_advance = online.advance

        def advance(vault, root, limit, attempts, timeout, byte_limit):
            return real_advance(vault, root, limit, attempts, timeout, byte_limit, fetcher=fixture)

        self.online_patch = patch.object(cycle.online, "advance", side_effect=advance)
        self.online_patch.start()
        self.addCleanup(self.online_patch.stop)
        sleeper = patch.object(online.time, "sleep", return_value=None)
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def test_all_domains_are_bound(self):
        plan = self.v.verify(cycle.freeze(self.v, created_at=TS))
        pp, op = self.v.manifest(plan["portfolio"]), self.v.manifest(plan["online"])
        self.assertEqual(set(pp["models"]), set(worlds.registry()))
        self.assertEqual(set(op["domains"]), {m.DOMAIN for m in worlds.registry().values()})

    def test_durable_resume_and_deduplication_with_source_disagreement(self):
        plan = cycle.freeze(self.v, models=[MATH], created_at=TS)
        first = list(cycle.advance(self.v, plan, local_limit=1, online_limit=1))[-1]
        snapshot = cycle.status(self.v, first)
        self.assertFalse(snapshot["complete"])
        self.assertEqual(snapshot["portfolio"]["completed"], 1)
        self.assertEqual(snapshot["online"]["progress"], 1)
        final = list(cycle.advance(self.v, plan, local_limit=1, online_limit=2))[-1]
        status = cycle.status(self.v, plan)
        self.assertEqual(status["checkpoint"], final)
        self.assertEqual(status["outcome"], "COMPLETE")
        self.assertEqual(len(status["candidate_catalogue"]), 1)
        self.assertEqual(len(status["candidate_catalogue"][0]["sources"]), 2)
        self.assertEqual(cycle.status(self.v, first)["online"]["progress"], 1)
        self.assertEqual(cycle.replay(self.v, final), final)
        self.assertEqual(list(cycle.advance(self.v, plan)), [final])

    def test_lane_substitution_and_scope_mismatch_rejected(self):
        plan = cycle.freeze(self.v, models=[MATH], created_at=TS)
        other = cycle.freeze(self.v, models=[PHYSICS], created_at=TS)
        end = list(cycle.advance(self.v, plan, local_limit=1, online_limit=1))[-1]
        state = self.v.manifest(end)
        state["online"] = self.v.manifest(other)["online"]
        with self.assertRaises(IntegrityError):
            self.v.verify(self.v.publish_manifest(state))
        wrong_plan = self.v.manifest(plan)
        wrong_plan["online"] = state["online"]
        with self.assertRaises(IntegrityError):
            self.v.verify(self.v.publish_manifest(wrong_plan))

    def test_provider_failure_does_not_block_local_science(self):
        plan = cycle.freeze(self.v, models=[MATH, PHYSICS], providers=["crossref"], created_at=TS)
        self.online_patch.stop()
        real = online.advance

        def fail(*args):
            raise online.FetchError("http-429", True, 120)

        def throttled(vault, root, limit, attempts, timeout, byte_limit):
            return real(vault, root, limit, attempts, timeout, byte_limit, fetcher=fail)

        with patch.object(cycle.online, "advance", side_effect=throttled):
            list(cycle.advance(self.v, plan, local_limit=1, online_limit=2))
            list(cycle.advance(self.v, plan, local_limit=1, online_limit=2))
        status = cycle.status(self.v, plan)
        self.assertTrue(status["portfolio"]["complete"])
        self.assertFalse(status["complete"])
        self.assertEqual(status["failed_online_jobs"], 1)
        self.assertEqual(status["online"]["progress"], 1)

    def test_private_replay_and_export_denied(self):
        plan = cycle.freeze(self.v, models=[MATH], created_at=TS)
        end = list(cycle.advance(self.v, plan, local_limit=1, online_limit=1))[-1]
        with self.assertRaises(ValueError):
            policy_check(self.v.manifest(end))
        cmd = [sys.executable, "-m", "terramind.private_node", "--vault", str(self.v.root)]
        replay = subprocess.run(cmd + ["cycle-replay", end], capture_output=True, text=True)
        self.assertEqual(replay.returncode, 0, replay.stderr)
        denied = subprocess.run(cmd + ["cycle-run", plan], capture_output=True, text=True)
        self.assertEqual(denied.returncode, 1)
        self.assertIn("not enabled", denied.stderr)

    def test_invalid_budgets_and_concurrent_runner(self):
        plan = cycle.freeze(self.v, models=[MATH], created_at=TS)
        with self.assertRaises(IntegrityError):
            list(cycle.advance(self.v, plan, local_limit=0, online_limit=0))
        with cycle._state(self.v):
            with self.assertRaisesRegex(ValueError, "already active"):
                list(cycle.advance(self.v, plan))
