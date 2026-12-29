"""Calendar-aware research candidates and chronological cross-station comparisons.

Archived daily summaries are not simultaneous instrument observations. All scores
are descriptive and computed from past data; no significance or causal claims.
"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, localcontext
import json
from dataclasses import dataclass

from .anomaly import median_sorted, MAD_NORMAL_SCALE, MAX_DERIVED_BYTES
from .ghcn import DATASET, TRANSFORM
from .vault import canonical, IntegrityError

TEMPORAL = "barsack.seasonal-multiscale.v1"
ASSOCIATION = "barsack.matched-rank-holdout.v1"
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Daily:
    day: date
    value: Decimal
    line: int
    slot: int


def read_series(vault, address, element):
    source = vault.verify(address)
    if (
        source["schema"] != "terramind.snapshot.v1"
        or source.get("dataset") != DATASET
        or source.get("transform") != TRANSFORM
    ):
        raise ValueError("Expected a validated GHCN-Daily snapshot")
    desc = source["observations"]
    if vault.verify_blob(desc["sha256"]) > MAX_DERIVED_BYTES:
        raise ValueError("Observation artifact exceeds analysis bound")
    raw = vault.get(desc["sha256"])
    station = source["station"]["station_id"]
    counts = dict(selected=0, missing=0, flagged=0, unknown_unit=0, eligible=0)
    unit = None
    observations = {}
    seen = set()
    count = 0
    for line in raw.splitlines():
        row = json.loads(line)
        count += 1
        if row["element"] != element:
            continue
        counts["selected"] += 1
        day = date.fromisoformat(row["observation_date"])
        if row["station_id"] != station or day in seen:
            raise IntegrityError("Duplicate day or inconsistent station")
        seen.add(day)
        if row["missing"]:
            counts["missing"] += 1
        elif row["quality_flag"] is not None or row.get("local_quality_flags"):
            counts["flagged"] += 1
        elif row["unit"] is None or row["normalized_value"] is None:
            counts["unknown_unit"] += 1
        else:
            value = Decimal(row["normalized_value"])
            if not value.is_finite() or (unit is not None and unit != row["unit"]):
                raise IntegrityError("Nonfinite value or inconsistent units")
            unit = row["unit"]
            observations[day] = Daily(day, value, row["source_line"], row["source_day_slot"])
            counts["eligible"] += 1
    if count != desc["count"]:
        raise IntegrityError("Snapshot row count mismatch")
    if not observations:
        raise ValueError("No eligible observations for requested element")
    return source["station"], unit, observations, counts


def calendar_slot(day):
    # Leap-year reference avoids moving March–December by one day in leap years.
    return date(2000, day.month, day.day).timetuple().tm_yday - 1


def robust(values):
    center = median_sorted(sorted(values))
    mad = median_sorted(sorted(abs(x - center) for x in values))
    return center, mad


def deviation(value, center, mad, threshold):
    delta = value - center
    score = abs(delta) / (MAD_NORMAL_SCALE * mad) if mad else None
    kind = (
        "zero_dispersion_deviation"
        if not mad and delta
        else "robust_deviation"
        if score is not None and score >= threshold
        else None
    )
    return {
        "median": str(center),
        "mad": str(mad),
        "delta": str(delta),
        "robust_score": None if score is None else str(score),
        "candidate": kind,
    }


def temporal(
    vault,
    snapshot,
    element,
    years=10,
    radius=15,
    min_years=3,
    threshold="4",
    scales=(7, 30),
    reference_days=90,
):
    if (
        not 2 <= min_years <= years <= 30
        or not 1 <= radius <= 30
        or not 1 <= len(scales) <= 5
        or tuple(sorted(set(scales))) != tuple(scales)
        or any(type(n) is not int or not 2 <= n <= 180 for n in scales)
        or not max(scales) <= reference_days <= 365
    ):
        raise ValueError("Invalid seasonal year, radius, or shift window bounds")
    cutoff = Decimal(threshold)
    if not cutoff.is_finite() or not 0 < cutoff <= 1000:
        raise ValueError("Invalid threshold")
    station, unit, observations, counts = read_series(vault, snapshot, element)
    buckets = defaultdict(dict)
    residuals = {}
    last_year = None
    result = bytearray()
    counts.update(
        seasonal_evaluated=0,
        seasonal_candidates=0,
        insufficient_seasonal=0,
        shift_evaluated=0,
        shift_candidates=0,
    )
    # Require at least 70% of calendar window samples for each contributing year.
    needed = ((2 * radius + 1) * 7 + 9) // 10
    with localcontext() as ctx:
        ctx.prec = 40
        for day, obs in sorted(observations.items()):
            if last_year != day.year:
                for year in list(buckets):
                    if year < day.year - years:
                        del buckets[year]
                last_year = day.year
            slot = calendar_slot(day)
            slots = [(slot + offset) % 366 for offset in range(-radius, radius + 1)]
            pool = []
            supporting_years = []
            for year in range(day.year - years, day.year):
                past = buckets.get(year, {})
                samples = [past[s] for s in slots if s in past]
                if len(samples) >= needed:
                    pool.extend(samples)
                    supporting_years.append(year)
            row = {
                "date": day.isoformat(),
                "value": str(obs.value),
                "source_line": obs.line,
                "source_day_slot": obs.slot,
                "seasonal": None,
                "shifts": [],
            }
            if len(supporting_years) >= min_years:
                center, mad = robust(pool)
                seasonal = deviation(obs.value, center, mad, cutoff)
                seasonal.update(years=supporting_years, samples=len(pool))
                row["seasonal"] = seasonal
                residuals[day] = obs.value - center
                counts["seasonal_evaluated"] += 1
                counts["seasonal_candidates"] += bool(seasonal["candidate"])
                # Recent and reference windows are disjoint calendar intervals.
                # Missing days do not silently become zero or change window length.
                for n in scales:
                    recent = [
                        residuals[d]
                        for i in range(n)
                        if i < day.toordinal() and (d := day - i * DAY) in residuals
                    ]
                    reference = [
                        residuals[d]
                        for i in range(n, n + reference_days)
                        if i < day.toordinal() and (d := day - i * DAY) in residuals
                    ]
                    if (
                        len(recent) < (n * 7 + 9) // 10
                        or len(reference) < (reference_days * 7 + 9) // 10
                    ):
                        continue
                    recent_center = median_sorted(sorted(recent))
                    center, mad = robust(reference)
                    shift = deviation(recent_center, center, mad, cutoff)
                    shift.update(
                        recent_days=n,
                        recent_samples=len(recent),
                        reference_days=reference_days,
                        reference_samples=len(reference),
                        recent_median=str(recent_center),
                    )
                    row["shifts"].append(shift)
                    counts["shift_evaluated"] += 1
                    counts["shift_candidates"] += bool(shift["candidate"])
            else:
                counts["insufficient_seasonal"] += 1
            result.extend(canonical(row))
            if len(result) > MAX_DERIVED_BYTES:
                raise ValueError("Temporal output exceeds safe bound")
            # Never insert the current year into its own seasonal reference.
            buckets[day.year][slot] = obs.value
    manifest = {
        "schema": "terramind.temporal.v1",
        "algorithm": TEMPORAL,
        "snapshot": snapshot,
        "station": station,
        "element": element,
        "unit": unit,
        "parameters": {
            "years": years,
            "radius": radius,
            "min_years": min_years,
            "threshold": str(cutoff),
            "scales": list(scales),
            "reference_days": reference_days,
        },
        "counts": counts,
        "rows": {"sha256": vault.put(bytes(result)), "count": len(observations)},
        "interpretation": "Seasonal and shift candidates, not causal laws, hazard alerts or calibrated probabilities.",
    }
    return vault.publish_manifest(manifest)


def ranks(values):
    order = sorted(range(len(values)), key=values.__getitem__)
    out = [Decimal(0)] * len(order)
    i = 0
    while i < len(order):
        j = i + 1
        while j < len(order) and values[order[i]] == values[order[j]]:
            j += 1
        rank = Decimal(i + 1 + j) / 2
        for k in range(i, j):
            out[order[k]] = rank
        i = j
    return out


def spearman(pairs, minimum):
    n = len(pairs)
    if n < minimum:
        return None
    a, b = map(ranks, zip(*pairs))
    center = Decimal(n + 1) / 2
    u, v = [x - center for x in a], [x - center for x in b]
    denom = sum(x * x for x in u) * sum(x * x for x in v)
    if not denom:
        return None
    return sum(x * y for x, y in zip(u, v)) / denom.sqrt()


def load_residuals(vault, address):
    m = vault.verify(address)
    if m["schema"] != "terramind.temporal.v1" or m["algorithm"] != TEMPORAL:
        raise ValueError("Expected seasonal temporal analysis")
    rows = vault.get(m["rows"]["sha256"]).splitlines()
    if len(rows) != m["rows"]["count"]:
        raise IntegrityError("Temporal row count mismatch")
    out = {}
    seen = set()
    for line in rows:
        row = json.loads(line)
        day = date.fromisoformat(row["date"])
        if day in seen:
            raise IntegrityError("Duplicate residual date")
        seen.add(day)
        if row["seasonal"] is not None:
            value = Decimal(row["seasonal"]["delta"])
            if not value.is_finite():
                raise IntegrityError("Nonfinite residual")
            out[day] = value
    return m, out


def associate(vault, left, right, start, split, end, minimum=60):
    """Match stated calendar dates, no interpolation, fit or lag search."""
    start, split, end = map(date.fromisoformat, (start, split, end))
    if not start < split < end or not 10 <= minimum <= 10000:
        raise ValueError("Require ordered start, holdout start, end, and bounded support")
    with localcontext() as ctx:
        ctx.prec = 40
        a, x = load_residuals(vault, left)
        b, y = load_residuals(vault, right)
        if a["station"]["station_id"] == b["station"]["station_id"]:
            raise ValueError("Distinct station identifiers required for cross-station comparison")
        results = {}
        joined = bytearray()
        for name, low, high in (("earlier", start, split), ("holdout", split, end)):
            xs = {d for d in x if low <= d < high}
            ys = {d for d in y if low <= d < high}
            matched = sorted(xs & ys)
            pairs = [(x[d], y[d]) for d in matched]
            score = spearman(pairs, minimum)
            results[name] = {
                "calendar_days": (high - low).days,
                "left_days": len(xs),
                "right_days": len(ys),
                "matched_days": len(matched),
                "left_only": len(xs - ys),
                "right_only": len(ys - xs),
                "spearman": None if score is None else str(score),
            }
            for day in matched:
                joined.extend(
                    canonical(
                        {
                            "date": day.isoformat(),
                            "partition": name,
                            "left_residual": str(x[day]),
                            "right_residual": str(y[day]),
                        }
                    )
                )
        if len(joined) > MAX_DERIVED_BYTES:
            raise ValueError("Association artifact exceeds bound")
    return vault.publish_manifest(
        {
            "schema": "terramind.association.v1",
            "algorithm": ASSOCIATION,
            "inputs": [left, right],
            "series": [
                {"station": m["station"], "element": m["element"], "unit": m["unit"]}
                for m in (a, b)
            ],
            "parameters": {
                "start": start.isoformat(),
                "split": split.isoformat(),
                "end": end.isoformat(),
                "minimum": minimum,
            },
            "partitions": results,
            "pairs": {
                "sha256": vault.put(bytes(joined)),
                "count": sum(r["matched_days"] for r in results.values()),
            },
            "interpretation": "Same reported calendar date, not validated simultaneous time or spatial overlap. "
            "Descriptive rank association only; common provider, autocorrelation, station history "
            "and multiple testing preclude independent validation or causal inference.",
        }
    )


def replay_temporal(vault, address):
    m = vault.verify(address)
    if m["schema"] == "terramind.temporal.v1":
        params = dict(m["parameters"])
        params["scales"] = tuple(params["scales"])
        result = temporal(vault, m["snapshot"], m["element"], **params)
    elif m["schema"] == "terramind.association.v1":
        result = associate(vault, *m["inputs"], **m["parameters"])
    else:
        raise ValueError("Unsupported temporal research artifact")
    if result != address:
        raise IntegrityError("Temporal research replay changed its content address")
    return result
