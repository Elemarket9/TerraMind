"""Durable dual-lane scientific research coordination, not a scientific verdict."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import os
import sqlite3

from . import online_research as online, research_portfolio as portfolio, worlds
from .invention import address, exact_int, keys, require, timestamp

PLAN = "terramind.research-cycle-plan.v1"
CHECKPOINT = "terramind.research-cycle-checkpoint.v1"
SCHEMAS = (PLAN, CHECKPOINT)


def validate(value):
    if value.get("schema") == PLAN:
        require(
            keys(value, "schema created_at online portfolio")
            and timestamp(value["created_at"])
            and address(value["online"])
            and address(value["portfolio"]),
            "Invalid research cycle plan",
        )
    else:
        require(
            value.get("schema") == CHECKPOINT
            and keys(value, "schema plan online portfolio")
            and all(address(value[k]) for k in ("plan", "online", "portfolio")),
            "Invalid research cycle checkpoint",
        )


def _verified(vault, ref, schema):
    require(vault.manifest(ref)["schema"] == schema, "Research cycle reference schema mismatch")
    return vault.verify(ref)


def _lane(vault, ref, plan, progress_schemas, result_key):
    if ref == plan:
        return []
    schema = vault.manifest(ref)["schema"]
    require(schema in progress_schemas, "Research cycle reference schema mismatch")
    m = _verified(vault, ref, schema)
    require(m["plan"] == plan, "Research cycle checkpoint belongs to another lane plan")
    return m[result_key]


def verify_links(vault, value):
    if value["schema"] == PLAN:
        op = _verified(vault, value["online"], online.PLAN)
        pp = _verified(vault, value["portfolio"], portfolio.PLAN)
        require(
            op["created_at"] == pp["created_at"] == value["created_at"]
            and set(op["domains"]) == {worlds.model(m).DOMAIN for m in pp["models"]},
            "Research cycle lane scope or creation time mismatch",
        )
    else:
        plan = _verified(vault, value["plan"], PLAN)
        _lane(vault, value["online"], plan["online"], online.PROGRESS_SCHEMAS, "results")
        _lane(vault, value["portfolio"], plan["portfolio"], (portfolio.PROGRESS,), "summaries")


def freeze(vault, models=None, seeds=None, providers=None, rows=5, ocean=None, created_at=None):
    ts = created_at or datetime.now(timezone.utc).isoformat()
    pp = portfolio.freeze(vault, models, seeds, ts)
    domains = sorted({worlds.model(m).DOMAIN for m in vault.manifest(pp)["models"]})
    op = online.freeze(vault, domains, providers, rows, ocean, ts)
    value = {"schema": PLAN, "created_at": ts, "online": op, "portfolio": pp}
    verify_links(vault, value)
    return vault.publish_manifest(value)


def _read(vault, root):
    m = vault.manifest(root)
    if m["schema"] == PLAN:
        _verified(vault, root, PLAN)
        return root, {
            "schema": CHECKPOINT,
            "plan": root,
            "online": m["online"],
            "portfolio": m["portfolio"],
        }
    m = _verified(vault, root, CHECKPOINT)
    return m["plan"], m


def _prefix(vault, old, new):
    if old == new:
        return True
    m = vault.manifest(new)
    if m["schema"] not in (*online.PROGRESS_SCHEMAS, portfolio.PROGRESS):
        return False
    if old == m["plan"]:
        return True
    prior = vault.manifest(old)
    if m["schema"] in online.PROGRESS_SCHEMAS:
        return prior["schema"] in online.PROGRESS_SCHEMAS and online.extends(vault, old, new)
    if prior["schema"] != m["schema"] or prior["plan"] != m["plan"]:
        return False
    return m["summaries"][: len(prior["summaries"])] == prior["summaries"]


@contextmanager
def _state(vault):
    if os.name != "posix":
        raise ValueError("Research cycle runner requires POSIX or WSL")
    import fcntl

    vault.root.mkdir(parents=True, exist_ok=True)
    fd = os.open(
        vault.root / ".research-cycle.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600
    )
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("A research cycle runner is already active for this Vault") from exc
        db = sqlite3.connect(vault.root / "research-cycle.sqlite3", timeout=5)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS progress(plan TEXT PRIMARY KEY, checkpoint TEXT NOT NULL)"
            )
            db.commit()
            yield db
        finally:
            db.close()
    finally:
        os.close(fd)


def _latest(vault, root, db):
    plan, state = _read(vault, root)
    saved = db.execute("SELECT checkpoint FROM progress WHERE plan=?", (plan,)).fetchone()
    if saved:
        saved_plan, current = _read(vault, saved[0])
        require(saved_plan == plan, "Saved research cycle plan mismatch")
        if all(_prefix(vault, state[k], current[k]) for k in ("online", "portfolio")):
            return saved[0], current
        require(
            all(_prefix(vault, current[k], state[k]) for k in ("online", "portfolio")),
            "Conflicting research cycle checkpoints",
        )
    return root, state


def advance(
    vault, root, local_limit=2, online_limit=4, attempts=2, timeout=20, byte_limit=online.MAX_BYTES
):
    require(
        exact_int(local_limit, 0, portfolio.MAX_CAMPAIGNS)
        and exact_int(online_limit, 0, online.MAX_JOBS)
        and local_limit + online_limit > 0
        and exact_int(attempts, 1, 3)
        and exact_int(timeout, 2, 30)
        and exact_int(byte_limit, 1024, online.MAX_BYTES),
        "Invalid research cycle budget",
    )
    with _state(vault) as db:
        root, state = _latest(vault, root, db)
        # Verify the previous scientific prefix by computation, not just by hash.
        _replay_lanes(vault, state)

        def save():
            ref = vault.publish_manifest(dict(state))
            with db:
                db.execute(
                    "INSERT INTO progress(plan,checkpoint) VALUES(?,?) "
                    "ON CONFLICT(plan) DO UPDATE SET checkpoint=excluded.checkpoint",
                    (state["plan"], ref),
                )
            return ref

        # Local experiments continue even when a public provider is throttled.
        emitted = False
        for lane, limit, runner in (
            (
                "portfolio",
                local_limit,
                lambda: portfolio.advance(vault, state["portfolio"], local_limit),
            ),
            (
                "online",
                online_limit,
                lambda: online.advance(
                    vault, state["online"], online_limit, attempts, timeout, byte_limit
                ),
            ),
        ):
            if not limit:
                continue
            for ref in runner():
                if ref != state[lane]:
                    require(
                        _prefix(vault, state[lane], ref), "Research cycle lane progress regressed"
                    )
                    state[lane] = ref
                    root = save()
                    emitted = True
                    yield root
        # Persist an imported newer checkpoint even if no lane advances.
        final = save()
        if final != root or not emitted:
            yield final


def _replay_lanes(vault, state):
    if vault.manifest(state["portfolio"])["schema"] == portfolio.PROGRESS:
        portfolio.replay(vault, state["portfolio"])
    if vault.manifest(state["online"])["schema"] in online.PROGRESS_SCHEMAS:
        online.replay(vault, state["online"])


def replay(vault, root):
    state = _verified(vault, root, CHECKPOINT)
    _replay_lanes(vault, state)
    return root


def status(vault, root):
    plan, state = _read(vault, root)
    db_path = vault.root / "research-cycle.sqlite3"
    if root == plan and db_path.exists():
        db = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            root, state = _latest(vault, root, db)
        finally:
            db.close()
    p = portfolio.status(vault, state["portfolio"])
    o = online.status(vault, state["online"], latest=False)
    # DOI identity is only a catalogue key; retain all provider records and
    # domain associations, including apparent disagreement between sources.
    candidates = {}
    for job in o["jobs"]:
        for record in job["records"]:
            item = candidates.setdefault(
                record["doi"],
                {
                    "doi": record["doi"],
                    "evidence_kind": "BIBLIOGRAPHIC_METADATA_ONLY",
                    "sources": [],
                },
            )
            item["sources"].append(
                {
                    "domain": job["domain"],
                    "provider": job["provider"],
                    "result": job["result"],
                    **record,
                }
            )
    complete = p["complete"] and o["complete"]
    failed = sum(job["state"] == "FAILED" for job in o["jobs"])
    metadata = [job for job in o["jobs"] if job["evidence_kind"] == "BIBLIOGRAPHIC_METADATA_ONLY"]
    observed = sum(job["evidence_kind"] == "DECODED_OBSERVATIONS" for job in o["jobs"])
    campaign_lanes = {}
    for job in p["jobs"]:
        if job["state"] == "RECORDED":
            lane = job["lane"]
            campaign_lanes[lane] = campaign_lanes.get(lane, 0) + 1
    return {
        "plan": plan,
        "checkpoint": root,
        "complete": complete,
        "outcome": ("COMPLETE_WITH_SOURCE_FAILURES" if failed else "COMPLETE")
        if complete
        else "IN_PROGRESS",
        "failed_online_jobs": failed,
        "evidence_summary": {
            "bibliographic_metadata_jobs": len(metadata),
            "metadata_jobs_without_indexed_records": sum(not job["records"] for job in metadata),
            "decoded_observation_jobs": observed,
            "failed_online_jobs": failed,
            "pending_online_jobs": sum(job["state"] == "PENDING" for job in o["jobs"]),
            "recorded_campaigns_by_lane": campaign_lanes,
            "claim_specific_evidence_binding": "NOT_BOUND_BY_THIS_CYCLE",
            "empirical_confirmation": "NOT_ESTABLISHED_BY_THIS_CYCLE",
        },
        "portfolio": p,
        "online": o,
        "candidate_catalogue": [candidates[k] for k in sorted(candidates)],
        "scope": "Independent source discovery and scoped local experiments; no empirical confirmation from metadata or combined verdict.",
    }
