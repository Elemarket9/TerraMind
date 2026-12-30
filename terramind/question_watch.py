"""Durable recurring question evidence refresh, not continuous scientific discovery."""

from __future__ import annotations

import json
import math
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime

from . import question_discovery as discovery
from . import question_research as sources
from .vault import IntegrityError, canonical

DB = "question-watch.sqlite3"
MIN_REFRESH_SECONDS = 3600
SCOPE = (
    "Recurring, bounded evidence acquisition and registered analysis for the same question. "
    "Refreshing the catalogue or repeating a model does not establish a scientific discovery."
)


def _now(clock):
    value = clock()
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("Invalid watch clock")
    return value


@contextmanager
def _state(vault):
    if os.name != "posix":
        raise ValueError("Question watch requires POSIX or WSL")
    import fcntl

    fd = os.open(vault.root / ".question-watch.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Question watch already active in this Vault") from exc
        with closing(sqlite3.connect(vault.root / DB, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.executescript("""
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=FULL;
                PRAGMA foreign_keys=ON;
                CREATE TABLE IF NOT EXISTS watches (
                    initial_plan TEXT PRIMARY KEY, question TEXT NOT NULL,
                    refresh_seconds INTEGER NOT NULL CHECK(refresh_seconds>=3600)
                );
                CREATE TABLE IF NOT EXISTS generations (
                    initial_plan TEXT NOT NULL REFERENCES watches(initial_plan),
                    number INTEGER NOT NULL CHECK(number>=1), plan TEXT NOT NULL,
                    report TEXT, completed_at REAL, next_due REAL, outcomes TEXT,
                    PRIMARY KEY(initial_plan,number), UNIQUE(initial_plan,plan),
                    CHECK((report IS NULL AND completed_at IS NULL AND next_due IS NULL AND outcomes IS NULL)
                       OR (report IS NOT NULL AND completed_at IS NOT NULL AND next_due IS NOT NULL AND outcomes IS NOT NULL))
                );
            """)
            yield db
    finally:
        os.close(fd)


def _report(vault, ref, plan, question):
    r = discovery.replay(vault, ref)
    if r["question_plan"] != plan or r["question"] != question:
        raise IntegrityError("Watch report belongs to another question or generation")
    return r


def _outcomes(vault, plan, report, outcomes, *, terminal):
    """Verify the recorded source denominator and receipt linkage, including failures."""
    if not isinstance(outcomes, list) or len(outcomes) != len(plan["jobs"]):
        raise IntegrityError("Invalid watch job denominator")
    snapshot = json.loads(vault.get(report["evidence_snapshot"]))
    refs = []
    for index, row in enumerate(outcomes):
        if not isinstance(row, dict) or set(row) != {"state", "receipt", "error"}:
            raise IntegrityError("Invalid watch job outcome")
        state, receipt, error = row["state"], row["receipt"], row["error"]
        if (
            state not in ("PENDING", "COMPLETE", "FAILED")
            or (terminal and state == "PENDING")
            or (state == "PENDING" and receipt is not None)
            or (state == "COMPLETE" and (receipt is None or error is not None))
            or (state == "FAILED" and (not isinstance(error, str) or not error))
        ):
            raise IntegrityError("Invalid watch job state")
        if receipt is not None:
            result = sources.replay(vault, receipt)
            if (
                result["plan"] != report["question_plan"]
                or result["job_index"] != index
                or result["error"] != error
                or state != ("FAILED" if error else "COMPLETE")
            ):
                raise IntegrityError("Watch outcome contradicts source receipt")
            refs.append(receipt)
    if refs != snapshot["receipts"]:
        raise IntegrityError("Watch source outcomes contradict the investigation snapshot")


def _history(vault, db, initial_plan, question, refresh_seconds):
    """Verify all persisted generation references on restart without loading all rows in memory."""
    previous = None
    previous_created_at = None
    for number, row in enumerate(
        db.execute(
            "SELECT * FROM generations WHERE initial_plan=? ORDER BY number", (initial_plan,)
        ),
        1,
    ):
        if row["number"] != number or (number == 1 and row["plan"] != initial_plan):
            raise IntegrityError("Question watch history has an invalid generation sequence")
        p = sources.load_plan(vault, row["plan"])
        created_at = datetime.fromisoformat(p["created_at"])
        if p["question"] != question or (previous is not None and previous["report"] is None):
            raise IntegrityError(
                "Question watch history changed the question or skipped active work"
            )
        if previous_created_at is not None and created_at <= previous_created_at:
            raise IntegrityError("Question watch plans were not refreshed in chronological order")
        if row["report"] is not None:
            completed, due = row["completed_at"], row["next_due"]
            if (
                type(completed) not in (int, float)
                or not math.isfinite(completed)
                or completed < 0
                or due != completed + refresh_seconds
            ):
                raise IntegrityError("Invalid question watch refresh checkpoint")
            report = _report(vault, row["report"], row["plan"], question)
            _outcomes(vault, p, report, json.loads(row["outcomes"]), terminal=True)
        elif any(row[field] is not None for field in ("completed_at", "next_due", "outcomes")):
            raise IntegrityError("Partial generation must retain an active checkpoint")
        previous = row
        previous_created_at = created_at
    if previous is None:
        raise IntegrityError("Question watch generation missing")
    return previous


def _batch(vault, plan, question, *, timeout, archive_bytes, clock):
    with closing(
        discovery.run(
            vault, plan, follow=False, timeout=timeout, archive_bytes=archive_bytes, clock=clock
        )
    ) as work:
        result = next(work, None)
        if result is None or next(work, None) is not None:
            raise IntegrityError("Expected one bounded question research batch")
    status = result["source_progress"]
    report = _report(vault, result["report_sha256"], plan, question)
    if (
        report != result["report"]
        or status["plan"] != plan
        or status["question"] != question
        or type(status["complete"]) is not bool
        or status["complete"] != all(job["state"] != "PENDING" for job in status["jobs"])
    ):
        raise IntegrityError("Question watch batch does not match the active generation")
    p = sources.load_plan(vault, plan)
    outcomes = [{key: job[key] for key in ("state", "receipt", "error")} for job in status["jobs"]]
    _outcomes(vault, p, report, outcomes, terminal=status["complete"])
    return result, outcomes


def _sleep_until(when, clock, sleeper):
    while (remaining := when - _now(clock)) > 0:
        # Wake periodically so interruption stays responsive even on day-long refresh intervals.
        sleeper(min(30, remaining))


def watch(
    vault,
    initial_plan,
    refresh_seconds=86400,
    timeout=15,
    archive_bytes=sources.MAX_TOTAL_BYTES,
    clock=time.time,
    sleeper=time.sleep,
):
    """Yield durable batch checkpoints; after settlement schedule a fresh question plan.

    No fixed lifetime generation count. Each acquisition uses bounded source jobs,
    retries, provider cooldowns and an operator-controlled archive budget. Resume
    with the same initial-plan ID and refresh interval after interruption.
    """
    if (
        type(refresh_seconds) is not int
        or refresh_seconds < MIN_REFRESH_SECONDS
        or refresh_seconds > 2**31 - 1
        or type(timeout) is not int
        or not 2 <= timeout <= 30
        or type(archive_bytes) is not int
        or archive_bytes <= 0
    ):
        raise ValueError("Invalid question watch refresh, timeout or archive budget")
    first = sources.load_plan(vault, initial_plan)
    question = first["question"]
    with _state(vault) as db:
        existing = db.execute(
            "SELECT * FROM watches WHERE initial_plan=?", (initial_plan,)
        ).fetchone()
        if existing is None:
            with db:
                db.execute(
                    "INSERT INTO watches VALUES(?,?,?)", (initial_plan, question, refresh_seconds)
                )
                db.execute(
                    "INSERT INTO generations(initial_plan,number,plan) VALUES(?,1,?)",
                    (initial_plan, initial_plan),
                )
        elif existing["question"] != question or existing["refresh_seconds"] != refresh_seconds:
            raise ValueError("Resume with the original question watch refresh interval")
        generation = _history(vault, db, initial_plan, question, refresh_seconds)
        while True:
            number, plan = generation["number"], generation["plan"]
            if generation["report"] is not None:
                _sleep_until(generation["next_due"], clock, sleeper)
                fresh = sources.freeze(vault, question)
                previous = sources.load_plan(vault, plan)
                current = sources.load_plan(vault, fresh)
                if current["question"] != question or datetime.fromisoformat(
                    current["created_at"]
                ) <= datetime.fromisoformat(previous["created_at"]):
                    raise IntegrityError(
                        "Refreshed plan must be a newer instance of the same question"
                    )
                with db:
                    db.execute(
                        "INSERT INTO generations(initial_plan,number,plan) VALUES(?,?,?)",
                        (initial_plan, number + 1, fresh),
                    )
                number, plan = number + 1, fresh
            result, outcomes = _batch(
                vault, plan, question, timeout=timeout, archive_bytes=archive_bytes, clock=clock
            )
            status = result["source_progress"]
            if status["complete"]:
                completed = _now(clock)
                due = completed + refresh_seconds
                with db:
                    db.execute(
                        """UPDATE generations SET report=?,completed_at=?,next_due=?,outcomes=?
                        WHERE initial_plan=? AND number=? AND report IS NULL""",
                        (
                            result["report_sha256"],
                            completed,
                            due,
                            canonical(outcomes).decode(),
                            initial_plan,
                            number,
                        ),
                    )
            else:
                now = _now(clock)
                pending = [
                    job["retry_not_before_unix"]
                    for job in status["jobs"]
                    if job["state"] == "PENDING"
                ]
                if not pending or any(
                    type(t) not in (int, float) or not math.isfinite(t) or t < 0 for t in pending
                ):
                    raise IntegrityError("Invalid pending source retry checkpoint")
                due = max(now + 1, min(pending))
            yield {
                "initial_plan": initial_plan,
                "generation": number,
                "plan": plan,
                "generation_state": (
                    (
                        "SETTLED_WITH_FAILURES"
                        if any(job["state"] == "FAILED" for job in status["jobs"])
                        else "SETTLED"
                    )
                    if status["complete"]
                    else "PENDING"
                ),
                "next_due_unix": due,
                "archive_bytes": archive_bytes,
                "scope": SCOPE,
                **result,
            }
            generation = db.execute(
                "SELECT * FROM generations WHERE initial_plan=? AND number=?",
                (initial_plan, number),
            ).fetchone()
            if not status["complete"]:
                _sleep_until(due, clock, sleeper)
