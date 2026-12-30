"""Persistent local DREAM/CHALLENGER loop; isolated scientific-lab workers.

No network fetch, generated code, new permissions, or real-world interventions.
A rejected claim is a permanent result and a research input, not a target score
to game. New worlds and revised claims retain separate evidence scope.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import signal
import sqlite3
import stat
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import lab_gate, peer, research_portfolio, world_evolution, worlds
from .invention import exact_int, require
from .vault import IntegrityError, Vault, canonical, digest

DB = "dream-loop.sqlite3"
REJECTED = {"CONTRADICTED_IN_SCOPE", "INCONCLUSIVE"}
# Only these audited validators use the seed to determine the evaluated inputs.
SEED_SENSITIVE = {
    "cs.two-sat.v1",
    "materials.virtual-mineral-capture.v1",
    "plant.counterfactual-water.v1",
    "repair.virtual-regeneration-grid.v1",
}
# Models whose seed is used only to order/generate candidates. Unknown models
# conservatively include seed until their semantics have been inspected.
SEED_INVARIANT_MODULES = {
    "physics_world",
    "earth_world",
    "math_world",
    "orbit_world",
    "ocean_world",
    "spacetime_world",
    "matter_world",
    "relativity_world",
    "quantum_world",
    "cosmology_world",
    "marine_ecosystem_world",
    "biology_worlds",
    "preclinical_world",
}
SCOPE = (
    "Local formal or simulation research; counterexample-guided revisions "
    "do not prove the original claim or establish empirical discoveries."
)


def utc():
    return datetime.now(timezone.utc).isoformat()


def shard(root, model):
    require(model in worlds.registry(), "Unregistered DREAM model")
    # Model identifiers are audited registry constants; never accept paths.
    require(all(c.isalnum() or c in ".-_" for c in model), "Invalid model identifier")
    return Path(root) / "labs" / model


def fingerprint(vault, w):
    backend = worlds.model(w["model"])
    value = {k: w[k] for k in ("model", "parameters", "protocol", "claim")}
    module = getattr(backend, "__name__", type(backend).__module__).split(".")[-1]
    if w["model"] in SEED_SENSITIVE or module not in SEED_INVARIANT_MODULES:
        value["seed"] = w["seed"]
    # Earth uses the parent's definition for reference metrics.
    if w["parent"] and hasattr(backend, "compare_reference"):
        parent = vault.verify(w["parent"])
        value["reference"] = {k: parent[k] for k in ("parameters", "protocol", "claim")}
    return digest(canonical(value))


@contextmanager
def state(root, model):
    import fcntl

    path = shard(root, model)
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    st = path.stat()
    require(
        stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077,
        "DREAM shard must be private",
    )
    fd = os.open(path / ".dream-loop.lock", os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with closing(sqlite3.connect(path / DB, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS cursor(
                  id INTEGER PRIMARY KEY CHECK(id=1), next_seed INTEGER NOT NULL,
                  turn TEXT NOT NULL, duplicates INTEGER NOT NULL DEFAULT 0,
                  stagnant INTEGER NOT NULL DEFAULT 0, next_due REAL NOT NULL DEFAULT 0);
                INSERT OR IGNORE INTO cursor(id,next_seed,turn) VALUES(1,0,'revision');
                CREATE TABLE IF NOT EXISTS campaigns(
                  seed INTEGER PRIMARY KEY, ref TEXT NOT NULL UNIQUE,
                  position INTEGER NOT NULL DEFAULT 0, complete INTEGER NOT NULL DEFAULT 0,
                  new_count INTEGER NOT NULL DEFAULT 0);
                CREATE UNIQUE INDEX IF NOT EXISTS one_campaign ON campaigns((1)) WHERE complete=0;
                CREATE TABLE IF NOT EXISTS discoveries(
                  fingerprint TEXT PRIMARY KEY, world TEXT NOT NULL, report TEXT NOT NULL,
                  verdict TEXT NOT NULL, origin TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS revisions(
                  source TEXT PRIMARY KEY, plan TEXT, outcome TEXT,
                  contrast TEXT, contrast_report TEXT, state TEXT NOT NULL DEFAULT 'PENDING',
                  depth INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS imported(summary TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS faults(id INTEGER PRIMARY KEY CHECK(id=1), reason TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS frontier(
                  world TEXT PRIMARY KEY, source TEXT NOT NULL, report TEXT);
                CREATE UNIQUE INDEX IF NOT EXISTS one_frontier ON frontier((1)) WHERE report IS NULL;
            """)
            if "depth" not in {r[1] for r in db.execute("PRAGMA table_info(revisions)")}:
                with db:
                    db.execute("ALTER TABLE revisions ADD COLUMN depth INTEGER NOT NULL DEFAULT 0")
            lab_gate.initialize(db)
            yield Vault(path), db
    finally:
        os.close(fd)


def remember(vault, db, report, origin, *, queue=True, depth=0):
    r = vault.verify(report)
    require(r["schema"] == worlds.REPORT, "Expected Challenger report")
    w = vault.verify(r["world"])
    key = fingerprint(vault, w)
    existing = db.execute("SELECT report FROM discoveries WHERE fingerprint=?", (key,)).fetchone()
    if existing is not None:
        return False
    db.execute(
        "INSERT INTO discoveries VALUES(?,?,?,?,?)", (key, r["world"], report, r["verdict"], origin)
    )
    lab_gate.record(vault, db, report, key, origin)
    if queue and r["verdict"] in REJECTED and depth < 4:
        db.execute("INSERT OR IGNORE INTO revisions(source,depth) VALUES(?,?)", (report, depth))
    return True


def copy_summary(source, dest, summary):
    # Existing audited content-addressed closure. No raw Earth data is exported.
    entries, order, _ = peer.closure(source, [summary], 256 * 1024**2)
    for entry in entries:
        if entry["kind"] == "objects":
            ref = entry["sha256"]
            require(dest.put(source.get(ref)) == ref, "Imported trace mismatch")
    for ref in order:
        require(dest.publish_manifest(source.manifest(ref)) == ref, "Imported manifest mismatch")
    worlds.replay(dest, summary)


def bootstrap(root, source_root, checkpoint):
    """Import previously evaluated campaigns into their corresponding shards."""
    source = Vault(Path(source_root))
    jobs = research_portfolio.status(source, checkpoint)["jobs"]
    result = {}
    for job in jobs:
        if not job["summary"]:
            continue
        name = job["model"]
        with state(root, name) as (v, db):
            if db.execute("SELECT 1 FROM imported WHERE summary=?", (job["summary"],)).fetchone():
                continue
            copy_summary(source, v, job["summary"])
            summary = v.verify(job["summary"])
            count = 0
            with db:
                for ref in summary["reports"]:
                    count += remember(v, db, ref, "IMPORTED")
                db.execute("INSERT INTO imported VALUES(?)", (job["summary"],))
            result[name] = count
    return result


def contrast(vault, db, source):
    """One bounded parameter contrast; never change the claim or tolerance."""
    r = vault.verify(source)
    w = vault.verify(r["world"])
    if not any(type(x) in (int, float) for x in w["parameters"].values()):
        return None
    # No material redesign, biological sequences, or arbitrary nested mutation.
    # Registered dimensionless model parameters only, within witnessed ranges.
    candidates = db.execute(
        "SELECT world FROM discoveries ORDER BY fingerprint LIMIT 128"
    ).fetchall()
    for other in candidates:
        o = vault.verify(other["world"])
        for key, x in sorted(w["parameters"].items()):
            y = o["parameters"].get(key)
            if type(x) not in (int, float) or type(y) not in (int, float) or x == y:
                continue
            if not math.isfinite(x) or not math.isfinite(y):
                continue
            n = (x + y) / 2
            if type(x) is int:
                n = int(n)
            if n == x or n == y:
                continue
            # Avoid inflating the frontier with vanishingly small numerical
            # perturbations. This is a search resolution, not a proof rule.
            if abs(n - x) < 1e-6 * max(1, abs(x), abs(y)):
                continue
            try:
                definition = worlds.definition(
                    w["model"],
                    {**w["parameters"], key: n},
                    w["protocol"],
                    w["claim"],
                    utc(),
                    w["seed"],
                    r["world"],
                )
            except ValueError:
                continue
            fp = fingerprint(vault, definition)
            if db.execute("SELECT 1 FROM discoveries WHERE fingerprint=?", (fp,)).fetchone():
                continue
            return worlds.create(vault, definition)
    return None


def revise(vault, db, row):
    source = row["source"]
    # This replays the disqualified original; neither changing the original
    # verdict nor selecting a weak validation rule can make it pass.
    worlds.replay(vault, source)
    p = row["plan"]
    if p is None:
        p = world_evolution.plan(vault, source)
        with db:
            db.execute("UPDATE revisions SET plan=? WHERE source=?", (p, source))
    o = row["outcome"]
    if o is None:
        o = world_evolution.assess(vault, p)
        world_evolution.replay(vault, o)
        with db:
            db.execute("UPDATE revisions SET outcome=? WHERE source=?", (o, source))
    outcome = vault.verify(o)
    # The evolution layer includes an anti-tautology gate. Do not turn a
    # formally true but rejected repair into an approved research revision.
    for result in outcome["results"]:
        with db:
            remember(
                vault,
                db,
                result["report"],
                "REVISION_GATE_REJECTED"
                if result["status"].startswith("REJECTED_")
                else "REVISION",
                queue=not result["status"].startswith("REJECTED_"),
                depth=row["depth"] + 1,
            )
    c, cr = row["contrast"], row["contrast_report"]
    if outcome["decision"] in ("NO_APPLICABLE_REVISION", "NO_PROMOTION") and c is None:
        c = contrast(vault, db, source)
        if c is not None:
            with db:
                db.execute("UPDATE revisions SET contrast=? WHERE source=?", (c, source))
    if c is not None and cr is None:
        cr = worlds.challenge(vault, c)
        worlds.replay(vault, cr)
        with db:
            remember(vault, db, cr, "CONTRAST", depth=row["depth"] + 1)
            db.execute("UPDATE revisions SET contrast_report=? WHERE source=?", (cr, source))
    with db:
        db.execute("UPDATE revisions SET state='COMPLETE' WHERE source=?", (source,))
    return {
        "action": "REVISED",
        "source": source,
        "outcome": o,
        "decision": outcome["decision"],
        "contrast": cr,
    }


def advance_frontier(vault, db):
    # Explore an untested contrast in the existing typed model even after the
    # generator's fixed seed population is exhausted. Prefer counterevidence,
    # but never change claims, tolerances, or adjudication rules.
    row = db.execute("SELECT * FROM frontier WHERE report IS NULL").fetchone()
    if row is None:
        sources = db.execute(
            """SELECT report FROM discoveries ORDER BY
               CASE verdict WHEN 'CONTRADICTED_IN_SCOPE' THEN 0
               WHEN 'INCONCLUSIVE' THEN 1 ELSE 2 END, fingerprint LIMIT 16"""
        ).fetchall()
        for item in sources:
            candidate = contrast(vault, db, item["report"])
            if candidate is not None:
                with db:
                    db.execute(
                        "INSERT INTO frontier(world,source) VALUES(?,?)",
                        (candidate, item["report"]),
                    )
                row = db.execute("SELECT * FROM frontier WHERE world=?", (candidate,)).fetchone()
                break
    if row is None:
        return None
    report = worlds.challenge(vault, row["world"])
    worlds.replay(vault, report)
    with db:
        remember(vault, db, report, "FRONTIER")
        db.execute("UPDATE frontier SET report=? WHERE world=?", (report, row["world"]))
        db.execute("UPDATE cursor SET stagnant=0,next_due=0 WHERE id=1")
    return {
        "action": "FRONTIER_ASSESSED",
        "source": row["source"],
        "report": report,
        "verdict": vault.manifest(report)["verdict"],
    }


def discover(vault, db, name):
    if db.execute("SELECT 1 FROM frontier WHERE report IS NULL").fetchone():
        return advance_frontier(vault, db)
    row = db.execute("SELECT * FROM campaigns WHERE complete=0").fetchone()
    if row is None:
        cur = db.execute("SELECT next_seed,next_due FROM cursor WHERE id=1").fetchone()
        if cur["next_due"] > time.time():
            return {"action": "WAITING_FOR_NEW_FRONTIER"}
        seed = cur["next_seed"]
        require(exact_int(seed, 0, 2**63 - 2), "DREAM seed exhausted")
        ref = worlds.generate(vault, name, seed)
        with db:
            db.execute("INSERT INTO campaigns(seed,ref) VALUES(?,?)", (seed, ref))
            db.execute("UPDATE cursor SET next_seed=next_seed+1 WHERE id=1")
        row = db.execute("SELECT * FROM campaigns WHERE seed=?", (seed,)).fetchone()
    campaign = vault.verify(row["ref"])
    for position in range(row["position"], len(campaign["worlds"])):
        ref = campaign["worlds"][position]
        w = vault.verify(ref)
        fp = fingerprint(vault, w)
        old = db.execute("SELECT report FROM discoveries WHERE fingerprint=?", (fp,)).fetchone()
        if old:
            # Record repeated proposals as duplicates, not new research.
            with db:
                db.execute(
                    "UPDATE campaigns SET position=? WHERE seed=?", (position + 1, row["seed"])
                )
                db.execute("UPDATE cursor SET duplicates=duplicates+1 WHERE id=1")
            continue
        report = worlds.challenge(vault, ref)
        worlds.replay(vault, report)
        with db:
            remember(vault, db, report, "DREAM")
            db.execute(
                "UPDATE campaigns SET position=?,new_count=new_count+1 WHERE seed=?",
                (position + 1, row["seed"]),
            )
        return {
            "action": "ASSESSED",
            "report": report,
            "verdict": vault.manifest(report)["verdict"],
        }
    with db:
        db.execute("UPDATE campaigns SET complete=1 WHERE seed=?", (row["seed"],))
        if row["new_count"]:
            db.execute("UPDATE cursor SET stagnant=0,next_due=0 WHERE id=1")
        else:
            db.execute("UPDATE cursor SET stagnant=stagnant+1 WHERE id=1")
            if db.execute("SELECT stagnant FROM cursor").fetchone()[0] >= 3:
                db.execute("UPDATE cursor SET next_due=? WHERE id=1", (time.time() + 300,))
    if not row["new_count"]:
        frontier = advance_frontier(vault, db)
        if frontier is not None:
            return frontier
    return {"action": "CAMPAIGN_EXHAUSTED", "campaign": row["ref"]}


def advance_model(root, name):
    os.umask(0o077)
    with state(root, name) as (vault, db):
        fault = db.execute("SELECT reason FROM faults WHERE id=1").fetchone()
        if fault:
            return {"model": name, "action": "BLOCKED_LAB", "reason": fault["reason"]}
        try:
            # Revisit previously generated candidates without starving new DREAM work.
            lab_gate.backfill(vault, db, limit=2)
            pending = db.execute(
                "SELECT * FROM revisions WHERE state='PENDING' ORDER BY depth,source LIMIT 1"
            ).fetchone()
            turn = db.execute("SELECT turn FROM cursor WHERE id=1").fetchone()[0]
            if pending is not None and turn == "revision":
                result = revise(vault, db, pending)
                with db:
                    db.execute("UPDATE cursor SET turn='discover' WHERE id=1")
            else:
                result = discover(vault, db, name)
                if result["action"] == "WAITING_FOR_NEW_FRONTIER" and pending:
                    result = revise(vault, db, pending)
                with db:
                    db.execute("UPDATE cursor SET turn='revision' WHERE id=1")
            return {"model": name, **result}
        except (IntegrityError, ValueError) as exc:
            # Halt only the invalid scientific lane. No retries can turn
            # corrupt evidence into a pass; other isolated labs continue.
            with db:
                db.execute("INSERT OR IGNORE INTO faults VALUES(1,?)", (str(exc)[:200],))
            return {"model": name, "action": "BLOCKED_LAB", "reason": str(exc)[:200]}


def status(root, models, verify=False):
    result = []
    for model in models:
        path = shard(root, model)
        if not (path / DB).exists():
            continue
        v = Vault(path)
        with closing(sqlite3.connect((path / DB).resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT verdict,origin,count(*) n FROM discoveries GROUP BY verdict,origin"
            ).fetchall()
            revisions = db.execute(
                "SELECT state,count(*) n FROM revisions GROUP BY state"
            ).fetchall()
            cur = db.execute("SELECT duplicates,stagnant,next_due FROM cursor").fetchone()
            fault = db.execute("SELECT reason FROM faults WHERE id=1").fetchone()
            if verify:
                for row in db.execute("SELECT * FROM discoveries"):
                    r = v.verify(row["report"])
                    require(
                        r["world"] == row["world"]
                        and r["verdict"] == row["verdict"]
                        and fingerprint(v, v.verify(row["world"])) == row["fingerprint"],
                        "DREAM discovery index mismatch",
                    )
                    worlds.replay(v, row["report"])
                for row in db.execute("SELECT * FROM campaigns"):
                    campaign = v.verify(row["ref"])
                    require(
                        campaign["model"] == model
                        and campaign["seed"] == row["seed"]
                        and 0 <= row["position"] <= len(campaign["worlds"]),
                        "DREAM campaign index mismatch",
                    )
                for row in db.execute("SELECT * FROM frontier WHERE report IS NOT NULL"):
                    report = v.verify(row["report"])
                    source = v.verify(row["source"])
                    w, previous = v.verify(row["world"]), v.verify(source["world"])
                    require(
                        report["world"] == row["world"]
                        and w["parent"] == source["world"]
                        and w["claim"] == previous["claim"]
                        and w["protocol"] == previous["protocol"],
                        "DREAM frontier lineage mismatch",
                    )
                    worlds.replay(v, row["report"])
                for row in db.execute("SELECT * FROM revisions WHERE state='COMPLETE'"):
                    outcome = v.verify(row["outcome"])
                    require(
                        v.verify(outcome["plan"])["source_report"] == row["source"],
                        "DREAM revision index mismatch",
                    )
                    world_evolution.replay(v, row["outcome"])
                    if row["contrast_report"]:
                        report = v.verify(row["contrast_report"])
                        require(report["world"] == row["contrast"], "DREAM contrast mismatch")
                        worlds.replay(v, row["contrast_report"])
            result.append(
                {
                    "model": model,
                    "verdicts": [dict(r) for r in rows],
                    "revisions": [dict(r) for r in revisions],
                    "duplicates": cur["duplicates"],
                    "frontier_stagnant": cur["stagnant"],
                    "next_discovery_at": cur["next_due"],
                    "blocked": fault["reason"] if fault else None,
                    "lab_verification": lab_gate.summary(v, db, rerun=verify),
                }
            )
    return {"scope": SCOPE, "labs": result, "verified": verify}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--vault",
        type=Path,
        default=Path(os.environ.get("TERRAMIND_DREAM_VAULT", ".terramind-dream")),
    )
    p.add_argument("--models", nargs="+", default=sorted(worlds.registry()))
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--rounds", type=int, default=0, help="0: continuous until stopped")
    p.add_argument("--poll", type=int, default=5)
    p.add_argument("--max-bytes", type=int, default=2 * 1024**3)
    p.add_argument("--status", action="store_true")
    p.add_argument("--verify", action="store_true")
    p.add_argument("--lab-report", action="store_true")
    p.add_argument("--lab-backfill", action="store_true")
    p.add_argument("--backfill-per-lab", type=int, default=8)
    p.add_argument("--knowledge-vault", type=Path)
    p.add_argument("--reference-vault", type=Path)
    p.add_argument("--preclinical-vault", type=Path)
    p.add_argument("--preclinical-report")
    p.add_argument("--factorial-vault", type=Path)
    p.add_argument("--factorial-report")
    p.add_argument(
        "--factorial-source",
        type=Path,
        help="Run the bounded registered measured factorial experiment",
    )
    p.add_argument(
        "--factorial-measurements", type=Path, help="Pinned canonical measurement table (optional)"
    )

    p.add_argument("--import-vault", type=Path)
    p.add_argument("--import-portfolio")
    a = p.parse_args(argv)
    require(
        len(a.models) == len(set(a.models))
        and all(m in worlds.registry() for m in a.models)
        and exact_int(a.workers, 1, 8)
        and exact_int(a.rounds, 0, 100000)
        and exact_int(a.poll, 1, 3600)
        and exact_int(a.max_bytes, 1024**2, 20 * 1024**3),
        "Invalid DREAM budget or model",
    )
    require(bool(a.import_vault) == bool(a.import_portfolio), "Both import arguments required")
    require(
        bool(a.preclinical_vault) == bool(a.preclinical_report)
        and (a.preclinical_report is None or a.lab_report),
        "Preclinical evidence requires both arguments and --lab-report",
    )
    if a.factorial_source is not None:
        require(
            a.factorial_vault is not None
            and a.factorial_report is None
            and not (a.lab_report or a.lab_backfill or a.status or a.verify or a.import_vault)
            and a.preclinical_report is None
            and a.rounds in (0, 1),
            "Factorial source runs one frozen experiment in its own vault",
        )
        os.umask(0o077)
        from . import factorial_evidence

        print(
            json.dumps(
                factorial_evidence.run_reference(
                    Vault(a.factorial_vault), a.factorial_source, a.factorial_measurements
                ),
                indent=2,
            )
        )
        return 0
    require(
        bool(a.factorial_vault) == bool(a.factorial_report)
        and (a.factorial_report is None or a.lab_report)
        and a.factorial_measurements is None,
        "Factorial evidence requires both arguments and --lab-report or a registered source",
    )
    os.umask(0o077)
    a.vault.mkdir(mode=0o700, parents=True, exist_ok=True)
    if a.lab_backfill:
        require(exact_int(a.backfill_per_lab, 1, 32), "Invalid lab backfill budget")
        print(json.dumps(lab_gate.backfill_models(a.vault, a.models, a.backfill_per_lab), indent=2))
        return 0
    if a.lab_report:
        print(
            json.dumps(
                lab_gate.report(
                    a.vault,
                    a.models,
                    a.knowledge_vault,
                    a.reference_vault,
                    rerun=a.verify,
                    preclinical_root=a.preclinical_vault,
                    preclinical_report=a.preclinical_report,
                    factorial_root=a.factorial_vault,
                    factorial_report=a.factorial_report,
                ),
                indent=2,
            )
        )
        return 0
    if a.status or a.verify:
        print(json.dumps(status(a.vault, a.models, a.verify), indent=2))
        return 0
    if a.import_vault:
        print(
            json.dumps({"imported": bootstrap(a.vault, a.import_vault, a.import_portfolio)}),
            flush=True,
        )
    from .service import Config, storage_ok

    config = Config(max_bytes=a.max_bytes, reserve=512 * 1024**2)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    # Process workers own distinct model vaults. Network retrieval happens in
    # the separate autonomous service, so provider delays never stop this loop.
    with ProcessPoolExecutor(max_workers=a.workers) as pool:
        completed = 0
        while not stop.is_set() and (a.rounds == 0 or completed < a.rounds):
            if not storage_ok(Vault(a.vault), config):
                print(json.dumps({"action": "PAUSED_STORAGE"}), flush=True)
                break
            for start in range(0, len(a.models), a.workers):
                if stop.is_set() or not storage_ok(Vault(a.vault), config):
                    break
                futures = [
                    pool.submit(advance_model, a.vault, name)
                    for name in a.models[start : start + a.workers]
                ]
                for name, f in zip(a.models[start : start + a.workers], futures):
                    try:
                        print(json.dumps(f.result()), flush=True)
                    except (IntegrityError, ValueError, OSError) as exc:
                        print(
                            json.dumps(
                                {"action": "LAB_ERROR", "model": name, "reason": str(exc)[:200]}
                            ),
                            flush=True,
                        )
            completed += 1
            if a.rounds == 0 or completed < a.rounds:
                stop.wait(a.poll)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
