"""Engineering fixtures for recurring question refresh; no network or real observations."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from test_question_research import fixtures

from terramind import question_discovery as discovery
from terramind import question_research as sources
from terramind import question_watch as w
from terramind.vault import IntegrityError, Vault


class QuestionWatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.vault = Vault(Path(temp.name) / "vault")
        self.clock_value = 1000
        self.sleeps = []
        self.calls = []
        self.fetcher = fixtures
        stamp = patch.object(sources, "utc", side_effect=self.stamp)
        stamp.start()
        self.addCleanup(stamp.stop)
        runner = patch.object(discovery, "run", side_effect=self.batch)
        runner.start()
        self.addCleanup(runner.stop)
        self.initial = sources.freeze(self.vault, "What is unknown?")

    def clock(self):
        return self.clock_value

    def stamp(self):
        return datetime.fromtimestamp(self.clock_value, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def sleep(self, delay):
        self.sleeps.append(delay)
        self.clock_value += delay

    def batch(self, vault, plan, *, follow, timeout, archive_bytes, clock):
        self.assertFalse(follow)
        self.calls.append((plan, archive_bytes))
        status = sources.run(
            vault,
            plan,
            timeout=timeout,
            clock=clock,
            fetcher=self.fetcher,
            archive_bytes=archive_bytes,
        )
        receipt, report = discovery.investigate(vault, plan, state=status)
        yield {"report_sha256": receipt, "report": report, "source_progress": status}

    def watcher(self, **options):
        params = {"refresh_seconds": 3600, "timeout": 2, "clock": self.clock, "sleeper": self.sleep}
        return w.watch(self.vault, self.initial, **(params | options))

    def rows(self):
        with closing(sqlite3.connect(self.vault.root / w.DB)) as db:
            return db.execute(
                "SELECT number,plan,report,next_due FROM generations ORDER BY number"
            ).fetchall()

    def test_no_lifetime_round_cap_and_history_retained(self):
        with closing(self.watcher()) as worker:
            cycles = [next(worker) for _ in range(13)]
        self.assertTrue(all(c["generation_state"] == "SETTLED" for c in cycles))
        self.assertEqual([c["generation"] for c in cycles], list(range(1, 14)))
        self.assertEqual(len({c["plan"] for c in cycles}), 13)
        self.assertEqual(len({c["report_sha256"] for c in cycles}), 13)
        self.assertEqual(len(self.rows()), 13)
        self.assertEqual(self.rows()[0][1], self.initial)
        self.assertEqual(sum(self.sleeps), 12 * 3600)
        self.assertTrue(all(0 < delay <= 30 for delay in self.sleeps))
        self.assertTrue(
            all(discovery.replay(self.vault, c["report_sha256"]) == c["report"] for c in cycles)
        )
        self.assertTrue(
            all(c["report"]["scientific_discovery"] == "NOT_ESTABLISHED" for c in cycles)
        )

    def test_restart_resumes_active_plan_then_refreshes_settled_generation(self):
        first_crossref = True

        def deferred(spec, timeout):
            nonlocal first_crossref
            if spec["provider"] == "crossref" and first_crossref:
                first_crossref = False
                raise sources.FetchError("http-429", True, 15)
            return fixtures(spec, timeout)

        self.fetcher = deferred
        with closing(self.watcher()) as worker:
            pending = next(worker)
        self.assertEqual(pending["generation_state"], "PENDING")
        self.assertEqual(pending["plan"], self.initial)
        self.assertIsNone(self.rows()[0][2])
        self.clock_value = pending["next_due_unix"]
        with closing(self.watcher()) as worker:
            first = next(worker)
        self.assertEqual(first["generation_state"], "SETTLED")
        self.assertEqual(first["generation"], 1)
        self.assertEqual(first["plan"], self.initial)
        self.assertEqual(self.rows()[0][2], first["report_sha256"])
        with closing(self.watcher()) as worker:
            second = next(worker)
        self.assertEqual(second["generation"], 2)
        self.assertNotEqual(second["plan"], self.initial)
        self.assertEqual(self.clock_value, first["next_due_unix"])
        self.assertEqual(
            [call[0] for call in self.calls], [self.initial, self.initial, second["plan"]]
        )

    def test_budget_failures_visible_and_no_false_no_match(self):
        with closing(self.watcher(archive_bytes=1)) as worker:
            result = next(worker)
            self.assertEqual(result["generation_state"], "PENDING")
            # Each provider has bounded retries, then the failed generation settles.
            while result["generation_state"] == "PENDING":
                result = next(worker)
        self.assertEqual(result["generation_state"], "SETTLED_WITH_FAILURES")
        jobs = result["source_progress"]["jobs"]
        self.assertTrue(all(job["state"] == "FAILED" for job in jobs))
        self.assertTrue(all(job["error"] and job["outcome"] != "NO_MATCH" for job in jobs))
        self.assertEqual(result["archive_bytes"], 1)
        self.assertTrue(all(budget == 1 for _, budget in self.calls))
        self.assertEqual(self.rows()[0][2], result["report_sha256"])

    def test_watch_lock_and_configuration(self):
        with closing(self.watcher()) as worker:
            next(worker)
            with (
                closing(self.watcher()) as concurrent,
                self.assertRaisesRegex(ValueError, "already active"),
            ):
                next(concurrent)
        for opts in ({"refresh_seconds": 3599}, {"refresh_seconds": 7200}, {"archive_bytes": 0}):
            with closing(self.watcher(**opts)) as invalid, self.assertRaises(ValueError):
                next(invalid)

    def test_tampered_historical_report_rejected_before_network_work(self):
        with closing(self.watcher()) as worker:
            first, second = next(worker), next(worker)
        with closing(sqlite3.connect(self.vault.root / w.DB)) as db, db:
            db.execute("UPDATE generations SET report=? WHERE number=1", (second["report_sha256"],))
        with (
            closing(self.watcher()) as restarted,
            self.assertRaisesRegex(IntegrityError, "belongs to another"),
        ):
            next(restarted)
        self.assertEqual(len(self.calls), 2)
        self.assertNotEqual(first["report_sha256"], second["report_sha256"])

    def test_chronological_plan_integrity_checked_on_restart(self):
        with closing(self.watcher()) as worker:
            next(worker)
            next(worker)
        # Persist an older, same-question plan in place of the active next generation.
        self.clock_value = 999
        old = sources.freeze(self.vault, "What is unknown?")
        with closing(sqlite3.connect(self.vault.root / w.DB)) as db, db:
            db.execute(
                "INSERT INTO generations(initial_plan,number,plan) VALUES(?,3,?)",
                (self.initial, old),
            )
        with (
            closing(self.watcher()) as restarted,
            self.assertRaisesRegex(IntegrityError, "chronological order"),
        ):
            next(restarted)
        self.assertEqual(len(self.calls), 2)


if __name__ == "__main__":
    unittest.main()
