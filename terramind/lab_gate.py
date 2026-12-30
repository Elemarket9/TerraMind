"""Automatic typed virtual-lab verification receipts for the persistent DREAM loop.

No real-world intervention or generated executable tests. The registered
validator reruns the exact immutable world. References supply research context,
not proof that an unrelated virtual result is an empirical discovery.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from . import knowledge, worlds
from .invention import require
from .vault import Vault, canonical, digest

SCHEMA = "terramind.virtual-lab-receipt.v1"
SCOPE = "Exact registered virtual-lab execution and deterministic replay, not an independent physical experiment or empirical/clinical validation."
ORIGINS = {"DREAM", "FRONTIER", "IMPORTED", "REVISION", "REVISION_GATE_REJECTED", "CONTRAST"}


def receipt(vault, report, fingerprint, origin, *, rerun=True):
    from .dream_loop import fingerprint as world_fingerprint

    require(origin in ORIGINS, "Unknown DREAM candidate origin")
    r = (vault.verify if rerun else vault.manifest)(report)
    require(r["schema"] == worlds.REPORT, "Unsupported virtual-lab report")
    w = (vault.verify if rerun else vault.manifest)(r["world"])
    require(
        w["schema"] == worlds.WORLD and world_fingerprint(vault, w) == fingerprint,
        "Candidate fingerprint mismatch",
    )
    if rerun:
        require(worlds.replay(vault, report) == report, "Virtual-lab replay mismatch")
    decision = {
        "FORMALLY_ESTABLISHED": "FORMAL_TEST_ESTABLISHED_IN_SCOPE",
        "SIMULATION_SUPPORTED": "VIRTUAL_TEST_SUPPORTED_IN_SCOPE",
        "CONTRADICTED_IN_SCOPE": "VIRTUAL_TEST_CONTRADICTED",
        "INCONCLUSIVE": "VIRTUAL_TEST_INCONCLUSIVE",
    }[r["verdict"]]
    if origin == "REVISION_GATE_REJECTED":
        decision = "REJECTED_BY_EVOLUTION_GATE"
    return {
        "schema": SCHEMA,
        "model": r["model"],
        "fingerprint": fingerprint,
        "world": r["world"],
        "report": report,
        "validator": r["validator"],
        "checks_sha256": digest(canonical(r["checks"])),
        "metrics_sha256": digest(canonical(r["metrics"])),
        "trace": r["trace"]["sha256"],
        "verdict": r["verdict"],
        "lane": r["lane"],
        "origin": origin,
        "decision": decision,
        "reference_topic": knowledge._topic(w["model"]),
        "empirical_evidence": "NOT_BOUND_TO_THIS_CANDIDATE",
        "scope": SCOPE,
    }


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS lab_receipts(
        fingerprint TEXT PRIMARY KEY REFERENCES discoveries(fingerprint),
        report TEXT NOT NULL,
        receipt TEXT NOT NULL,
        decision TEXT NOT NULL
    )""")


def verify(vault, row, *, rerun=False):
    # Every displayed result is bound to an immutable receipt and existing
    # discovery row, not a mutable database status string.
    data = json.loads(vault.get(row["receipt"]))
    require(isinstance(data, dict) and data.get("schema") == SCHEMA, "Invalid virtual-lab receipt")
    expected = (
        row["fingerprint"],
        row["report"],
        row["decision"],
        row["world"],
        row["verdict"],
        row["origin"],
    )
    actual = tuple(
        data.get(k) for k in ("fingerprint", "report", "decision", "world", "verdict", "origin")
    )
    require(actual == expected, "Virtual-lab receipt index mismatch")
    rebuilt = receipt(vault, row["report"], row["fingerprint"], row["origin"], rerun=rerun)
    require(canonical(rebuilt) == canonical(data), "Virtual-lab test receipt differs")
    return data


def record(vault, db, report, fingerprint, origin):
    # Called within the same database transaction as discovery insertion;
    # an interrupted execution or bad report can never commit a false receipt.
    data = receipt(vault, report, fingerprint, origin)
    addr = vault.put(canonical(data))
    db.execute(
        "INSERT INTO lab_receipts VALUES(?,?,?,?)", (fingerprint, report, addr, data["decision"])
    )
    return addr


def backfill(vault, db, limit=2):
    require(type(limit) is int and 1 <= limit <= 32, "Invalid virtual-lab backlog budget")
    rows = db.execute(
        """SELECT d.* FROM discoveries d LEFT JOIN lab_receipts l
        ON l.fingerprint=d.fingerprint WHERE l.fingerprint IS NULL
        ORDER BY d.fingerprint LIMIT ?""",
        (limit,),
    ).fetchall()
    results = []
    for row in rows:
        with db:
            data = vault.verify(row["report"])
            require(
                (data["world"], data["verdict"]) == (row["world"], row["verdict"]),
                "Legacy candidate index mismatch",
            )
            addr = record(vault, db, row["report"], row["fingerprint"], row["origin"])
        results.append(addr)
    return results


def summary(vault, db, *, rerun=False):
    total = db.execute("SELECT count(*) FROM discoveries").fetchone()[0]
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='lab_receipts'"
    ).fetchone():
        return {"tested": 0, "pending": total, "decisions": {}, "scope": SCOPE}
    dangling = db.execute("""SELECT count(*) FROM lab_receipts l LEFT JOIN discoveries d
        ON l.fingerprint=d.fingerprint WHERE d.fingerprint IS NULL OR d.report!=l.report""").fetchone()[
        0
    ]
    require(not dangling, "Orphan or mismatched virtual-lab receipt")
    rows = db.execute("""SELECT d.*,l.receipt,l.decision FROM discoveries d
        JOIN lab_receipts l ON d.fingerprint=l.fingerprint ORDER BY d.fingerprint""")
    counts = Counter()
    for row in rows:
        data = verify(vault, row, rerun=rerun)
        counts[data["decision"]] += 1
    return {
        "tested": sum(counts.values()),
        "pending": total - sum(counts.values()),
        "decisions": dict(counts),
        "scope": SCOPE,
    }


def context_by_topic(knowledge_root=None, reference_root=None):
    # The reference search worker is independent. Even a genuine publication
    # matching the topic cannot be silently interpreted as a claim-specific
    # measurement or therapeutic result.
    observations = {}
    references = {}
    if knowledge_root is not None:
        root = Path(knowledge_root)
        require((root / "knowledge.sqlite3").is_file(), "Knowledge checkpoint not available")
        with closing(knowledge.open_db(root)) as db:
            for r in knowledge._checked_receipts(db, Vault(root)):
                if r["lane"] == "OBSERVATION":
                    observations.setdefault(r["topic"], {}).setdefault(
                        r["source_key"], r["source_ref"]
                    )
    if reference_root is not None:
        from .research_discovery import status

        references = status(Path(reference_root))["topics"]
    return observations, references


def report(
    root,
    models,
    knowledge_root=None,
    reference_root=None,
    *,
    rerun=False,
    preclinical_root=None,
    preclinical_report=None,
    factorial_root=None,
    factorial_report=None,
):
    from .dream_loop import DB, shard

    from . import factorial_evidence, preclinical_evidence

    require(
        bool(preclinical_root) == bool(preclinical_report),
        "Both preclinical evidence arguments required",
    )
    evidence = (
        preclinical_evidence.verify(Vault(preclinical_root), preclinical_report)
        if preclinical_report is not None
        else None
    )
    require(
        bool(factorial_root) == bool(factorial_report),
        "Both factorial evidence arguments required",
    )
    measured_factorial = (
        factorial_evidence.verify(Vault(factorial_root), factorial_report)
        if factorial_report is not None
        else None
    )
    observed, refs = context_by_topic(knowledge_root, reference_root)
    labs = []
    for model in models:
        path = shard(root, model)
        if not (path / DB).exists():
            continue
        with closing(sqlite3.connect((path / DB).resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            topic = knowledge._topic(model)
            value = summary(Vault(path), db, rerun=rerun)
            references = refs.get(topic, {})
            value.update(
                {
                    "model": model,
                    "reference_topic": topic,
                    "observation_source_groups": len(observed.get(topic, ())),
                    "reference_hits": references.get("unique_references", 0),
                    "reference_receipts": references.get("receipt_refs", []),
                    "observation_source_refs": sorted(observed.get(topic, {}).values())[:20],
                    "claim_specific_evidence": "UNBOUND; MEASURED OR FORMAL CLAIM VALIDATION REQUIRED",
                    "reference_context": "TOPIC_CONTEXT_ONLY_NOT_CLAIM_VALIDATION"
                    if observed.get(topic) or references
                    else "REFERENCE_RESEARCH_REQUIRED",
                }
            )
            if model == "biology.virtual-preclinical-reference.v1":
                value["preclinical_readiness"] = preclinical_evidence.readiness(evidence)
                value["preclinical_benchmark_receipt"] = preclinical_report
                value["factorial_context"] = (
                    "VERIFIED_PLANT_REFERENCE_NOT_PRECLINICAL_OR_THERAPEUTIC_VALIDATION"
                    if measured_factorial is not None
                    else "NO_VERIFIED_FACTORIAL_CONTEXT"
                )
            labs.append(value)
    return {
        "scope": SCOPE,
        "total_tested": sum(x["tested"] for x in labs),
        "total_pending": sum(x["pending"] for x in labs),
        "labs": labs,
        "measured_factorial": (
            {
                "model": measured_factorial["model"],
                "report_sha256": factorial_report,
                "summary": measured_factorial["summary"],
                "scope": measured_factorial["scope"],
            }
            if measured_factorial is not None
            else None
        ),
    }


def backfill_models(root, models, limit):
    from .dream_loop import DB, shard, state

    results = []
    for model in models:
        if not (shard(root, model) / DB).exists():
            continue
        try:
            with state(root, model) as (vault, db):
                refs = backfill(vault, db, limit)
                results.append({"model": model, "receipts": refs, "tested": len(refs)})
        except (BlockingIOError, sqlite3.OperationalError):
            results.append({"model": model, "status": "DEFERRED_LOCAL_WORKER_BUSY"})
        except (ValueError, OSError, KeyError):
            results.append({"model": model, "status": "HELD_INVALID_EVIDENCE"})
    return {"scope": SCOPE, "results": results}
