"""Service integration tests with explicit network fixtures; no claims of observations."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
import sqlite3
import time

from terramind import service, online_research as online
from terramind.vault import Vault, canonical, IntegrityError

MODEL = "math.rational-polynomial-identity.v1"


def fetcher(job, timeout, limit):
    if job["provider"] == "crossref":
        return canonical({"status": "ok", "message": {"items": []}}), {
            "content-type": "application/json"
        }
    return canonical({"data": []}), {"content-type": "application/json"}


class ServiceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.v = Vault(Path(tmp.name))
        self.cfg = service.Config(
            poll=5,
            models=(MODEL,),
            biology=False,
            local_batch=1,
            online_batch=1,
            rows=1,
            reserve=1024**2,
        )
        actual = online.advance

        def advance(vault, root, limit, attempts, timeout, byte_limit):
            return actual(vault, root, limit, attempts, timeout, byte_limit, fetcher=fetcher)

        p = patch.object(online, "advance", side_effect=advance)
        p.start()
        self.addCleanup(p.stop)

    def test_immediate_start_and_durable_resume(self):
        self.assertEqual(service.status(self.v)["service"], "NOT_STARTED")
        with service.state(self.v) as db:
            self.assertEqual(service.tick(self.v, db, self.cfg, now=10000), "RUNNING")
        first = service.status(self.v)["run"]
        self.assertEqual((first["local_done"], first["online_done"]), (1, 1))
        with service.state(self.v) as db:
            self.assertEqual(service.tick(self.v, db, self.cfg, now=10005), "COMPLETE")
        second = service.status(self.v)["run"]
        self.assertEqual(first["plan"], second["plan"])
        self.assertEqual(second["online_done"], 2)
        with service.state(self.v) as db:
            self.assertEqual(service.tick(self.v, db, self.cfg, now=10006), "WAITING")
            self.assertEqual(db.execute("SELECT count(*) FROM runs").fetchone()[0], 1)
            self.assertEqual(
                service.tick(self.v, db, self.cfg, now=10005 + self.cfg.interval), "RUNNING"
            )
            self.assertEqual(db.execute("SELECT count(*) FROM runs").fetchone()[0], 2)

    def test_exclusive_service_lock_and_storage_pause(self):
        with service.state(self.v) as db:
            with self.assertRaisesRegex(ValueError, "already running"):
                with service.state(self.v):
                    pass
            with patch.object(service, "storage_ok", return_value=False):
                self.assertEqual(service.tick(self.v, db, self.cfg, now=10000), "PAUSED_STORAGE")
            self.assertIsNone(service.status(self.v)["run"])
            self.assertEqual(service.tick(self.v, db, self.cfg, now=10001), "RUNNING")

    def test_shutdown_does_not_create_new_work(self):
        with service.state(self.v) as db:
            self.assertEqual(
                service.tick(self.v, db, self.cfg, now=10000, stopping=lambda: True), "STOPPING"
            )
        self.assertIsNone(service.status(self.v)["run"])

    def test_biology_retry_persisted_and_rate_limit_does_not_consume_attempt(self):
        cfg = service.Config(
            poll=5,
            models=(MODEL,),
            biology=True,
            local_batch=1,
            online_batch=1,
            rows=1,
            reserve=1024**2,
        )
        with service.state(self.v) as db:
            with patch.object(
                service.bio_lab,
                "acquire",
                side_effect=online.FetchError("provider-cooldown", True, 100),
            ):
                service.tick(self.v, db, cfg, now=10000)
            job = db.execute("SELECT * FROM biology WHERE name='iris'").fetchone()
            self.assertEqual(job["attempts"], 0)
            self.assertGreaterEqual(job["due"], 10100)
            with patch.object(
                service.bio_lab, "acquire", side_effect=online.FetchError("http-503", True, 120)
            ):
                service.tick(self.v, db, cfg, now=10005)
            job = db.execute("SELECT * FROM biology WHERE name='penguins'").fetchone()
            self.assertEqual(job["attempts"], 1)
            self.assertEqual(job["state"], "PENDING")
            self.assertIsNone(db.execute("SELECT finished FROM runs").fetchone()[0])

    def test_default_plan_includes_every_registered_world(self):
        cfg = service.Config(
            poll=5, biology=False, local_batch=1, online_batch=1, rows=1, reserve=1024**2
        )
        with service.state(self.v) as db:
            service.tick(self.v, db, cfg, now=10000)
        run = service.status(self.v)["run"]
        self.assertEqual(run["local_total"], len(service.worlds.registry()))
        self.assertEqual(run["online_total"], 2 * len(service.worlds.registry()))

    def test_invalid_config(self):
        with self.assertRaises(IntegrityError):
            service.Config(poll=0).validate()
        with self.assertRaises(IntegrityError):
            service.Config(models=("missing",)).validate()

    def test_health_requires_live_lock_and_private_directory(self):
        with service.state(self.v) as db:
            service.heartbeat(db, "RUNNING", time.time())
            self.assertTrue(service.healthy(self.v, 5))
            service.heartbeat(db, "RUNNING", time.time() + 3600)
            self.assertFalse(service.healthy(self.v, 5))
            service.heartbeat(db, "RUNNING", time.time())
        self.assertFalse(service.healthy(self.v, 5))
        self.v.root.chmod(0o755)
        try:
            with self.assertRaisesRegex(IntegrityError, "owner-only"):
                with service.state(self.v):
                    pass
        finally:
            self.v.root.chmod(0o700)

    def test_invalid_provider_payload_is_terminal(self):
        with self.assertRaises(online.FetchError) as err:
            service.bio_lab.acquire(self.v, "iris", fetcher=lambda *_: (b"not a valid csv", {}))
        self.assertEqual(err.exception.code, "source-validation-failed")
        self.assertFalse(err.exception.retryable)

    def tiny_iris(self):
        p = self.v.root / "iris.csv"
        p.write_text(
            "sepal_length,sepal_width,petal_length,petal_width,species\n5.1,3.5,1.4,0.2,setosa\n"
        )
        return service.bio_lab.ingest(self.v, "iris", p)

    def test_insufficient_evidence_is_terminal_with_dataset(self):
        ref = self.tiny_iris()
        cfg = service.Config(
            poll=5,
            models=(MODEL,),
            biology=True,
            local_batch=1,
            online_batch=1,
            rows=1,
            reserve=1024**2,
        )
        with (
            service.state(self.v) as db,
            patch.object(service.bio_lab, "acquire", return_value=ref),
        ):
            service.tick(self.v, db, cfg, now=10000)
            job = db.execute("SELECT * FROM biology WHERE name='iris'").fetchone()
            self.assertEqual(
                (job["state"], job["error"], job["dataset"]),
                ("FAILED", "insufficient-evidence", ref),
            )

    def test_integrity_error_never_downgraded(self):
        ref = self.tiny_iris()
        cfg = service.Config(
            poll=5,
            models=(MODEL,),
            biology=True,
            local_batch=1,
            online_batch=1,
            rows=1,
            reserve=1024**2,
        )
        with (
            service.state(self.v) as db,
            patch.object(service.bio_lab, "acquire", return_value=ref),
            patch.object(
                service.bio_discovery, "discover", side_effect=IntegrityError("corrupt archive")
            ),
        ):
            with self.assertRaisesRegex(IntegrityError, "corrupt archive"):
                service.tick(self.v, db, cfg, now=10000)
            self.assertEqual(
                db.execute("SELECT state FROM biology WHERE name='iris'").fetchone()[0], "ACQUIRED"
            )
