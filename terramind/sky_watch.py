"""Persistent bounded, unattended astronomical archive survey.

Alternates a Kepler stellar-catalog keyset cursor with TESS sky-tile samples.
The loop never publishes outside its local Vault; coverage is explicit.
"""

import argparse
import json
import os
import signal
import sqlite3
import stat
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path

from . import astronomy, eagle_eye_sky, eagle_eye_tess, eagle_eye_tile, planet_catalog
from . import sky_sources as src
from .invention import exact_int, require
from .online_research import FetchError
from .service import Config, storage_ok
from .vault import IntegrityError, Vault

DB = "sky-watch.sqlite3"


@contextmanager
def state(vault):
    import fcntl

    vault.root.mkdir(parents=True, exist_ok=True, mode=0o700)
    st = vault.root.stat()
    require(
        stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077,
        "Sky Vault must be owner-only",
    )
    fd = os.open(vault.root / ".sky-watch.lock", os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with closing(sqlite3.connect(vault.root / DB, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS cursor (id INTEGER PRIMARY KEY CHECK(id=1),
                lane TEXT NOT NULL, kepler INTEGER NOT NULL, tile INTEGER NOT NULL, exhausted INTEGER NOT NULL);
            INSERT OR IGNORE INTO cursor VALUES(1,'kepler',0,0,0);
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY, lane TEXT NOT NULL, cursor INTEGER NOT NULL,
                target INTEGER, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                due REAL NOT NULL DEFAULT 0, sky TEXT, followup TEXT, reason TEXT);
            CREATE UNIQUE INDEX IF NOT EXISTS one_sky_job ON jobs((1)) WHERE state='PENDING';
            CREATE TABLE IF NOT EXISTS cache (job INTEGER NOT NULL, label TEXT NOT NULL,
                ref TEXT NOT NULL, PRIMARY KEY(job,label));
            """)
            yield db
    finally:
        os.close(fd)


class BudgetPause(Exception):
    pass


class SurveyStop(Exception):
    pass


def parse_source(fn, *args):
    try:
        return fn(*args)
    except FetchError:
        raise
    except (ValueError, UnicodeError) as exc:
        raise FetchError("invalid-provider-data") from exc


class Work:
    def __init__(self, vault, db, job, config, fetcher, stopping):
        self.vault, self.db, self.job, self.config, self.fetcher = vault, db, job, config, fetcher

        self.stopping = stopping

    def saved(self, label):
        row = self.db.execute(
            "SELECT ref FROM cache WHERE job=? AND label=?", (self.job, label)
        ).fetchone()
        return row["ref"] if row else None

    def save(self, label, ref):
        self.vault.verify(ref)
        with self.db:
            self.db.execute("INSERT INTO cache VALUES(?,?,?)", (self.job, label, ref))
        return ref

    def get(self, url, provider, limit=src.META_LIMIT):
        if self.stopping():
            raise SurveyStop()
        label = "source:" + url
        ref = self.saved(label)
        if ref:
            return ref, src.source(self.vault, ref, provider, url, limit)
        if not storage_ok(self.vault, self.config):
            raise BudgetPause()
        ref = src.archive(self.vault, url, provider, limit, self.config.timeout, self.fetcher)
        raw = src.source(self.vault, ref, provider, url, limit)
        # Never pin a transient MAST long-poll response as completed data.
        if url.startswith(src.MAST + "?"):
            response = parse_source(src._parse_json, raw)
            if not isinstance(response, dict):
                raise FetchError("invalid-provider-data")
            if response.get("status") in ("EXECUTING", "QUEUED"):
                raise FetchError("mast-pending", True, 30)
        self.save(label, ref)
        return ref, raw

    def artifact(self, label, fn):
        if self.stopping():
            raise SurveyStop()
        ref = self.saved(label)
        if ref:
            self.vault.verify(ref)
            return ref
        if not storage_ok(self.vault, self.config):
            raise BudgetPause()
        return self.save(label, fn())

    def target(self, value):
        with self.db:
            self.db.execute("UPDATE jobs SET target=? WHERE id=?", (value, self.job))

    def kepler(self, cursor):
        _, raw = self.get(src.target_url(cursor), "NASA-EXOPLANET-ARCHIVE-STELLAR")
        target = parse_source(src.next_target, raw, cursor)
        if target is None:
            return None, None, None, "KEPLER_CATALOG_EXHAUSTED"
        self.target(target)
        _, raw = self.get(src.kepler_dir(target), "NASA-MAST-KEPLER-LIST")
        files = parse_source(src.kepler_files, raw, target)
        if len(files) < 3:
            return target, None, None, "INSUFFICIENT_KEPLER_ARCHIVES"
        # Freeze selection from directory names alone. Exclude the last file
        # when possible to avoid the often shortened final quarter.
        chosen = files[-4:-1] if len(files) >= 4 else files
        curves = []
        for url in chosen:
            acq, _ = self.get(url, "NASA-MAST-KEPLER", src.FITS_LIMIT)

            def decode(acq=acq, url=url):
                try:
                    return astronomy.decode_kepler(self.vault, acq)
                except IntegrityError as exc:
                    if "matching official public archive copy required" not in str(exc):
                        raise
                    mirror = (
                        "https://stpubdata.s3.amazonaws.com/kepler/public/lightcurves/"
                        + url.removeprefix(src.KEPLER)
                    )
                    other, _ = self.get(mirror, "NASA-MAST-KEPLER", src.FITS_LIMIT)
                    return astronomy.decode_kepler(self.vault, acq, other)

            curves.append(self.artifact("decoded:" + url, decode))
        curves.sort(key=lambda r: self.vault.verify(r)["quarter"])
        try:
            h = self.artifact(
                "hypothesis", lambda: astronomy.discover_dimming(self.vault, curves[0])
            )
        except ValueError as exc:
            if isinstance(exc, IntegrityError) or not str(exc).startswith(
                ("Insufficient training", "No finite", "Periodogram")
            ):
                raise
            return target, None, None, "NO_ESTIMABLE_KEPLER_CANDIDATE"

        def catalog():
            _, body = self.get(planet_catalog.url(target), "NASA-EXOPLANET-ARCHIVE-KOI")
            return planet_catalog.acquire(
                self.vault,
                target,
                timeout=self.config.timeout,
                fetcher=lambda *_: (body, {"content-type": "application/json"}),
            )

        k = self.artifact("koi", catalog)
        sky = self.artifact("sky", lambda: eagle_eye_sky.run(self.vault, h, curves[1:], k))
        with self.db:
            self.db.execute("UPDATE jobs SET sky=? WHERE id=?", (sky, self.job))
        report = eagle_eye_sky.results(self.vault, sky)
        require(report["target"] == target, "Cached sky target mismatch")
        if not any(r["verdict"] == "survives_registered_checks" for r in report["candidates"]):
            return target, sky, None, "NO_KEPLER_SURVIVOR"
        match, raw = self.get(src.crossmatch_url(target), "NASA-MAST-TIC")
        tic = parse_source(src.crossmatch, raw, target)
        if tic is None:
            return target, sky, None, "NO_UNIQUE_TIC_MATCH"
        _, raw = self.get(src.observations_url(tic), "NASA-MAST-TESS-OBS")
        rows = parse_source(src.mast_rows, raw, 100)
        filenames = src.tess_products(rows, tic)
        if not filenames:
            for obsid in src.observation_ids(rows, tic)[:2]:
                _, body = self.get(src.products_url(obsid), "NASA-MAST-TESS-PRODUCTS")
                filenames.extend(src.tess_products(parse_source(src.mast_rows, body, 100), tic))
                if filenames:
                    break
        if not filenames:
            return target, sky, None, "NO_TESS_LIGHT_CURVE"
        tess, _ = self.get(src.tess_url(min(filenames), tic), "NASA-MAST-TESS", src.FITS_LIMIT)
        follow = self.artifact(
            "tess-followup", lambda: eagle_eye_tess.run(self.vault, sky, match, tess)
        )
        receipt = self.vault.verify(follow)
        require(
            receipt["sky"] == sky and receipt["tess"] == tess and receipt["crossmatch"] == match,
            "Cached follow-up mismatch",
        )
        return target, sky, follow, "CROSS_TELESCOPE_CHECKED"

    def tile(self, tile):
        cat, raw = self.get(src.tile_url(tile), "NASA-MAST-TESS-TILE")
        rows = parse_source(src.tile_sample, raw, tile)
        # Rotate distinct targets on each revisit of the same tile. The
        # archived page and previous-job count fix the sample across restarts.
        unique = {}
        for tic, obsid, row in rows:
            unique.setdefault(tic, (tic, obsid, row))
        rows = list(unique.values())
        visits = self.db.execute(
            "SELECT count(*) FROM jobs WHERE lane='tile' AND cursor=? AND id<?",
            (tile, self.job),
        ).fetchone()[0]
        offset = visits % len(rows) if rows else 0
        rows = rows[offset:] + rows[:offset]
        # Sample one public target per tile; never claim complete coverage.
        for tic, obsid, row in rows[:2]:
            names = src.tess_products([row], tic)
            if not names:
                _, raw = self.get(src.products_url(obsid), "NASA-MAST-TESS-PRODUCTS")
                names = src.tess_products(parse_source(src.mast_rows, raw, 100), tic)
            if names:
                self.target(tic)
                tess, _ = self.get(src.tess_url(names[0], tic), "NASA-MAST-TESS", src.FITS_LIMIT)
                report = self.artifact(
                    "tile-report",
                    lambda tess=tess, tic=tic: eagle_eye_tile.run(self.vault, tile, cat, tess, tic),
                )
                receipt = self.vault.verify(report)
                require(
                    receipt["tile"] == tile
                    and receipt["tic"] == tic
                    and receipt["catalog"] == cat
                    and receipt["tess"] == tess,
                    "Cached tile mismatch",
                )
                return tic, report, None, "ONE_TARGET_SAMPLE"
        return None, None, None, "NO_SAMPLED_TESS_LIGHT_CURVE"


def step(vault, db, config, *, now=None, fetcher=src.fetch, stopping=lambda: False):
    now = time.time() if now is None else now
    if stopping():
        return "STOPPING"
    if db.execute("SELECT 1 FROM jobs WHERE state='BLOCKED_INTEGRITY'").fetchone():
        return "BLOCKED_INTEGRITY"
    if not storage_ok(vault, config):
        return "PAUSED_STORAGE"
    job = db.execute("SELECT * FROM jobs WHERE state='PENDING'").fetchone()
    if job is None:
        cur = db.execute("SELECT * FROM cursor WHERE id=1").fetchone()
        lane = "tile" if cur["exhausted"] else cur["lane"]
        with db:
            ident = db.execute(
                "INSERT INTO jobs(lane,cursor,state) VALUES(?,?,'PENDING')", (lane, cur[lane])
            ).lastrowid
        job = db.execute("SELECT * FROM jobs WHERE id=?", (ident,)).fetchone()
    if job["due"] > now:
        return "WAITING"
    w = Work(vault, db, job["id"], config, fetcher, stopping)
    count = job["attempts"]
    try:
        target, sky, followup, reason = (
            w.kepler(job["cursor"]) if job["lane"] == "kepler" else w.tile(job["cursor"])
        )
        state = "COMPLETE"
    except BudgetPause:
        return "PAUSED_STORAGE"
    except SurveyStop:
        return "STOPPING"
    except FetchError as exc:
        count = job["attempts"] + (exc.code not in ("provider-cooldown", "mast-pending"))
        # Long polls have a bounded retry budget too; no endless restart loop.
        if exc.code == "mast-pending":
            count = job["attempts"] + 1
        if exc.retryable and count < 3:
            with db:
                db.execute(
                    "UPDATE jobs SET attempts=?,due=?,reason=? WHERE id=?",
                    (
                        count,
                        now + max(60, exc.retry_after, 60 * 2 ** min(count, 5)),
                        exc.code,
                        job["id"],
                    ),
                )
            return "DEFERRED"
        target = None
        sky = followup = None
        reason = exc.code
        state = "FAILED"
    except ValueError as exc:
        # Integrity errors on archived bytes fail closed; external provider
        # errors remain auditable instead of advancing a guessed cursor.
        if isinstance(exc, IntegrityError):
            with db:
                db.execute(
                    "UPDATE jobs SET state='BLOCKED_INTEGRITY',reason=? WHERE id=?",
                    (str(exc)[:180], job["id"]),
                )
            return "BLOCKED_INTEGRITY"
        target = None
        sky = followup = None
        reason = str(exc)[:180]
        state = "FAILED"
    row = db.execute("SELECT * FROM jobs WHERE id=?", (job["id"],)).fetchone()
    target = target if target is not None else row["target"]
    sky = sky or row["sky"]
    with db:
        db.execute(
            "UPDATE jobs SET target=?,sky=?,followup=?,state=?,reason=?,attempts=? WHERE id=?",
            (target, sky, followup, state, reason, count, job["id"]),
        )
        if job["lane"] == "kepler":
            if reason == "KEPLER_CATALOG_EXHAUSTED":
                db.execute("UPDATE cursor SET exhausted=1,lane='tile' WHERE id=1")
            elif target is not None:
                db.execute("UPDATE cursor SET kepler=?,lane='tile' WHERE id=1", (target,))
            else:
                db.execute("UPDATE cursor SET lane='tile' WHERE id=1")
        else:
            db.execute(
                "UPDATE cursor SET tile=?,lane='kepler' WHERE id=1",
                ((job["cursor"] + 1) % src.TILES,),
            )
    return state


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--vault", type=Path, default=Path(os.environ.get("TERRAMIND_SKY_VAULT", ".terramind-sky"))
    )
    p.add_argument("--poll", type=int, default=3600)
    p.add_argument("--once", action="store_true")
    p.add_argument("--status", action="store_true")
    p.add_argument("--max-bytes", type=int, default=20 * 1024**3)
    p.add_argument("--timeout", type=int, default=20)
    a = p.parse_args(argv)
    require(exact_int(a.poll, 60, 86400), "Invalid survey interval")
    os.umask(0o077)
    vault = Vault(a.vault)
    if a.status:
        if not (vault.root / DB).exists():
            print(json.dumps({"service": "NOT_STARTED"}))
            return 0
        with sqlite3.connect((vault.root / DB).resolve().as_uri() + "?mode=ro", uri=True) as db:
            db.row_factory = sqlite3.Row
            print(
                json.dumps(
                    {
                        "cursor": dict(db.execute("SELECT * FROM cursor").fetchone()),
                        "recent": [
                            dict(r)
                            for r in db.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 20")
                        ],
                    },
                    indent=2,
                )
            )
        return 0
    config = Config(max_bytes=a.max_bytes, timeout=a.timeout)
    config.validate()
    astronomy.dependencies()
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    with state(vault) as db:
        while not stop.is_set():
            print(step(vault, db, config, stopping=stop.is_set), flush=True)
            if a.once:
                break
            stop.wait(a.poll)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
