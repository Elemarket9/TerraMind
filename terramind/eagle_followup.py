"""EAGLE EYE follow-up: issue a fixed question before selecting later evidence.

A disjoint later observation window tests recurrence, not independent
instrument replication, universal truth, a causal claim, or a public warning.
"""

from __future__ import annotations

from decimal import Decimal, localcontext
import json

from . import eagle_eye as eye, temporal
from .anomaly import MAD_NORMAL_SCALE
from .catalog import utc
from .invention import address, exact_int, keys, require, timestamp
from .vault import canonical

PLAN = "terramind.eagle-followup-plan.v1"
REPORT = "terramind.eagle-followup-report.v1"
SCHEMAS = (PLAN, REPORT)
ALGORITHM = "challenger.eagle-eye-later-evidence.v1"
SCOPE = (
    "Disjoint later measurements test a frozen research candidate. Same-instrument "
    "re-observation is not independent instrument replication, causality, a verified "
    "forecast or a clinical or operational warning. Local registration time is not "
    "a trusted prospective timestamp."
)


def validate(m):
    require(
        isinstance(m, dict)
        and m.get("schema") in SCHEMAS
        and m.get("algorithm") == ALGORITHM
        and m.get("scope") == SCOPE,
        "Invalid EAGLE EYE follow-up record",
    )
    if m["schema"] == PLAN:
        require(
            keys(m, "schema algorithm scope discovery question_index bounds registered_at")
            and address(m["discovery"])
            and exact_int(m["question_index"], 0, 10000)
            and timestamp(m["registered_at"]),
            "Invalid follow-up plan",
        )
        b = m["bounds"]
        require(
            isinstance(b, list)
            and len(b) == 2
            and all(exact_int(x, 0, 2**31) for x in b)
            and 100 <= b[1] - b[0] <= eye.MAX_POINTS,
            "Invalid follow-up interval",
        )
    else:
        require(
            keys(m, "schema algorithm scope plan inputs evidence")
            and address(m["plan"])
            and isinstance(m["inputs"], list)
            and 1 <= len(m["inputs"]) <= 2
            and all(address(s) for s in m["inputs"])
            and m["inputs"] == sorted(set(m["inputs"]))
            and keys(m["evidence"], "sha256 bytes")
            and address(m["evidence"]["sha256"])
            and exact_int(m["evidence"]["bytes"], 1, eye.MAX_REPORT),
            "Invalid follow-up report",
        )


def blob_refs(m):
    if m["schema"] == REPORT:
        yield m["evidence"]["sha256"]


def verify_links(vault, m):
    if m["schema"] == PLAN:
        require(
            vault.verify(m["discovery"])["schema"] == eye.REPORT,
            "Follow-up requires a discovery report",
        )
    else:
        require(vault.verify(m["plan"])["schema"] == PLAN, "Invalid follow-up plan dependency")
        for ref in m["inputs"]:
            require(
                vault.verify(ref)["schema"]
                in (
                    "terramind.temporal.v1",
                    "terramind.daily-series.v1",
                    "terramind.ocean-water-level.v1",
                    "terramind.ocean-sst-summary.v1",
                ),
                "Unsupported follow-up source",
            )
        require(
            vault.verify_blob(m["evidence"]["sha256"]) == m["evidence"]["bytes"],
            "Follow-up evidence byte count mismatch",
        )


def _raw_measurement_hash(vault, ref):
    m = vault.verify(ref)
    if m["schema"] == "terramind.temporal.v1":
        original = vault.verify(m["snapshot"])
        return original["inputs"]["daily"]["sha256"]
    return vault.verify(
        m["source"] if m["schema"] == "terramind.ocean-sst-summary.v1" else m["source_acquisition"]
    )["sha256"]


def _original(vault, discovery, question_index, bounds):
    evidence = eye.results(vault, discovery)
    original = vault.verify(vault.manifest(discovery)["plan"])
    require(
        original["axis"] != "kepler-native-cadence",
        "Cross-archive astronomical timebase validation is not implemented",
    )
    qs = evidence["research_questions"]
    require(0 <= question_index < len(qs), "No such archived research question")
    q = qs[question_index]
    identities = q["identities"] if "identities" in q else [q["identity"]]
    selected = {}
    for ref in original["inputs"]:
        series = eye.load(vault, ref)
        if series.identity in identities:
            selected[series.identity] = (ref, series)
    require(set(selected) == set(identities), "Original question/source mismatch")
    # The entire original selected archive's usable time support matters,
    # not merely the earlier discovery plan's chosen subinterval.
    require(
        bounds[0] >= max(s.stop for _, s in selected.values())
        and bounds[0] >= original["bounds"][-1],
        "Follow-up cannot use observations already available to the discovery archives",
    )
    safeguards = None
    if "identities" in q:
        matches = [
            x
            for x in evidence["associations"]
            if [x["left"], x["right"]] == identities and x["status"] == "HOLDOUT_SCREEN_SURVIVOR"
        ]
        require(len(matches) == 1, "Missing surviving lag candidate")
        safeguards = matches[0]
    else:
        matches = [s for s in evidence["weak_signal"] if s["identity"] == identities[0]]
        require(len(matches) == 1, "Missing weak-signal series")
        screen = matches[0]
        candidates = [
            row
            for row in screen["holdout"]
            if [row["start"], row["stop"]] == q["block"] and row["candidate"] == q["kind"]
        ]
        require(len(candidates) == 1, "Missing archived weak-signal candidate")
        safeguards = (screen, candidates[0])
    return original, q, identities, selected, safeguards


def freeze(vault, discovery, question_index, start, end, *, registered_at=None):
    m = {
        "schema": PLAN,
        "algorithm": ALGORITHM,
        "scope": SCOPE,
        "discovery": discovery,
        "question_index": question_index,
        "bounds": [start, end],
        "registered_at": registered_at or utc(),
    }
    validate(m)
    original, _, identities, _, _ = _original(vault, discovery, question_index, m["bounds"])
    width = max(original["scales"])
    if len(identities) == 1:
        require(
            end - start >= max(64, 8 * width) + 8 * width,
            "Follow-up needs adaptive warm-up and at least eight disjoint blocks",
        )
    else:
        controls = 2 * original["max_lag"] + 7
        require(
            (end - start) // 2 >= original["minimum"] + 2 * controls + 1,
            "Follow-up requires enough matched observations in both later halves",
        )
    return vault.publish_manifest(m)


def _later(vault, refs, identities, selected, bounds, axis):
    result = {}
    for ref in refs:
        if ref in [r for r, _ in selected.values()]:
            raise ValueError("Original source addresses cannot be reused")
        series = eye.load(vault, ref)
        require(
            series.identity in identities and series.identity not in result,
            "Follow-up identity mismatch",
        )
        original_ref, original = selected[series.identity]
        require(
            series.axis == axis and series.unit == original.unit,
            "Follow-up measurement axis or unit mismatch",
        )
        require(
            _raw_measurement_hash(vault, ref) != _raw_measurement_hash(vault, original_ref),
            "Follow-up must contain new source bytes, not just a new manifest",
        )
        require(
            series.first <= bounds[0] and series.stop >= bounds[1],
            "Awaiting full fixed follow-up interval; do not shift the window",
        )
        result[series.identity] = series
    require(set(result) == set(identities), "Incomplete follow-up source set")
    return result


def _lag_followup(x, y, pair, original, start, end):
    lag, direction = pair["selected_lag"], pair["direction"]
    shift = 2 * original["max_lag"] + 7
    controls = [lag - shift, lag, lag + shift]
    midpoint = (start + end) // 2
    halves = []
    for lo, hi in ((start, midpoint), (midpoint, end)):
        scores, n, expected = eye._lag_scores(
            x.values, y.values, controls, lo, hi, original["minimum"]
        )
        signed = direction * scores[lag] if scores[lag] is not None else None
        margin = (
            signed - max(abs(scores[k]) for k in controls if k != lag)
            if all(v is not None for v in scores.values())
            else None
        )
        passed = (
            (signed >= Decimal("0.4") and margin >= Decimal("0.1")) if margin is not None else None
        )
        halves.append(
            {
                "bounds": [lo, hi],
                "matched": n,
                "expected": expected,
                "scores": {str(k): eye._fmt(v) for k, v in scores.items()},
                "control_margin": eye._fmt(margin),
                "passed": passed,
            }
        )
    result = (
        "INSUFFICIENT_FOLLOWUP"
        if any(h["passed"] is None for h in halves)
        else "LAG_REOBSERVED"
        if all(h["passed"] for h in halves)
        else "LAG_NOT_SUPPORTED_IN_FOLLOWUP"
    )
    return {
        "status": result,
        "frozen_lag": lag,
        "frozen_direction": direction,
        "fixed_controls": controls,
        "halves": halves,
    }


def _weak_followup(series, guard, original, start, end):
    screen, candidate = guard
    width = max(original["scales"])
    reference_width = screen["adaptive_reference_ticks"]
    center, sigma = Decimal(screen["center"]), Decimal(screen["mad"]) * MAD_NORMAL_SCALE
    calibration = [
        (Decimal(row["score"]), Decimal(row["adaptive"]["score"]))
        for row in screen["calibration"]
        if row["score"] is not None and row["adaptive"]["score"] is not None
    ]
    require(len(calibration) >= 8, "Discovery calibration insufficient")
    rows = []
    for x in range(start + reference_width, end - width + 1, width):
        row = eye._block(series.values, x, width, original["scales"], center, sigma)
        prior = [series.values[k] for k in range(x - reference_width, x) if k in series.values]
        lc, lm = temporal.robust(prior) if len(prior) * 10 >= reference_width * 7 else (None, None)
        local = eye._block(
            series.values,
            x,
            width,
            original["scales"],
            lc,
            lm * MAD_NORMAL_SCALE if lm is not None else None,
        )
        row.update(adaptive=local, fixed_rank=None, adaptive_rank=None, matches=None)
        if row["score"] is not None and local["score"] is not None:
            rank = Decimal(1 + sum(a >= Decimal(row["score"]) for a, _ in calibration)) / (
                1 + len(calibration)
            )
            arank = Decimal(1 + sum(b >= Decimal(local["score"]) for _, b in calibration)) / (
                1 + len(calibration)
            )
            overlap = max(row["signal_start"], local["signal_start"]) < min(
                row["signal_start"] + row["scale"], local["signal_start"] + local["scale"]
            )
            match = (
                max(rank, arank) <= Decimal(original["tail_rank"])
                and overlap
                and row["scale"] == candidate["scale"]
                and row["direction"] == local["direction"] == candidate["direction"]
            )
            if candidate["candidate"] == "COHERENT_WEAK_SIGNAL":
                match = (
                    match
                    and min(row["scale"], local["scale"]) > 1
                    and max(Decimal(row["max_point_score"]), Decimal(local["max_point_score"])) < 3
                )
            row.update(fixed_rank=eye._fmt(rank), adaptive_rank=eye._fmt(arank), matches=match)
        rows.append(row)
    tested = sum(r["matches"] is not None for r in rows)
    hits = sum(r["matches"] is True for r in rows)
    status = (
        "INSUFFICIENT_FOLLOWUP"
        if tested < 8 or tested * 10 < len(rows) * 7
        else "RECURRENCE_OBSERVED"
        if hits
        else "NO_RECURRENCE_IN_ELIGIBLE_WINDOW"
    )
    return {
        "status": status,
        "frozen_scale": candidate["scale"],
        "frozen_direction": candidate["direction"],
        "tested_blocks": tested,
        "matching_blocks": hits,
        "blocks": rows,
    }


def run(vault, plan_ref, inputs):
    plan = vault.verify(plan_ref)
    require(plan["schema"] == PLAN, "Expected follow-up plan")
    original, question, identities, selected, safeguards = _original(
        vault, plan["discovery"], plan["question_index"], plan["bounds"]
    )
    refs = sorted(inputs)
    require(
        len(refs) == len(identities)
        and len(set(refs)) == len(refs)
        and all(address(r) for r in refs),
        "Require matching new source manifests",
    )
    later = _later(vault, refs, identities, selected, plan["bounds"], original["axis"])
    with localcontext() as ctx:
        ctx.prec = 40
        if len(identities) == 2:
            result = _lag_followup(
                later[identities[0]], later[identities[1]], safeguards, original, *plan["bounds"]
            )
        else:
            result = _weak_followup(later[identities[0]], safeguards, original, *plan["bounds"])
    raw = canonical(
        {
            "scope": SCOPE,
            "question": question,
            "bounds": plan["bounds"],
            "identities": identities,
            "result": result,
        }
    )
    require(len(raw) <= eye.MAX_REPORT, "Follow-up report exceeds byte limit")
    return vault.publish_manifest(
        {
            "schema": REPORT,
            "algorithm": ALGORITHM,
            "scope": SCOPE,
            "plan": plan_ref,
            "inputs": refs,
            "evidence": {"sha256": vault.put(raw), "bytes": len(raw)},
        }
    )


def replay(vault, ref):
    m = vault.verify(ref)
    require(
        m["schema"] == REPORT and run(vault, m["plan"], m["inputs"]) == ref,
        "Follow-up evidence did not reproduce",
    )
    return ref


def results(vault, ref):
    replay(vault, ref)
    return json.loads(vault.get(vault.manifest(ref)["evidence"]["sha256"]))
