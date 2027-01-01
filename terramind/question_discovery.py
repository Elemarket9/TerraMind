"""A claim-scoped handoff from question evidence to DREAM and CHALLENGER.

Only registered, reproducible model families may consume acquired measurements.
The initial catalogue screen tests a naming-index association, never an orbital
law, independent physical replication or planet discovery.
"""

from __future__ import annotations

import json
import math
import re
import time
from statistics import fmean

from . import question_research as sources
from .vault import IntegrityError, canonical, digest

SNAPSHOT = "terramind.question-evidence-snapshot.v1"
DESIGN = "terramind.question-descriptive-design.v1"
PROPOSAL = "terramind.question-dream-proposal.v1"
CHALLENGE = "terramind.question-challenge.v1"
REPORT = "terramind.question-investigation.v1"
REPORT_MECHANICS = "terramind.question-investigation.v2"
MODEL = "catalogue.orbital-period-spacing.v1"
SCOPE = (
    "Descriptive association in selected archived catalogue records only. A designation "
    "ordinal is a naming convention, potentially assigned in orbital order; held-out "
    "designations are not independent prospective observations. No orbital law, planet "
    "prediction, hidden planet, causal or physical discovery is established."
)


def _object(vault, value, *, publish):
    payload = canonical(value)
    address = digest(payload)
    if publish:
        return vault.put(payload)
    if vault.get(address) != payload:
        raise IntegrityError("Investigation artifact does not reproduce")
    return address


def snapshot(vault, question, *, state=None):
    """Freeze verified source receipts, not mutable database interpretations."""
    if state is None:
        state = sources.status(vault, question)
    if state["plan"] != question:
        raise IntegrityError("Question progress belongs to another plan")
    refs = [job["receipt"] for job in state["jobs"] if job["receipt"] is not None]
    value = {"schema": SNAPSHOT, "question": question, "receipts": refs}
    _load_sources(vault, value)
    return _object(vault, value, publish=True)


def _load_sources(vault, snap):
    if (
        not isinstance(snap, dict)
        or set(snap) != {"schema", "question", "receipts"}
        or snap["schema"] != SNAPSHOT
        or not isinstance(snap["receipts"], list)
    ):
        raise IntegrityError("Invalid question evidence snapshot")
    plan = sources.load_plan(vault, snap["question"])
    if len(snap["receipts"]) > len(plan["jobs"]):
        raise IntegrityError("Question evidence exceeds frozen acquisition denominator")
    received = []
    last = -1
    for ref in snap["receipts"]:
        receipt = sources.replay(vault, ref)
        index = receipt["job_index"]
        if receipt["plan"] != snap["question"] or index <= last or index >= len(plan["jobs"]):
            raise IntegrityError("Foreign, duplicated or reordered question receipt")
        received.append((ref, plan["jobs"][index], receipt))
        last = index
    return plan, received


def _design(plan, evidence, snapshot_ref):
    # Explicit claim routing; a name lookup alone must not trigger a statistical
    # experiment. No generic heuristic maps arbitrary words to scientific models.
    question = plan["question"].casefold()
    if not re.search(r"\borbital\s+periods?\b", question) or not re.search(
        r"\b(patterns?|spacing|trends?)\b", question
    ):
        return None, "NO_REGISTERED_CLAIM_TEST"
    # A single-host screen cannot answer a multi-host question by silently
    # selecting whichever provider returned first.
    if sum(job["provider"] == "nasa_exoplanet" for job in plan["jobs"]) != 1:
        return None, "INSUFFICIENT_OR_AMBIGUOUS_HOST_EVIDENCE"
    host_receipts = [
        (ref, job, receipt)
        for ref, job, receipt in evidence
        if job["provider"] == "nasa_exoplanet"
        and receipt["error"] is None
        and any(record["match"] == "EXACT_HOST_NAME" for record in receipt["records"])
    ]
    if len(host_receipts) != 1:
        return None, "INSUFFICIENT_OR_AMBIGUOUS_HOST_EVIDENCE"
    ref, job, receipt = host_receipts[0]
    host = job["term"].casefold()
    rows = []
    for record in receipt["records"]:
        # No silent filtering of planets or favorable measurements.
        if (
            record["match"] != "EXACT_HOST_NAME"
            or record["host_name"].casefold() != host
            or not isinstance(record["reference"], str)
            or not record["reference"].strip()
        ):
            return None, "INCONSISTENT_CATALOGUE_RECORDS"
        identity = record["identity"]
        name, _, suffix = identity.rpartition(" ")
        period = record["measurements"]["orbital_period_days"]
        value = period["value"]
        if (
            name.casefold() != host
            or re.fullmatch(r"[a-z]", suffix) is None
            or type(period["limit_flag"]) is not int
            or period["limit_flag"] != 0
            or type(value) not in (int, float)
            or not math.isfinite(value)
            or value <= 0
        ):
            return None, "UNSUPPORTED_DESIGNATION_OR_MISSING_PERIOD"
        if not 1e-6 <= value <= 1e7:
            return None, "INCONCLUSIVE_NUMERIC_SCALE"
        rows.append(
            {
                "ordinal": ord(suffix) - ord("a") + 1,
                "identity": identity,
                "period_days": float(value),
            }
        )
    # Fixed designation ordering, independent of numerical outcome; do not sort
    # by period and never fill absent designations as predicted planets.
    rows.sort(key=lambda row: row["ordinal"])
    if len(rows) < 5:
        return None, "INSUFFICIENT_CATALOGUE_DESIGN_RESOLUTION"
    ordinals = [row["ordinal"] for row in rows]
    if ordinals != list(range(ordinals[0], ordinals[0] + len(rows))):
        return None, "NONCONTIGUOUS_OR_DUPLICATE_DESIGNATIONS"
    split = max(3, (len(rows) * 3) // 5)
    split = min(split, len(rows) - 2)
    return (
        {
            "schema": DESIGN,
            "model": MODEL,
            "snapshot": snapshot_ref,
            "source_receipt": ref,
            "host": job["term"],
            "split_rule": "lowest 60% by designation, minimum 3 train and 2 holdout",
            "training": rows[:split],
            "holdout": rows[split:],
            "scope": SCOPE,
        },
        None,
    )


def _regression(x, y):
    mx, my = fmean(x), fmean(y)
    slope = sum((a - mx) * (b - my) for a, b in zip(x, y)) / sum((a - mx) ** 2 for a in x)
    return [my - slope * mx, slope]


def dream(training, design_ref):
    """DREAM receives the frozen training partition only; no holdout access."""
    x = [row["ordinal"] for row in training]
    y = [row["period_days"] for row in training]
    return {
        "schema": PROPOSAL,
        "model": MODEL,
        "design": design_ref,
        "training": training,
        "hypotheses": [
            {"family": "constant_period", "coefficients": [fmean(y)]},
            {"family": "linear_period", "coefficients": _regression(x, y)},
            {
                "family": "geometric_period",
                "coefficients": _regression(x, [math.log(v) for v in y]),
            },
        ],
        "scope": SCOPE,
    }


def _report(vault, snapshot_ref, *, publish, mechanics_enabled=True):
    snap = json.loads(vault.get(snapshot_ref))
    if digest(canonical(snap)) != snapshot_ref:
        raise IntegrityError("Noncanonical question evidence snapshot")
    plan, evidence = _load_sources(vault, snap)
    design, reason = _design(plan, evidence, snapshot_ref)
    out = {
        "schema": REPORT,
        "question_plan": snap["question"],
        "question": plan["question"],
        "evidence_snapshot": snapshot_ref,
        "planned_source_jobs": len(plan["jobs"]),
        "replayed_source_receipts": len(evidence),
        "unarchived_source_jobs": len(plan["jobs"]) - len(evidence),
        "source_validation_failures": sum(
            receipt["error"] is not None for _, _, receipt in evidence
        ),
        "design": None,
        "dream": None,
        "challenger": None,
        "assessment": None,
        "state": "INSUFFICIENT_EVIDENCE_OR_UNREGISTERED_METHOD",
        "reason": reason,
        "scientific_discovery": "NOT_ESTABLISHED",
        "scope": SCOPE
        if design
        else "No claim-specific experiment or scientific discovery established.",
    }
    if plan["schema"] == sources.PLAN_V3:
        # Only replayed receipts enter the frozen report. A match is not a
        # measured dataset or a successful scientific experiment.
        context = next(job["term"] for job in plan["jobs"] if job["provider"] == sources.DATASET)
        dataset_receipts = [
            (ref, job, receipt)
            for ref, job, receipt in evidence
            if job["provider"] == sources.DATASET
        ]
        out["dataset_leads"] = [
            {"receipt": ref, "query": job["term"], "records": receipt["records"]}
            for ref, job, receipt in dataset_receipts
            if receipt["error"] is None
        ]
        out["contextual_literature_leads"] = [
            {"receipt": ref, "query": job["term"], "records": receipt["records"]}
            for ref, job, receipt in evidence
            if job["provider"] == "crossref" and job["term"] == context and receipt["error"] is None
        ]
        if not dataset_receipts:
            out["dataset_state"] = "NO_ARCHIVED_RESPONSE"
        elif dataset_receipts[0][2]["error"] is not None:
            out["dataset_state"] = "SOURCE_VALIDATION_FAILED"
        elif not dataset_receipts[0][2]["records"]:
            out["dataset_state"] = "NO_MATCH_IN_THIS_QUERY"
        else:
            out["dataset_state"] = "UNVERIFIED_METADATA_LEADS"
        out["dataset_unique_title_count"] = len(
            {row["title"].casefold() for lead in out["dataset_leads"] for row in lead["records"]}
        )
        out["dataset_scope"] = (
            "Dataset metadata only; DOI versions may not be independent; "
            "no measurement or relationship verified."
        )
    if design:
        from .question_challenger import evaluate

        design_ref = _object(vault, design, publish=publish)
        proposal = dream(design["training"], design_ref)
        proposal_ref = _object(vault, proposal, publish=publish)
        results = evaluate(proposal, design["holdout"])
        challenge = {
            "schema": CHALLENGE,
            "proposal": proposal_ref,
            "design": design_ref,
            "results": results,
            "scope": SCOPE,
        }
        challenge_ref = _object(vault, challenge, publish=publish)
        out.update(
            design=design_ref,
            dream=proposal_ref,
            challenger=challenge_ref,
            assessment=results,
            state=results["status"],
            reason=None,
        )
    elif mechanics_enabled and reason == "NO_REGISTERED_CLAIM_TEST":
        from . import mechanics_reasoning as mechanics

        if mechanics.applicable(plan["question"]):
            # This is a separate formal lane, not an experiment inferred from
            # literature titles. Keep the source snapshot for provenance only.
            protocol = mechanics.design(snapshot_ref)
            design_ref = _object(vault, protocol, publish=publish)
            proposal = mechanics.dream(protocol, design_ref)
            proposal_ref = _object(vault, proposal, publish=publish)
            results = mechanics.challenge(proposal, protocol)
            challenge_ref = _object(
                vault,
                {
                    "schema": CHALLENGE,
                    "proposal": proposal_ref,
                    "design": design_ref,
                    "results": results,
                    "scope": mechanics.SCOPE,
                },
                publish=publish,
            )
            out.update(
                schema=REPORT_MECHANICS,
                design=design_ref,
                dream=proposal_ref,
                challenger=challenge_ref,
                assessment={
                    k: v for k, v in results.items() if k not in ("proofs", "control_proofs")
                },
                state=results["status"],
                reason="NO_EMPIRICAL_REALIZATION_EVIDENCE",
                scope=mechanics.SCOPE,
            )
    return _object(vault, out, publish=publish), out


def investigate(vault, question, *, state=None):
    """Record a replayable evidence-to-hypothesis screen for one snapshot."""
    return _report(vault, snapshot(vault, question, state=state), publish=True)


def replay(vault, report_ref):
    saved = json.loads(vault.get(report_ref))
    if not isinstance(saved, dict) or saved.get("schema") not in (REPORT, REPORT_MECHANICS):
        raise IntegrityError("Expected a question investigation report")
    expected, result = _report(
        vault,
        saved["evidence_snapshot"],
        publish=False,
        mechanics_enabled=saved["schema"] == REPORT_MECHANICS,
    )
    if expected != report_ref or canonical(result) != vault.get(report_ref):
        raise IntegrityError("Question investigation report does not reproduce")
    return result


def run(
    vault,
    question,
    *,
    follow=False,
    timeout=15,
    archive_bytes=sources.MAX_TOTAL_BYTES,
    sleeper=time.sleep,
    clock=time.time,
):
    """Resume acquisition without a lifetime invocation count; never busy-spin.

    A completed question stops at scientific insufficiency or the registered
    screen. More questions or newly frozen evidence are separate campaigns.
    """
    while True:
        status = sources.run(
            vault, question, timeout=timeout, archive_bytes=archive_bytes, clock=clock
        )
        ref, report = investigate(vault, question, state=status)
        yield {"report_sha256": ref, "report": report, "source_progress": status}
        if not follow or status["complete"]:
            return
        pending = [
            job["retry_not_before_unix"] for job in status["jobs"] if job["state"] == "PENDING"
        ]
        delay = min(pending) - clock() if pending else 1
        sleeper(max(1, min(30, delay)))
