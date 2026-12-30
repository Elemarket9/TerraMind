"""EAGLE EYE: reproducible weak-signal and lagged-association screening.

Only archived, replayable scientific observation adapters are accepted.
All results are research candidates, including held-out screen survivors.
No causal, clinical, hazard, or independent discovery claim is emitted.
"""

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from decimal import Decimal, localcontext
from itertools import combinations
import json

from . import challenger, ocean, ocean_observations, temporal
from .anomaly import MAD_NORMAL_SCALE
from .invention import address, exact_int, keys, require
from .vault import canonical, digest

PLAN = "terramind.eagle-eye-plan.v1"
REPORT = "terramind.eagle-eye-report.v1"
ALGORITHM = "eagle-eye.disjoint-multiscale-lag-screen.v1"
SCHEMAS = (PLAN, REPORT)
MAX_POINTS = 10_000
MAX_STREAMS = 4
MAX_REPORT = 8 * 1024 * 1024
SCOPE = (
    "Retrospective exploratory candidates only; empirical block-tail ranks are not "
    "calibrated probabilities and same-archive holdouts are not independent replication. "
    "Date/cadence association is not simultaneity, physical causation or an operational warning."
)


@dataclass(frozen=True)
class Series:
    identity: str
    axis: str
    unit: str
    first: int
    stop: int
    values: dict[int, Decimal]


def _number(value):
    result = Decimal(str(value))
    require(result.is_finite() and abs(result) <= Decimal("1e30"), "Invalid observation")
    return result


def _coastal_index(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(
        stamp.tzinfo == timezone.utc
        and stamp.second == 0
        and stamp.microsecond == 0
        and stamp.minute % 6 == 0,
        "Expected exact six-minute UTC observation",
    )
    return (stamp.toordinal() * 1440 + stamp.hour * 60 + stamp.minute) // 6


def load(vault, ref):
    source = vault.verify(ref)
    schema = source["schema"]
    if schema in ("terramind.temporal.v1", "terramind.daily-series.v1"):
        identity, rows = challenger.series(vault, ref)
        points = {day.toordinal(): _number(value) for day, value in rows.items()}
        require(bool(points), "No usable daily observations")
        unit = source["unit"] if schema == "terramind.temporal.v1" else source["series"]["unit"]
        return Series(identity, "provider-date", unit, min(points), max(points) + 1, points)
    if schema == ocean.SCHEMA:
        first, stop, values = ocean.hourly_series(vault, ref)
        return Series(
            "ndbc:" + source["station"].lower() + ":wt-median",
            "utc-hourly-ndbc",
            "degC",
            first,
            stop,
            values,
        )
    if schema == ocean_observations.SCHEMA:
        ocean_observations.replay(vault, ref)
        points = {}
        seen = set()
        for line in vault.get(source["rows"]["sha256"]).splitlines():
            row = json.loads(line)
            index = _coastal_index(row["time_utc"])
            require(index not in seen, "Duplicate coastal observation")
            seen.add(index)
            if row["usable"] and row["level_m"] is not None:
                points[index] = _number(row["level_m"])
        # Count missing measurements against the requested inclusive days,
        # not the first/last surviving row (which would conceal outages).
        start = datetime.strptime(source["selection"]["begin_date"], "%Y%m%d")
        end = datetime.strptime(source["selection"]["end_date"], "%Y%m%d") + timedelta(days=1)
        first, stop = start.toordinal() * 240, end.toordinal() * 240
        require(all(first <= k < stop for k in seen), "Coastal observation outside request")
        return Series(
            "coops:" + source["station"]["id"], "utc-six-minute", "m", first, stop, points
        )
    if schema == "terramind.kepler.v1":
        from .astronomy import replay_kepler

        replay_kepler(vault, ref)
        points = {}
        seen = set()
        for line in vault.get(source["rows"]["sha256"]).splitlines():
            row = json.loads(line)
            index = row["CADENCENO"]
            require(exact_int(index, 0, 2**31 - 1) and index not in seen, "Invalid Kepler cadence")
            seen.add(index)
            if row["usable_pdc"]:
                points[index] = _number(row["PDCSAP_FLUX"])
        require(bool(seen), "Empty astronomical observation archive")
        # Cadence numbers are not UTC timestamps. Do not join them to Earth data.
        return Series(
            f"kepler:{source['target']}:pdc",
            "kepler-native-cadence",
            "electron/s",
            min(seen),
            max(seen) + 1,
            points,
        )
    raise ValueError("No EAGLE EYE measurement adapter for this manifest schema")


def _sources(vault, inputs):
    series = [load(vault, ref) for ref in inputs]
    require(len({s.axis for s in series}) == 1, "Incompatible measurement time axes")
    require(len({s.identity for s in series}) == len(series), "Duplicate scientific series")
    # Native Kepler cadence alignment beyond a single archive is not calibrated.
    require(
        series[0].axis != "kepler-native-cadence" or len(series) == 1,
        "Kepler cross-target alignment is not implemented",
    )
    return series


def validate(m):
    require(isinstance(m, dict) and m.get("schema") in SCHEMAS, "Invalid EAGLE EYE schema")
    require(
        m.get("algorithm") == ALGORITHM and m.get("scope") == SCOPE,
        "Invalid EAGLE EYE interpretation",
    )
    if m["schema"] == REPORT:
        require(
            keys(m, "schema algorithm scope plan evidence")
            and address(m["plan"])
            and keys(m["evidence"], "sha256 bytes")
            and address(m["evidence"]["sha256"])
            and exact_int(m["evidence"]["bytes"], 1, MAX_REPORT),
            "Invalid EAGLE EYE report",
        )
        return
    require(
        keys(m, "schema algorithm scope inputs axis bounds scales max_lag minimum tail_rank"),
        "Invalid EAGLE EYE plan",
    )
    inputs = m["inputs"]
    require(
        isinstance(inputs, list)
        and 1 <= len(inputs) <= MAX_STREAMS
        and all(address(ref) for ref in inputs)
        and inputs == sorted(set(inputs)),
        "Invalid EAGLE EYE sources",
    )
    require(
        m["axis"]
        in ("provider-date", "utc-six-minute", "kepler-native-cadence", "utc-hourly-ndbc"),
        "Invalid measurement axis",
    )
    bounds = m["bounds"]
    require(
        isinstance(bounds, list)
        and len(bounds) == 4
        and all(exact_int(x, 0, 2**31) for x in bounds)
        and all(a < b for a, b in zip(bounds, bounds[1:]))
        and bounds[-1] - bounds[0] <= MAX_POINTS,
        "Invalid chronological partitions",
    )
    scales = m["scales"]
    require(
        isinstance(scales, list)
        and 1 <= len(scales) <= 5
        and all(exact_int(n, 1, 64) for n in scales)
        and scales == sorted(set(scales))
        and scales[0] == 1,
        "Invalid multiscale windows",
    )
    require(
        exact_int(m["max_lag"], 0, 6)
        and exact_int(m["minimum"], 12, 1000)
        and m["tail_rank"] in ("0.05", "0.1", "0.2"),
        "Invalid research thresholds",
    )


def freeze(vault, inputs, *, scales=(1, 4, 8), max_lag=3, minimum=24, tail_rank="0.1", bounds=None):
    inputs = sorted(inputs)
    require(
        1 <= len(inputs) <= MAX_STREAMS
        and len(set(inputs)) == len(inputs)
        and all(address(ref) for ref in inputs),
        "Provide distinct scientific source addresses",
    )
    series = _sources(vault, inputs)
    low, high = max(s.first for s in series), min(s.stop for s in series)
    if bounds is None:
        low = max(low, high - MAX_POINTS)
        length = high - low
        bounds = [low, low + length * 4 // 10, low + length * 7 // 10, high]
    plan = {
        "schema": PLAN,
        "algorithm": ALGORITHM,
        "scope": SCOPE,
        "inputs": inputs,
        "axis": series[0].axis,
        "bounds": list(bounds),
        "scales": list(scales),
        "max_lag": max_lag,
        "minimum": minimum,
        "tail_rank": tail_rank,
    }
    validate(plan)
    require(
        low <= plan["bounds"][0] < plan["bounds"][-1] <= high,
        "Plan extends outside shared source time support",
    )
    return vault.publish_manifest(plan)


def blob_refs(m):
    if m["schema"] == REPORT:
        yield m["evidence"]["sha256"]


def verify_links(vault, m):
    if m["schema"] == PLAN:
        for ref in m["inputs"]:
            source = vault.verify(ref)
            require(
                source["schema"]
                in (
                    "terramind.temporal.v1",
                    "terramind.daily-series.v1",
                    ocean_observations.SCHEMA,
                    ocean.SCHEMA,
                    "terramind.kepler.v1",
                ),
                "Unsupported scientific dependency",
            )
    else:
        require(vault.verify(m["plan"])["schema"] == PLAN, "Missing EAGLE EYE plan")
        require(
            vault.verify_blob(m["evidence"]["sha256"]) == m["evidence"]["bytes"],
            "EAGLE EYE evidence byte count mismatch",
        )
        require(
            digest(_evidence(vault, m["plan"])) == m["evidence"]["sha256"],
            "EAGLE EYE semantic replay mismatch",
        )


def _fmt(value):
    return None if value is None else str(value)


def _block(points, left, width, scales, center, sigma):
    raw = [points.get(k) for k in range(left, left + width)]
    coverage = sum(x is not None for x in raw)
    row = {"start": left, "stop": left + width, "observed": coverage, "score": None}
    # Missing measurements never become zero; calibration and holdout use
    # identical complete-block coverage to make ranks comparable.
    if coverage != width or not sigma:
        return row
    normalized = [(x - center) / sigma for x in raw]
    prefix = [Decimal(0)]
    for x in normalized:
        prefix.append(prefix[-1] + x)
    best = None
    for scale in scales:
        denominator = Decimal(scale).sqrt()
        for offset in range(width - scale + 1):
            signed = (prefix[offset + scale] - prefix[offset]) / denominator
            candidate = (abs(signed), scale, offset, signed)
            if best is None or candidate[0] > best[0]:
                best = candidate
    score, scale, offset, signed = best
    row.update(
        score=_fmt(score),
        scale=scale,
        signal_start=left + offset,
        direction=1 if signed > 0 else -1 if signed < 0 else 0,
        max_point_score=_fmt(max(map(abs, normalized))),
    )
    return row


def _weak(series, plan):
    a, b, c, d = plan["bounds"]
    width = max(plan["scales"])
    train = [series.values[k] for k in range(a, b) if k in series.values]
    quality = len(train) >= max(20, 2 * width) and 10 * len(train) >= 7 * (b - a)
    center, mad = temporal.robust(train) if quality else (None, None)
    sigma = mad * MAD_NORMAL_SCALE if mad is not None else None
    result = {
        "identity": series.identity,
        "unit": series.unit,
        "training_observations": len(train),
        "training_expected": b - a,
        "center": _fmt(center),
        "mad": _fmt(mad),
        "calibration": [],
        "holdout": [],
        "status": "INSUFFICIENT_TRAINING"
        if not quality
        else "ZERO_TRAINING_DISPERSION"
        if not sigma
        else "SCORED",
    }
    if not sigma:
        return result
    # The frozen baseline can confuse slow changes/cycles with new signals.
    # Challenge it with a second, adaptive reference using only earlier ticks.
    # Calibrate the two block maxima jointly on the same complete blocks.
    reference_width = max(64, 8 * width)
    result["adaptive_reference_ticks"] = reference_width
    for label, start, end in (("calibration", b, c), ("holdout", c, d)):
        for x in range(start, end - width + 1, width):
            row = _block(series.values, x, width, plan["scales"], center, sigma)
            ref_start = max(a, x - reference_width)
            prior = [series.values[k] for k in range(ref_start, x) if k in series.values]
            local_center, local_mad = (
                temporal.robust(prior)
                if len(prior) >= 20 and len(prior) * 10 >= 7 * (x - ref_start)
                else (None, None)
            )
            local_sigma = local_mad * MAD_NORMAL_SCALE if local_mad is not None else None
            row["adaptive"] = _block(
                series.values, x, width, plan["scales"], local_center, local_sigma
            )
            row["adaptive"]["reference_observed"] = len(prior)
            row["adaptive"]["reference_expected"] = x - ref_start
            result[label].append(row)
    calibration = [
        (Decimal(row["score"]), Decimal(row["adaptive"]["score"]))
        for row in result["calibration"]
        if row["score"] is not None and row["adaptive"]["score"] is not None
    ]
    if len(calibration) < 8:
        result["status"] = "INSUFFICIENT_CALIBRATION"
    for row in result["holdout"]:
        row["tail_rank"] = None
        row["adaptive_tail_rank"] = None
        row["candidate"] = None
        adaptive = row["adaptive"]
        if row["score"] is None or adaptive["score"] is None or len(calibration) < 8:
            continue
        # Block maxima include all searched scales/windows; tail ranks are
        # descriptive rarity, not an independent p-value or global FDR.
        rank = Decimal(1 + sum(x >= Decimal(row["score"]) for x, _ in calibration)) / (
            1 + len(calibration)
        )
        local_rank = Decimal(1 + sum(y >= Decimal(adaptive["score"]) for _, y in calibration)) / (
            1 + len(calibration)
        )
        row["tail_rank"], row["adaptive_tail_rank"] = _fmt(rank), _fmt(local_rank)
        overlap = max(row["signal_start"], adaptive["signal_start"]) < min(
            row["signal_start"] + row["scale"], adaptive["signal_start"] + adaptive["scale"]
        )
        if (
            max(rank, local_rank) <= Decimal(plan["tail_rank"])
            and overlap
            and row["direction"] == adaptive["direction"] != 0
        ):
            row["candidate"] = (
                "COHERENT_WEAK_SIGNAL"
                if min(row["scale"], adaptive["scale"]) > 1
                and max(Decimal(row["max_point_score"]), Decimal(adaptive["max_point_score"])) < 3
                else "UNUSUAL_BLOCK"
            )
    return result


def _difference_rows(x, y, lags, left, right):
    # Every lag gets EXACTLY the same matched timestamps inside its own
    # partition. No interpolation or differencing across a missing tick.
    start, stop = left + 1 - min(0, min(lags)), right - max(0, max(lags))
    rows = [
        k
        for k in range(start, stop)
        if k in x and k - 1 in x and all(k + lag in y and k + lag - 1 in y for lag in lags)
    ]
    return rows, max(0, stop - start)


def _lag_scores(x, y, lags, left, right, minimum):
    rows, expected = _difference_rows(x, y, lags, left, right)
    scores = {}
    for lag in lags:
        pairs = [(x[k] - x[k - 1], y[k + lag] - y[k + lag - 1]) for k in rows]
        scores[lag] = temporal.spearman(pairs, minimum) if len(rows) * 10 >= expected * 7 else None
    return scores, len(rows), expected


def _pair(x, y, plan):
    a, b, c, d = plan["bounds"]
    lag_range = list(range(-plan["max_lag"], plan["max_lag"] + 1))
    minimum = plan["minimum"]
    training, n, expected = _lag_scores(x.values, y.values, lag_range, a, b, minimum)
    eligible = [lag for lag in lag_range if training[lag] is not None]
    result = {
        "left": x.identity,
        "right": y.identity,
        "training_pairs": n,
        "training_expected": expected,
        "training_scores": {str(k): _fmt(v) for k, v in training.items()},
        "selected_lag": None,
        "direction": None,
        "calibration": None,
        "holdout": None,
        "status": "INSUFFICIENT_OR_CONSTANT_TRAINING",
    }
    if not eligible:
        return result
    # Freeze one candidate using earlier data only; tie breaks toward small lag.
    lag = min(eligible, key=lambda k: (-abs(training[k]), abs(k), k))
    rho = training[lag]
    direction = 1 if rho > 0 else -1 if rho < 0 else 0
    result.update(selected_lag=lag, direction=direction)
    if not direction or abs(rho) < Decimal("0.4"):
        result["status"] = "NO_TRAINING_CANDIDATE"
        return result
    # The time-shift controls lie outside the searched lag family. Keep them
    # fixed and on the same eligible rows as the chosen candidate.
    shift = 2 * plan["max_lag"] + 7
    controls = [lag - shift, lag, lag + shift]
    passes = []
    for label, low, high in (("calibration", b, c), ("holdout", c, d)):
        scores, count, total = _lag_scores(x.values, y.values, controls, low, high, minimum)
        signed = None if scores[lag] is None else direction * scores[lag]
        margin = (
            None
            if any(v is None for v in scores.values())
            else signed - max(abs(scores[k]) for k in controls if k != lag)
        )
        passed = (
            signed is not None
            and margin is not None
            and signed >= Decimal("0.4")
            and margin >= Decimal("0.1")
        )
        result[label] = {
            "matched": count,
            "expected": total,
            "scores": {str(k): _fmt(v) for k, v in scores.items()},
            "control_margin": _fmt(margin),
            "passed": passed,
        }
        passes.append(passed)
    result["status"] = "HOLDOUT_SCREEN_SURVIVOR" if all(passes) else "CHALLENGED_OR_UNRESOLVED"
    return result


def _evidence(vault, plan_ref):
    plan = vault.verify(plan_ref)
    require(plan["schema"] == PLAN, "Expected EAGLE EYE plan")
    series = _sources(vault, plan["inputs"])
    require(
        all(
            s.axis == plan["axis"] and s.first <= plan["bounds"][0] and s.stop >= plan["bounds"][-1]
            for s in series
        ),
        "Frozen source scope mismatch",
    )
    with localcontext() as ctx:
        ctx.prec = 40
        signal = [_weak(s, plan) for s in series]
        pairs = [_pair(x, y, plan) for x, y in combinations(series, 2)]
    evidence = {
        "axis": plan["axis"],
        "bounds": plan["bounds"],
        "sources": plan["inputs"],
        "weak_signal": signal,
        "associations": pairs,
        "coverage": [
            {
                "identity": s.identity,
                "eligible": sum(plan["bounds"][0] <= k < plan["bounds"][-1] for k in s.values),
                "expected": plan["bounds"][-1] - plan["bounds"][0],
            }
            for s in series
        ],
        "research_questions": [
            {
                "identity": item["identity"],
                "block": [row["start"], row["stop"]],
                "kind": row["candidate"],
                "question": "Does the unusual signal recur in new, independently measured observations?",
                "competing_explanations": [
                    "persistent physical change",
                    "ordinary nonstationarity",
                    "measurement artifact or sampling bias",
                ],
                "falsifier": "New data and independent instrument checks fail to reproduce the signal.",
                "status": "AWAITING_INDEPENDENT_CHALLENGER",
            }
            for item in signal
            for row in item["holdout"]
            if row["candidate"]
        ]
        + [
            {
                "identities": [item["left"], item["right"]],
                "lag_ticks": item["selected_lag"],
                "direction": item["direction"],
                "question": "Does the frozen lead-lag relationship survive an independent new interval?",
                "competing_explanations": [
                    "shared external driver",
                    "measurement timing or processing",
                    "chance association",
                ],
                "falsifier": "The frozen direction or lag loses to matched time-shift controls.",
                "status": "AWAITING_INDEPENDENT_CHALLENGER",
            }
            for item in pairs
            if item["status"] == "HOLDOUT_SCREEN_SURVIVOR"
        ],
        "searched_pair_lags": len(pairs) * (2 * plan["max_lag"] + 1),
        "interpretation": SCOPE,
        "next": "Independent CHALLENGER review with new observations; no automatic promotion.",
    }
    raw = canonical(evidence)
    require(len(raw) <= MAX_REPORT, "EAGLE EYE evidence exceeds byte budget")
    return raw


def run(vault, plan_ref):
    raw = _evidence(vault, plan_ref)
    return vault.publish_manifest(
        {
            "schema": REPORT,
            "algorithm": ALGORITHM,
            "scope": SCOPE,
            "plan": plan_ref,
            "evidence": {"sha256": vault.put(raw), "bytes": len(raw)},
        }
    )


def replay(vault, ref):
    m = vault.verify(ref)
    require(
        m["schema"] == REPORT,
        "EAGLE EYE replay did not reproduce the archived evidence",
    )
    return ref


def results(vault, ref):
    replay(vault, ref)
    return json.loads(vault.get(vault.manifest(ref)["evidence"]["sha256"]))


def _ranges(indices):
    """Compact an ordered list of absent ticks into half-open ranges."""
    spans = []
    for k in indices:
        if spans and spans[-1][1] == k:
            spans[-1][1] += 1
        else:
            spans.append([k, k + 1])
    return spans


def blindspots(vault, ref):
    """Explain every missing or unscored tick without implying a detection."""
    evidence = results(vault, ref)
    plan = vault.manifest(vault.manifest(ref)["plan"])
    streams = _sources(vault, plan["inputs"])
    a, b, c, d = plan["bounds"]
    result = []
    for stream, weak in zip(streams, evidence["weak_signal"]):
        missing = _ranges(k for k in range(a, d) if k not in stream.values)
        assessed = set()
        for row in weak["holdout"]:
            if row["tail_rank"] is not None and row["adaptive_tail_rank"] is not None:
                assessed.update(range(row["start"], row["stop"]))
        result.append(
            {
                "identity": stream.identity,
                "missing_ranges": missing,
                "missing_ticks": sum(stop - start for start, stop in missing),
                "unassessed_holdout_ranges": _ranges(k for k in range(c, d) if k not in assessed),
                "unassessed_holdout_ticks": d - c - len(assessed),
                "assessed_holdout_ticks": len(assessed),
                "status": weak["status"],
            }
        )
    return {
        "report": ref,
        "axis": plan["axis"],
        "bounds": [a, b, c, d],
        "streams": result,
        "scope": "Missing and unscored ticks are unknown, not evidence of absence.",
    }
