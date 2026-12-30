"""Supervised, persistent, opt-in autonomous research service.

Launch is the deployment authorization for bounded public research. No code
generation, external publication, wet-lab actions or new permissions occur.
"""

from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import signal
import stat
import sqlite3
import threading
import time

from . import (
    bio_discovery,
    bio_lab,
    eagle_eye,
    eagle_followup,
    live_empirical,
    online_research as online,
    research_cycle as cycle,
    research_portfolio as portfolio,
    worlds,
)
from .invention import exact_int, require
from .vault import Vault

LOG = logging.getLogger("terramind.service")
DB = "research-service.sqlite3"


@dataclass(frozen=True)
class Config:
    poll: int = 30
    interval: int = 86400
    local_batch: int = 2
    online_batch: int = 2
    rows: int = 3
    timeout: int = 15
    max_bytes: int = 20 * 1024**3
    reserve: int = 512 * 1024**2
    models: tuple[str, ...] = ()
    biology: bool = True
    online_attempts: int = 3
    empirical: bool = False

    def validate(self):
        require(
            exact_int(self.poll, 5, 3600)
            and exact_int(self.interval, 3600, 30 * 86400)
            and exact_int(self.local_batch, 1, portfolio.MAX_CAMPAIGNS)
            and exact_int(self.online_batch, 1, online.MAX_JOBS)
            and exact_int(self.rows, 1, online.MAX_ROWS)
            and exact_int(self.timeout, 2, 30)
            and exact_int(self.max_bytes, 1024**2, 2**63 - 1)
            and exact_int(self.reserve, 1024**2, 2**63 - 1)
            and exact_int(self.online_attempts, 1, 3)
            and type(self.biology) is bool
            and type(self.empirical) is bool,
            "Invalid research service budget",
        )
        require(
            len(set(self.models)) == len(self.models)
            and all(m in worlds.registry() for m in self.models),
            "Unknown or duplicate research model",
        )


@contextmanager
def state(vault):
    if os.name != "posix":
        raise ValueError("Research service requires Linux/POSIX")
    import fcntl

    vault.root.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = vault.root.stat()
    require(
        stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not (st.st_mode & 0o077),
        "Service Vault must be an owner-only directory (0700)",
    )
    fd = os.open(
        vault.root / ".research-service.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600
    )
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Research service already running for this Vault") from exc
        db = sqlite3.connect(vault.root / DB, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs(
                    id INTEGER PRIMARY KEY, plan TEXT NOT NULL UNIQUE, checkpoint TEXT,
                    began REAL NOT NULL, finished REAL, outcome TEXT,
                    local_done INTEGER NOT NULL DEFAULT 0, local_total INTEGER NOT NULL DEFAULT 0,
                    online_done INTEGER NOT NULL DEFAULT 0, online_total INTEGER NOT NULL DEFAULT 0,
                    online_failed INTEGER NOT NULL DEFAULT 0, catalogue_count INTEGER NOT NULL DEFAULT 0
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_run ON runs((1)) WHERE finished IS NULL;
                CREATE TABLE IF NOT EXISTS biology(
                    run_id INTEGER NOT NULL REFERENCES runs(id), name TEXT NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('PENDING','ACQUIRED','COMPLETE','FAILED')),
                    attempts INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0,
                    dataset TEXT, report TEXT, error TEXT, PRIMARY KEY(run_id,name)
                );
                CREATE TABLE IF NOT EXISTS empirical(
                    run_id INTEGER NOT NULL REFERENCES runs(id), name TEXT NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('PENDING','ACQUIRED','COMPLETE','FAILED')),
                    attempts INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0,
                    dataset TEXT, report TEXT, error TEXT, PRIMARY KEY(run_id,name)
                );
                CREATE TABLE IF NOT EXISTS eagle_followups(
                    plan TEXT PRIMARY KEY, discovery TEXT NOT NULL,
                    identity TEXT NOT NULL, start_tick INTEGER NOT NULL, stop_tick INTEGER NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('WAITING','COMPLETE','WINDOW_MISSED')),
                    result TEXT, UNIQUE(identity,start_tick,stop_tick),
                    CHECK((state='COMPLETE' AND result IS NOT NULL) OR
                          (state!='COMPLETE' AND result IS NULL))
                );
                CREATE TABLE IF NOT EXISTS heart(
                    id INTEGER PRIMARY KEY CHECK(id=1), at REAL NOT NULL, state TEXT NOT NULL
                );
            """)
            if "eagle_eye" not in {r["name"] for r in db.execute("PRAGMA table_info(empirical)")}:
                db.execute("ALTER TABLE empirical ADD COLUMN eagle_eye TEXT")
            db.commit()
            yield db
        finally:
            db.close()
    finally:
        os.close(fd)


def heartbeat(db, mode, now):
    with db:
        db.execute(
            "INSERT INTO heart VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET at=excluded.at,state=excluded.state",
            (now, mode),
        )


def storage_ok(vault, config):
    # A soft budget: check before each tick, not a hard filesystem quota.
    stat = os.statvfs(vault.root)
    if stat.f_bavail * stat.f_frsize < config.reserve:
        return False
    size = 0

    def scan_error(exc):
        raise exc

    for root, dirs, files in os.walk(vault.root, followlinks=False, onerror=scan_error):
        for file in files:
            try:
                size += (Path(root) / file).lstat().st_size
            except FileNotFoundError:
                continue
            if size >= config.max_bytes:
                return False
    return True


def _active(db):
    return db.execute("SELECT * FROM runs WHERE finished IS NULL").fetchone()


def _start(vault, db, config, now):
    # Existing active plans are never regenerated after a restart or config change.
    seed = int(now * 1000000) % (2**63)
    plan = cycle.freeze(vault, models=list(config.models) or None, seeds=[seed], rows=config.rows)
    with db:
        run_id = db.execute("INSERT INTO runs(plan,began) VALUES(?,?)", (plan, now)).lastrowid
        if config.biology:
            db.executemany(
                "INSERT INTO biology(run_id,name,state) VALUES(?,?,'PENDING')",
                [(run_id, name) for name in sorted(bio_lab.SOURCES)],
            )
        if config.empirical:
            db.executemany(
                "INSERT INTO empirical(run_id,name,state) VALUES(?,?,'PENDING')",
                [(run_id, name) for name in sorted(live_empirical.STREAMS)],
            )
    LOG.info("started research cycle %s", plan)
    return _active(db)


def _bio(vault, db, run_id, config, now):
    job = db.execute(
        "SELECT * FROM biology WHERE run_id=? AND state IN ('PENDING','ACQUIRED') AND due<=? "
        "ORDER BY CASE state WHEN 'ACQUIRED' THEN 0 ELSE 1 END, name LIMIT 1",
        (run_id, now),
    ).fetchone()
    if not job:
        return
    name = job["name"]
    if job["state"] == "PENDING":
        try:
            ref = bio_lab.acquire(vault, name, config.timeout)
        except online.FetchError as exc:
            count = job["attempts"] + (exc.code != "provider-cooldown")
            failure = not exc.retryable or count >= 3
            due = now + max(config.poll, exc.retry_after, 60 * 2 ** min(count, 3))
            with db:
                db.execute(
                    "UPDATE biology SET state=?,attempts=?,due=?,error=? WHERE run_id=? AND name=?",
                    ("FAILED" if failure else "PENDING", count, due, exc.code, run_id, name),
                )
            LOG.warning(
                "biology %s source %s (%s)", name, "failed" if failure else "deferred", exc.code
            )
            return
        # Durable dataset checkpoint before fitting; a crash after this commit
        # resumes the same source bytes, not a new download.
        with db:
            db.execute(
                "UPDATE biology SET state='ACQUIRED',dataset=?,attempts=attempts+1,error=NULL WHERE run_id=? AND name=?",
                (ref, run_id, name),
            )
    else:
        ref = job["dataset"]
    require(
        vault.verify(ref)["schema"] == bio_lab.DATASET and vault.manifest(ref)["name"] == name,
        "Biology checkpoint dataset mismatch",
    )
    try:
        report = bio_discovery.discover(vault, ref)
    except bio_lab.InsufficientEvidence:
        with db:
            db.execute(
                "UPDATE biology SET state='FAILED',error='insufficient-evidence' WHERE run_id=? AND name=?",
                (run_id, name),
            )
        LOG.warning("biology %s insufficient evidence; dataset retained", name)
        return
    bio_discovery.replay(vault, report)
    with db:
        db.execute(
            "UPDATE biology SET state='COMPLETE',report=?,error=NULL WHERE run_id=? AND name=?",
            (report, run_id, name),
        )
    LOG.info("completed observational biology %s %s", name, report)


def _advance_eye_followups(vault, db, source, report):
    """Reuse each new, ordinary coastal acquisition for a bounded future queue."""
    series = eagle_eye.load(vault, source)
    pending = db.execute(
        "SELECT * FROM eagle_followups WHERE state='WAITING' AND identity=? "
        "AND start_tick < ? ORDER BY start_tick LIMIT 8",
        (series.identity, series.stop),
    ).fetchall()
    for job in pending:
        plan = vault.verify(job["plan"])
        require(
            plan["schema"] == eagle_followup.PLAN
            and plan["discovery"] == job["discovery"]
            and plan["bounds"] == [job["start_tick"], job["stop_tick"]],
            "Follow-up queue provenance mismatch",
        )
        if series.first > job["start_tick"]:
            with db:
                db.execute(
                    "UPDATE eagle_followups SET state='WINDOW_MISSED' "
                    "WHERE plan=? AND state='WAITING'",
                    (job["plan"],),
                )
        elif series.stop >= job["stop_tick"]:
            result = eagle_followup.run(vault, job["plan"], [source])
            eagle_followup.replay(vault, result)
            with db:
                db.execute(
                    "UPDATE eagle_followups SET state='COMPLETE',result=? "
                    "WHERE plan=? AND state='WAITING'",
                    (result, job["plan"]),
                )
    # One earliest candidate per source interval; all others stay in the
    # archived discovery report and can receive their own manual follow-up.
    evidence = eagle_eye.results(vault, report)
    questions = evidence["research_questions"]
    if (
        not questions
        or db.execute("SELECT count(*) FROM eagle_followups WHERE state='WAITING'").fetchone()[0]
        >= 128
    ):
        return
    start, stop = series.stop, series.stop + (series.stop - series.first)
    if db.execute(
        "SELECT 1 FROM eagle_followups WHERE identity=? AND start_tick=? AND stop_tick=?",
        (series.identity, start, stop),
    ).fetchone():
        return
    plan = eagle_followup.freeze(vault, report, 0, start, stop)
    with db:
        db.execute(
            "INSERT INTO eagle_followups(plan,discovery,identity,start_tick,stop_tick,state) "
            "VALUES(?,?,?,?,?,'WAITING')",
            (plan, report, series.identity, start, stop),
        )
    LOG.info("frozen later EAGLE EYE follow-up %s", plan)


def _empirical(vault, db, run_id, config, now):
    job = db.execute(
        "SELECT * FROM empirical WHERE run_id=? AND state IN ('PENDING','ACQUIRED') AND due<=? "
        "ORDER BY CASE state WHEN 'ACQUIRED' THEN 0 ELSE 1 END, name LIMIT 1",
        (run_id, now),
    ).fetchone()
    if not job:
        return
    name = job["name"]
    if job["state"] == "PENDING":
        try:
            ref = live_empirical.acquire(vault, name, config.timeout)
        except online.FetchError as exc:
            count = job["attempts"] + (exc.code != "provider-cooldown")
            failure = not exc.retryable or count >= 3
            due = now + max(config.poll, exc.retry_after, 60 * 2 ** min(count, 3))
            with db:
                db.execute(
                    "UPDATE empirical SET state=?,attempts=?,due=?,error=? WHERE run_id=? AND name=?",
                    ("FAILED" if failure else "PENDING", count, due, exc.code, run_id, name),
                )
            LOG.warning(
                "empirical %s source %s (%s)", name, "failed" if failure else "deferred", exc.code
            )
            return
        except ValueError as exc:
            with db:
                db.execute(
                    "UPDATE empirical SET state='FAILED',attempts=attempts+1,error=? WHERE run_id=? AND name=?",
                    (str(exc)[:180], run_id, name),
                )
            LOG.warning("empirical %s validation failed (%s)", name, exc)
            return
        with db:
            db.execute(
                "UPDATE empirical SET state='ACQUIRED',dataset=?,attempts=attempts+1,error=NULL WHERE run_id=? AND name=?",
                (ref, run_id, name),
            )
    else:
        ref = job["dataset"]
    report = live_empirical.analyze(vault, name, ref)
    live_empirical.replay(vault, report)
    eye_report = None
    if name in ("noaa_coops_water_level", "noaa_ndbc_temperature"):
        # Same archived acquisition; never fetch or impute extra observations.
        # A sparse archive yields an explicitly insufficient screen.
        series = eagle_eye.load(vault, ref)
        # A short archive cannot be partitioned. It is still retained as an
        # empirical receipt; no invented measurements or stuck service.
        if series.stop - series.first >= 10:
            eye_plan = eagle_eye.freeze(vault, [ref])
            eye_report = eagle_eye.run(vault, eye_plan)
            eagle_eye.replay(vault, eye_report)
            if name == "noaa_coops_water_level":
                _advance_eye_followups(vault, db, ref, eye_report)
    with db:
        db.execute(
            "UPDATE empirical SET state='COMPLETE',report=?,eagle_eye=?,error=NULL WHERE run_id=? AND name=?",
            (report, eye_report, run_id, name),
        )
    LOG.info("completed live empirical %s %s", name, report)


def tick(vault, db, config, now=None, stopping=None):
    config.validate()
    realtime = now is None
    now = time.time() if realtime else now
    if stopping and stopping():
        return "STOPPING"
    if not storage_ok(vault, config):
        heartbeat(db, "PAUSED_STORAGE", now)
        LOG.warning("storage budget reached; evidence retained; waiting")
        return "PAUSED_STORAGE"
    run = _active(db)
    if run is None:
        previous = db.execute("SELECT finished FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        if previous and now < previous["finished"] + config.interval:
            heartbeat(db, "WAITING", now)
            return "WAITING"
        run = _start(vault, db, config, now)
    heartbeat(db, "RUNNING", now)
    # Each batch uses existing durable research-cycle locking and replay.
    # An interruption between these two databases is recovered by plan hash.
    with closing(
        cycle.advance(
            vault,
            run["plan"],
            local_limit=config.local_batch,
            online_limit=config.online_batch,
            attempts=config.online_attempts,
            timeout=config.timeout,
        )
    ) as batch:
        for ref in batch:
            with db:
                db.execute("UPDATE runs SET checkpoint=? WHERE id=?", (ref, run["id"]))
            heartbeat(db, "RUNNING", time.time())
            if stopping and stopping():
                break
    result = cycle.status(vault, run["plan"])
    p, o = result["portfolio"], result["online"]
    with db:
        db.execute(
            "UPDATE runs SET checkpoint=?,local_done=?,local_total=?,online_done=?,online_total=?,online_failed=?,catalogue_count=? WHERE id=?",
            (
                result["checkpoint"],
                p["completed"],
                p["planned"],
                o["progress"],
                o["planned"],
                result["failed_online_jobs"],
                len(result["candidate_catalogue"]),
                run["id"],
            ),
        )
    LOG.info(
        "cycle %s local %s/%s online %s/%s (%s failed)",
        run["id"],
        p["completed"],
        p["planned"],
        o["progress"],
        o["planned"],
        result["failed_online_jobs"],
    )
    if stopping and stopping():
        heartbeat(db, "STOPPING", time.time())
        return "STOPPING"
    if storage_ok(vault, config):
        _bio(vault, db, run["id"], config, time.time() if realtime else now)
        if config.empirical and not (stopping and stopping()):
            _empirical(vault, db, run["id"], config, time.time() if realtime else now)
    pending_bio = db.execute(
        "SELECT count(*) FROM biology WHERE run_id=? AND state IN ('PENDING','ACQUIRED')",
        (run["id"],),
    ).fetchone()[0]
    pending_emp = db.execute(
        "SELECT count(*) FROM empirical WHERE run_id=? AND state IN ('PENDING','ACQUIRED')",
        (run["id"],),
    ).fetchone()[0]
    if result["complete"] and pending_bio == 0 and pending_emp == 0:
        for job in db.execute(
            "SELECT * FROM biology WHERE run_id=? AND state='COMPLETE'", (run["id"],)
        ):
            require(
                job["name"] in bio_lab.SOURCES and job["dataset"] and job["report"],
                "Incomplete biology receipt",
            )
            bio_discovery.replay(vault, job["report"])
            report = vault.manifest(job["report"])
            require(
                report["dataset"] == job["dataset"]
                and vault.manifest(job["dataset"])["name"] == job["name"],
                "Biology receipt provenance mismatch",
            )
        for job in db.execute(
            "SELECT * FROM empirical WHERE run_id=? AND state='COMPLETE'", (run["id"],)
        ):
            require(
                job["name"] in live_empirical.STREAMS and job["dataset"] and job["report"],
                "Incomplete empirical receipt",
            )
            live_empirical.replay(vault, job["report"])
            report = vault.manifest(job["report"])
            if job["eagle_eye"]:
                eye = eagle_eye.replay(vault, job["eagle_eye"])
                eye_plan = vault.verify(vault.manifest(eye)["plan"])
                require(
                    eye_plan["inputs"] == [job["dataset"]], "EAGLE EYE receipt provenance mismatch"
                )
            require(
                report["dataset"] == job["dataset"] and report["stream"] == job["name"],
                "Empirical receipt provenance mismatch",
            )
        failed_bio = db.execute(
            "SELECT count(*) FROM biology WHERE run_id=? AND state='FAILED'", (run["id"],)
        ).fetchone()[0]
        failed_emp = db.execute(
            "SELECT count(*) FROM empirical WHERE run_id=? AND state='FAILED'", (run["id"],)
        ).fetchone()[0]
        outcome = (
            "COMPLETE_WITH_SOURCE_FAILURES"
            if failed_bio or failed_emp or result["failed_online_jobs"]
            else "COMPLETE"
        )
        with db:
            db.execute(
                "UPDATE runs SET finished=?,outcome=? WHERE id=?",
                (time.time() if realtime else now, outcome, run["id"]),
            )
        heartbeat(db, "WAITING", time.time())
        LOG.info("cycle %s %s", run["id"], outcome)
        return outcome
    heartbeat(db, "RUNNING", time.time())
    return "RUNNING"


def status(vault):
    path = vault.root / DB
    if not path.exists():
        return {
            "service": "NOT_STARTED",
            "run": None,
            "biology": [],
            "empirical": [],
            "eagle_followups": [],
        }
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        # Consistent read while the runner writes later checkpoints.
        db.execute("BEGIN")
        heart = db.execute("SELECT * FROM heart WHERE id=1").fetchone()
        row = db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        jobs = (
            db.execute(
                "SELECT * FROM biology WHERE run_id=? ORDER BY name", (row["id"],)
            ).fetchall()
            if row
            else []
        )
        has_emp = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='empirical'"
        ).fetchone()
        emp = (
            db.execute(
                "SELECT * FROM empirical WHERE run_id=? ORDER BY name", (row["id"],)
            ).fetchall()
            if (row and has_emp)
            else []
        )
        has_followups = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='eagle_followups'"
        ).fetchone()
        followups = (
            db.execute("SELECT * FROM eagle_followups ORDER BY start_tick DESC LIMIT 20").fetchall()
            if has_followups
            else []
        )
        return {
            "service": heart["state"] if heart else "STARTING",
            "heartbeat": heart["at"] if heart else None,
            "run": dict(row) if row else None,
            "biology": [dict(job) for job in jobs],
            "empirical": [dict(job) for job in emp],
            "eagle_followups": [dict(job) for job in followups],
        }
    finally:
        db.close()


def healthy(vault, poll):
    """A recent database heartbeat is not proof of a running process."""
    import fcntl

    try:
        fd = os.open(vault.root / ".research-service.lock", os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False  # No active service owns the lock.
        except BlockingIOError:
            s = status(vault)
            age = time.time() - s["heartbeat"] if s.get("heartbeat") is not None else float("inf")
            return 0 <= age < max(600, poll * 3) and s["service"] not in ("STOPPED", "STARTING")
    finally:
        os.close(fd)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Persistent bounded TerraMind scientific research service"
    )
    parser.add_argument(
        "--vault", type=Path, default=Path(os.environ.get("TERRAMIND_VAULT", ".terramind-vault"))
    )
    parser.add_argument(
        "--once", action="store_true", help="Run one immediate bounded research batch and exit"
    )
    parser.add_argument(
        "--status", action="store_true", help="Read durable service state; no network"
    )
    parser.add_argument(
        "--healthcheck", action="store_true", help="Check service heartbeat; no network"
    )
    parser.add_argument(
        "--metrics", action="store_true", help="Export operational metrics; no network"
    )
    parser.add_argument("--metrics-format", choices=("prom", "json"), default="prom")
    parser.add_argument(
        "--dossier", action="store_true", help="Generate offline Discovery Dossier; no network"
    )
    parser.add_argument(
        "--coverage",
        action="store_true",
        help="Freeze and replay coverage of latest recorded research receipts; no network",
    )
    parser.add_argument("--dossier-format", choices=("md", "json"), default="md")
    for flag, env, default in (
        ("poll", "TERRAMIND_POLL_SECONDS", 30),
        ("interval", "TERRAMIND_CYCLE_SECONDS", 86400),
        ("local-batch", "TERRAMIND_LOCAL_BATCH", 2),
        ("online-batch", "TERRAMIND_ONLINE_BATCH", 2),
        ("online-attempts", "TERRAMIND_ONLINE_ATTEMPTS", 3),
        ("rows", "TERRAMIND_METADATA_ROWS", 3),
        ("timeout", "TERRAMIND_TIMEOUT_SECONDS", 15),
        ("max-bytes", "TERRAMIND_MAX_VAULT_BYTES", 20 * 1024**3),
        ("reserve", "TERRAMIND_RESERVE_BYTES", 512 * 1024**2),
    ):
        parser.add_argument("--" + flag, type=int, default=os.environ.get(env, default))
    parser.add_argument("--models", nargs="+", default=[])
    parser.add_argument("--no-biology", action="store_true")
    parser.add_argument("--no-empirical", action="store_true")
    a = parser.parse_args(argv)
    os.umask(0o077)
    vault = Vault(a.vault)
    if a.healthcheck:
        return 0 if healthy(vault, a.poll) else 1
    if a.status:
        print(json.dumps(status(vault), indent=2))
        return 0
    if a.metrics:
        from . import dossier

        m = dossier.metrics(vault)
        print(
            json.dumps(m, indent=2) if a.metrics_format == "json" else dossier.render_prometheus(m),
            end="" if a.metrics_format == "prom" else "\n",
        )
        return 0
    if a.coverage:
        from . import coverage

        plan = coverage.freeze(vault, coverage.latest_roots(vault))
        report = coverage.run(vault, plan)
        print(
            json.dumps(
                {"plan": plan, "report": report, **coverage.results(vault, report)}, indent=2
            )
        )
        return 0
    if a.dossier:
        from . import dossier

        d = dossier.build(vault)
        print(json.dumps(d, indent=2) if a.dossier_format == "json" else dossier.render_markdown(d))
        return 0
    config = Config(
        a.poll,
        a.interval,
        a.local_batch,
        a.online_batch,
        a.rows,
        a.timeout,
        a.max_bytes,
        a.reserve,
        tuple(a.models),
        not a.no_biology,
        a.online_attempts,
        not a.no_empirical,
    )
    config.validate()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    with state(vault) as db:
        try:
            while not stop.is_set():
                tick(vault, db, config, stopping=stop.is_set)
                if a.once:
                    break
                stop.wait(config.poll)
        finally:
            heartbeat(db, "STOPPED", time.time())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
