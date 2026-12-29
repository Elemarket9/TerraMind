"""Falsifiable daily association protocol and independent negative-control checks.

Evidence is retained on both sides. A passed retrospective threshold is not a
law, confidence interval, external validation, or demonstration of causality.
"""

from datetime import date, timedelta
from decimal import Decimal, localcontext
import json

from .solar import SOURCES, MAX_OUTPUT, replay_solar
from .temporal import load_residuals, spearman, replay_temporal
from .ghcn import replay as replay_snapshot
from .vault import canonical, IntegrityError

ALGORITHM = "challenger.daily-association.v1"
DAY = timedelta(days=1)
PLAN_FIELDS = {
    "schema",
    "algorithm",
    "question",
    "left_id",
    "right_id",
    "start",
    "split",
    "end",
    "direction",
    "minimum_pairs",
    "minimum_coverage",
    "minimum_level_rho",
    "minimum_difference_rho",
    "minimum_control_margin",
    "control_shifts",
    "minimum_year_blocks",
    "minimum_year_fraction",
    "study_kind",
}


def validate_plan(p):
    if (
        not isinstance(p, dict)
        or p.keys() != PLAN_FIELDS
        or p["schema"] != "terramind.challenge-plan.v1"
        or p["algorithm"] != ALGORITHM
        or p["study_kind"]
        not in ("retrospective_predeclared_parameters", "retrospective_exploratory")
        or not all(
            isinstance(p[k], str) and 0 < len(p[k]) <= 1000
            for k in ("question", "left_id", "right_id")
        )
        or p["left_id"] == p["right_id"]
        or type(p["direction"]) is not int
        or p["direction"] not in (-1, 1)
    ):
        raise ValueError("Invalid challenge protocol")
    a, b, c = map(date.fromisoformat, (p["start"], p["split"], p["end"]))
    if not date(1900, 1, 1) <= a < b < c <= date(2100, 1, 1) or (c - a).days > 36525:
        raise ValueError("Invalid bounded calendar partitions")
    if type(p["minimum_pairs"]) is not int or not 10 <= p["minimum_pairs"] <= 10000:
        raise ValueError("Invalid required pairs")
    if type(p["minimum_year_blocks"]) is not int or not 1 <= p["minimum_year_blocks"] <= 100:
        raise ValueError("Invalid annual block support")
    shifts = p["control_shifts"]
    if (
        not isinstance(shifts, list)
        or not 2 <= len(shifts) <= 8
        or not all(type(x) is int and 7 <= abs(x) <= 730 for x in shifts)
        or sorted(set(shifts)) != shifts
        or not shifts[0] < 0 < shifts[-1]
    ):
        raise ValueError("Require bounded fixed positive and negative shift controls")
    for k in (
        "minimum_coverage",
        "minimum_level_rho",
        "minimum_difference_rho",
        "minimum_control_margin",
        "minimum_year_fraction",
    ):
        if not isinstance(p[k], str):
            raise ValueError("Thresholds must be decimal strings")
        n = Decimal(p[k])
        if not n.is_finite() or not 0 < n <= 1:
            raise ValueError("Threshold must be positive and <= 1")
    return a, b, c


def register_plan(vault, p):
    validate_plan(p)
    return vault.publish_manifest(p)


def series(vault, address):
    m = vault.verify(address)
    if m["schema"] == "terramind.temporal.v1":
        # Challenge the derived observation against the original archived bytes,
        # not merely the submitting node's hash of its own derived content.
        replay_snapshot(vault, m["snapshot"])
        replay_temporal(vault, address)
        m, rows = load_residuals(vault, address)
        return f"ghcn:{m['station']['station_id']}:{m['element']}:seasonal-residual", rows
    if m["schema"] != "terramind.daily-series.v1":
        raise ValueError("Unsupported challenge input")
    replay_solar(vault, address)
    source = SOURCES.get(m["provider"])
    if source is None or m["series"] != source:
        raise IntegrityError("Daily-series source metadata mismatch")
    raw = vault.get(m["rows"]["sha256"]).splitlines()
    seen = set()
    out = {}
    for line in raw:
        r = json.loads(line)
        when = date.fromisoformat(r["date"])
        if when in seen:
            raise IntegrityError("Duplicate daily challenge date")
        seen.add(when)
        if r["usable"]:
            v = Decimal(r["value"])
            if not v.is_finite():
                raise IntegrityError("Nonfinite challenge observation")
            out[when] = v
    if len(seen) != m["rows"]["count"]:
        raise IntegrityError("Daily-series count mismatch")
    return source["series_id"], out


def decimal_or_none(x):
    return str(x) if x is not None else None


def partition(x, y, lo, hi, p, name):
    shifts = [0, *p["control_shifts"]]
    common = []
    # Use same eligible dates for observed and all shifted controls; never
    # read outside partition, nor bridge missing dates with artificial changes.
    start = lo + timedelta(days=1 - min(shifts))
    stop = hi - timedelta(days=max(shifts))
    possible = max(0, (stop - start).days)
    for i in range(possible):
        t = start + i * DAY
        if (
            t in x
            and t - DAY in x
            and all(t + timedelta(days=k) in y and t + timedelta(days=k) - DAY in y for k in shifts)
        ):
            common.append(t)
    n = len(common)
    minimum = p["minimum_pairs"]

    def pairs(days, shift, difference):
        delta = timedelta(days=shift)
        if difference:
            return [(x[t] - x[t - DAY], y[t + delta] - y[t + delta - DAY]) for t in days]
        return [(x[t], y[t + delta]) for t in days]

    level = {k: spearman(pairs(common, k, False), minimum) for k in shifts}
    diff = {k: spearman(pairs(common, k, True), minimum) for k in shifts}
    direction = p["direction"]

    def margin(scores):
        if any(v is None for v in scores.values()):
            return None
        return direction * scores[0] - max(abs(scores[k]) for k in shifts if k)

    coverage = Decimal(n) / possible if possible else Decimal(0)
    observations = []
    support = 0
    consistent = 0
    for year in sorted({t.year for t in common}):
        days = [t for t in common if t.year == year]
        available = max(0, (min(stop, date(year + 1, 1, 1)) - max(start, date(year, 1, 1))).days)
        if available < 180 or len(days) < max(90, (available * 7 + 9) // 10):
            continue
        r = spearman(pairs(days, 0, False), 90)
        d = spearman(pairs(days, 0, True), 90)
        if r is not None and d is not None:
            support += 1
            ok = direction * r > 0 and direction * d > 0
            consistent += bool(ok)
            observations.append(
                {
                    "year": year,
                    "matched": len(days),
                    "level_rho": str(r),
                    "difference_rho": str(d),
                    "sign_consistent": ok,
                }
            )
    annual_fraction = Decimal(consistent) / support if support else Decimal(0)
    checks = []

    def add(name, passed, detail):
        checks.append(
            {
                "test": name,
                "status": "insufficient"
                if passed is None
                else "supports"
                if passed
                else "challenges",
                "detail": detail,
            }
        )

    add(
        "support",
        None if n < minimum or coverage < Decimal(p["minimum_coverage"]) else True,
        {"matched": n, "possible": possible, "coverage": str(coverage)},
    )
    add(
        "level_association",
        None if level[0] is None else direction * level[0] >= Decimal(p["minimum_level_rho"]),
        decimal_or_none(level[0]),
    )
    add(
        "first_difference",
        None if diff[0] is None else direction * diff[0] >= Decimal(p["minimum_difference_rho"]),
        decimal_or_none(diff[0]),
    )
    for label, scores in (("shifted_level_control", level), ("shifted_difference_control", diff)):
        score = margin(scores)
        add(
            label,
            None if score is None else score >= Decimal(p["minimum_control_margin"]),
            {
                "margin": decimal_or_none(score),
                "scores": {str(k): decimal_or_none(v) for k, v in scores.items()},
            },
        )
    add(
        "annual_sign_stability",
        None
        if support < p["minimum_year_blocks"]
        else annual_fraction >= Decimal(p["minimum_year_fraction"]),
        {
            "supported_years": support,
            "consistent_years": consistent,
            "fraction": str(annual_fraction),
            "year_results": observations,
        },
    )
    result = {"partition": name, "start": lo.isoformat(), "end": hi.isoformat(), "checks": checks}
    return result, common


def challenge(vault, plan, left, right):
    p = vault.verify(plan)
    a, b, c = validate_plan(p)
    left_id, x = series(vault, left)
    right_id, y = series(vault, right)
    if left_id != p["left_id"] or right_id != p["right_id"] or left == right:
        raise ValueError("Challenge inputs do not match registered series")
    with localcontext() as ctx:
        ctx.prec = 40
        early, early_days = partition(x, y, a, b, p, "earlier")
        hold, hold_days = partition(x, y, b, c, p, "holdout")
        checks = early["checks"] + hold["checks"]
        # Insufficient support takes precedence: weak evidence cannot establish
        # that a relationship is false; failed criteria remain visible.
        statuses = {r["status"] for r in checks}
        verdict = (
            "insufficient_evidence"
            if "insufficient" in statuses
            else "criteria_not_met"
            if "challenges" in statuses
            else "survives_registered_checks"
        )
        output = bytearray()
        for name, days in (("earlier", early_days), ("holdout", hold_days)):
            for t in days:
                output.extend(
                    canonical(
                        {
                            "partition": name,
                            "date": t.isoformat(),
                            "left": str(x[t]),
                            "left_difference": str(x[t] - x[t - DAY]),
                            "right": {
                                str(k): str(y[t + timedelta(days=k)])
                                for k in [0, *p["control_shifts"]]
                            },
                            "right_difference": {
                                str(k): str(
                                    y[t + timedelta(days=k)] - y[t + timedelta(days=k) - DAY]
                                )
                                for k in [0, *p["control_shifts"]]
                            },
                        }
                    )
                )
                if len(output) > MAX_OUTPUT:
                    raise ValueError("Challenge support artifact exceeds bound")
    return vault.publish_manifest(
        {
            "schema": "terramind.challenge-report.v1",
            "algorithm": ALGORITHM,
            "plan": plan,
            "inputs": [left, right],
            "partitions": [early, hold],
            "verdict": verdict,
            "support_rows": {
                "sha256": vault.put(bytes(output)),
                "count": len(early_days) + len(hold_days),
            },
            "limitations": [
                "Retrospective association, not causal or prospective forecast verification.",
                "Common support can be selective; serial dependence and shifted controls do not establish significance.",
                "Thresholds are research criteria, not calibrated probabilities. Calendar-day labels do not establish simultaneity.",
                "Local protocol address demonstrates exact parameters, not independently certified preregistration.",
            ],
        }
    )


def replay_challenge(vault, address):
    m = vault.verify(address)
    if m["schema"] != "terramind.challenge-report.v1":
        raise ValueError("Expected challenge report")
    if challenge(vault, m["plan"], *m["inputs"]) != address:
        raise IntegrityError("Challenge replay changed its address")
    return address
