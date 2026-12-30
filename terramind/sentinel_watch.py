"""Independent Sentinel catalogue acquisition service with durable lane backoff."""

import argparse
import json
import os
import shutil
import signal
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .sentinel_source import CATALOG_LIMIT, COLLECTIONS, FetchError, Query, replay, search
from .vault import IntegrityError, Vault, VaultBusyError


def utc_day(now):
    return datetime.fromtimestamp(now, timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )


def stamp(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


@contextmanager
def locked(vault):
    import fcntl

    vault.root.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(
        vault.root / ".sentinel-scheduler.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
    )
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


@contextmanager
def database(vault):
    vault.root.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(vault.root / "sentinel-watch.sqlite3", timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=FULL;
        CREATE TABLE IF NOT EXISTS lane (
          name TEXT PRIMARY KEY, start TEXT NOT NULL, end TEXT NOT NULL,
          attempts INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0,
          state TEXT NOT NULL DEFAULT 'PENDING', reason TEXT
        );
        CREATE TABLE IF NOT EXISTS result (
          lane TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
          page TEXT, count INTEGER, more INTEGER, reason TEXT,
          PRIMARY KEY(lane, start, end)
        );
        CREATE TABLE IF NOT EXISTS provider (
          id INTEGER PRIMARY KEY CHECK(id=1), due REAL NOT NULL
        );
        INSERT OR IGNORE INTO provider VALUES(1, 0);
        """)
        db.commit()
        yield db
    finally:
        db.close()


def stored_bytes(root):
    size = 0
    for directory, _, files in os.walk(root, followlinks=False):
        for name in files:
            p = Path(directory) / name
            if not p.is_symlink():
                size += p.stat().st_size
    return size


def status(vault):
    with database(vault) as db:
        return {
            "lanes": [dict(r) for r in db.execute("SELECT * FROM lane ORDER BY name")],
            "recent": [
                dict(r) for r in db.execute("SELECT * FROM result ORDER BY end DESC, lane LIMIT 50")
            ],
            "provider_due": db.execute("SELECT due FROM provider WHERE id=1").fetchone()[0],
            "catalog_only": True,
        }


def advance(
    vault,
    *,
    now=None,
    timeout=25,
    limit=10,
    max_bytes=2 * 1024**3,
    searcher=search,
    stop_requested=lambda: False,
    pace=time.sleep,
):
    # Explicit timestamps make tests deterministic; production cooldowns are
    # measured from the response, not from the beginning of a long scan.
    clock = time.time if now is None else lambda: now
    now = clock()
    if not (1 <= limit <= 50 and CATALOG_LIMIT * 2 <= max_bytes and 1 <= timeout <= 120):
        raise ValueError("Invalid Sentinel service bounds")
    with locked(vault), database(vault) as db:
        yesterday = utc_day(now) - timedelta(days=1)
        with db:
            for name in COLLECTIONS:
                db.execute(
                    "INSERT OR IGNORE INTO lane(name,start,end) VALUES(?,?,?)",
                    (name, stamp(yesterday), stamp(yesterday + timedelta(days=1))),
                )
        if db.execute("SELECT due FROM provider WHERE id=1").fetchone()[0] > now:
            return []
        outcomes = []
        # A lane's retry or terminal failure never blocks any other due lane;
        # provider-wide 429 cooldown intentionally protects the shared endpoint.
        for row in db.execute(
            "SELECT * FROM lane WHERE due<=? AND state != 'BLOCKED' ORDER BY due,name", (now,)
        ).fetchall():
            if stop_requested():
                break
            if (
                stored_bytes(vault.root) + CATALOG_LIMIT * 2 > max_bytes
                or shutil.disk_usage(vault.root).free < CATALOG_LIMIT * 4
            ):
                break
            if datetime.strptime(row["end"], "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc
            ) > utc_day(now):
                continue
            q = Query(row["name"], row["start"], row["end"], limit)
            try:
                r = searcher(vault, q, timeout=timeout)
                verified = replay(vault, q, r["page"])
                if any(verified[k] != r[k] for k in ("count", "more", "catalog_only")):
                    raise IntegrityError("Catalogue replay mismatch")
            except FetchError as exc:
                failed_at = clock()
                attempts = row["attempts"] + 1
                delay = max(900, min(86400, 900 * 2 ** min(attempts, 6)), exc.retry_after)
                with db:
                    if not exc.retryable:
                        db.execute(
                            "UPDATE lane SET attempts=?, state='BLOCKED', reason=? WHERE name=?",
                            (attempts, exc.code, q.lane),
                        )
                    elif attempts >= 3:
                        db.execute(
                            "INSERT OR REPLACE INTO result VALUES(?,?,?,?,?,?,?)",
                            (q.lane, q.start, q.end, None, None, None, exc.code),
                        )
                        _next_day(db, q, failed_at, delay)
                    else:
                        db.execute(
                            "UPDATE lane SET attempts=?, due=?, state='DEFERRED', reason=? WHERE name=?",
                            (attempts, failed_at + delay, exc.code, q.lane),
                        )
                    if exc.code == "http-429":
                        db.execute("UPDATE provider SET due=? WHERE id=1", (failed_at + delay,))
                outcomes.append({"lane": q.lane, "error": exc.code})
                if exc.code == "http-429":
                    break
            except VaultBusyError:
                # A local concurrent writer is not a malformed provider page.
                # Preserve the lane and retry without consuming its source budget.
                with db:
                    db.execute(
                        "UPDATE lane SET due=?, state='DEFERRED', reason='vault-busy' WHERE name=?",
                        (clock() + 60, q.lane),
                    )
                outcomes.append({"lane": q.lane, "error": "vault-busy"})
            except (ValueError, IntegrityError):
                # A malformed response is neither a valid result nor a retry storm.
                with db:
                    db.execute(
                        "UPDATE lane SET state='BLOCKED', reason='invalid-catalogue' WHERE name=?",
                        (q.lane,),
                    )
                outcomes.append({"lane": q.lane, "error": "invalid-catalogue"})
            else:
                with db:
                    db.execute(
                        "INSERT OR REPLACE INTO result VALUES(?,?,?,?,?,?,?)",
                        (q.lane, q.start, q.end, r["page"], r["count"], int(r["more"]), None),
                    )
                    _next_day(db, q, clock(), 3600)
                outcomes.append({"lane": q.lane, **r})
            # Provider pacing; never ship hidden rapid retries
            pace(2)
        return outcomes


def _next_day(db, q, now, delay):
    end = datetime.strptime(q.end, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    db.execute(
        "UPDATE lane SET start=?,end=?,attempts=0,due=?,state='PENDING',reason=NULL WHERE name=?",
        (q.end, stamp(end + timedelta(days=1)), now + delay, q.lane),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--vault",
        type=Path,
        default=Path(os.getenv("TERRAMIND_SENTINEL_VAULT", "./sentinel-vault")),
    )
    p.add_argument("--status", action="store_true")
    p.add_argument("--once", action="store_true")
    p.add_argument(
        "--retry-lane",
        choices=COLLECTIONS,
        help="Explicitly retry a blocked lane after resolving the source issue",
    )
    p.add_argument("--poll", type=int, default=60)
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--timeout", type=int, default=25)
    p.add_argument("--max-bytes", type=int, default=2 * 1024**3)
    args = p.parse_args()
    if not 5 <= args.poll <= 3600:
        p.error("poll must be between 5 and 3600 seconds")
    vault = Vault(args.vault)
    if args.retry_lane:
        with locked(vault), database(vault) as db, db:
            changed = db.execute(
                "UPDATE lane SET state='PENDING', attempts=0,due=0,reason=NULL WHERE name=? AND state='BLOCKED'",
                (args.retry_lane,),
            ).rowcount
            if changed != 1:
                p.error("lane is not blocked")
        return
    if args.status:
        print(json.dumps(status(vault), indent=2))
        return
    stopped = False

    def stop(*_):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while not stopped:
        try:
            result = advance(
                vault,
                timeout=args.timeout,
                limit=args.limit,
                max_bytes=args.max_bytes,
                stop_requested=lambda: stopped,
            )
            print(json.dumps(result), flush=True)
        except (BlockingIOError, sqlite3.OperationalError):
            print("Sentinel scheduler deferred (another process or database busy)", flush=True)
        if args.once:
            return
        for _ in range(args.poll):
            if stopped:
                break
            time.sleep(1)


if __name__ == "__main__":
    main()
