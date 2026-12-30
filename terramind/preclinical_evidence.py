"""Private, replayable, measured food-composition validation benchmark.

This endpoint is a compiled observational measurement, not an intervention,
animal/human physiology, or a biological or clinical treatment model.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import fmean, median

from .botanical_evidence import MAX_BYTES, SOURCE, eligible, genus_of, numeric, open_sheet
from .ghana_botanical_inventory import PLANT_GROUPS
from .vault import IntegrityError, Vault, canonical, digest

SCHEMA = "terramind.preclinical-evidence-benchmark.v1"
SCOPE = (
    "Compiled plant-food composition, not real-subject preclinical or clinical endpoints. "
    "A genus-disjoint split within one compilation is not an independent study. "
    "No medicinal or toxicity inference, plant ranking, compound selection or treatment claim."
)
PAIRS = (("MG", "CA"), ("ZN", "FE"))
MIN_GROUPS = 8
MIN_RELATIVE_GAIN = 0.05
MAX_VALUE = 1e9  # malformed spreadsheet guard, not a biological limit


def fold(genus):
    return (
        int.from_bytes(
            hashlib.sha256(("preclinical-food-v1|" + genus).encode()).digest()[:8], "big"
        )
        % 5
    )


def cell(row, metadata, j):
    value = row[j]
    provenance = metadata.get("Non-African data")
    samples = metadata.get("n")
    count = None if samples is None else samples[j]
    return (
        float(value) if numeric(value) and value <= MAX_VALUE else None,
        None if provenance is None else provenance[j] not in (None, ""),
        int(count) if numeric(count) and int(count) == count else None,
    )


def cell_status(c):
    if c[0] is None:
        return "missing_or_invalid"
    if c[1] is True:
        return "flagged_non_african"
    if c[1] is None:
        return "unknown_provenance"
    return "eligible" if eligible(c) else "insufficient_sample_count"


def extract(raw):
    rows = open_sheet(raw)
    if tuple(rows[0][:5]) != (
        "Code",
        "Food name in English",
        "Food name in French",
        "Scientific name",
        "BiblioID/Source",
    ):
        raise IntegrityError("Unexpected WAFCT header")
    fields = {tag for pair in PAIRS for tag in pair}
    tags = {}
    for j, name in enumerate(rows[2]):
        tag = str(name).strip()
        if tag in fields:
            if tag in tags:
                raise IntegrityError("Duplicate nutrient field")
            tags[tag] = j
    if set(tags) != fields:
        raise IntegrityError("Missing benchmark nutrient fields")
    records = {}
    for i, row in enumerate(rows):
        if not (
            isinstance(row[0], str)
            and re.fullmatch(r"\d\d_\d+", row[0])
            and row[0][:2] in PLANT_GROUPS
            and isinstance(row[1], str)
            and isinstance(row[3], str)
            and row[3].strip()
            and not re.search(r"average|calc\.|\brecipe\b", row[1], re.I)
        ):
            continue
        if row[0] in records or len(records) >= 1000:
            raise IntegrityError("Duplicate or oversized food reference data")
        metadata = {}
        for following in rows[i + 1 : i + 8]:
            label = following[0]
            if label not in ("Non-African data", "n", "SD", "min", "max", "median"):
                break
            if label in metadata:
                raise IntegrityError("Duplicate source metadata")
            metadata[label] = following
        records[row[0]] = (
            genus_of(row[3]),
            {tag: cell(row, metadata, j) for tag, j in sorted(tags.items())},
        )
    if not records:
        raise IntegrityError("No suitable food reference rows")
    return records


def fit(train):
    """Fit log1p-space regression using training genera only."""
    xs, ys = zip(*train)
    xbar, ybar = fmean(xs), fmean(ys)
    denom = math.fsum((x - xbar) ** 2 for x in xs)
    if denom <= 1e-12:
        return None
    slope = math.fsum((x - xbar) * (y - ybar) for x, y in train) / denom
    intercept = ybar - slope * xbar
    return slope, intercept, median(ys)


def challenge(records, feature, target):
    groups = defaultdict(list)
    exclusions = Counter()
    for genus, cells in records.values():
        if genus is None:
            exclusions["ambiguous_genus"] += 1
        elif not eligible(cells[feature]):
            exclusions["feature_ineligible"] += 1
        elif not eligible(cells[target]):
            exclusions["target_ineligible"] += 1
        else:
            groups[genus].append((math.log1p(cells[feature][0]), math.log1p(cells[target][0])))
    points = {k: tuple(map(fmean, zip(*v))) for k, v in groups.items()}
    train_ids = sorted(g for g in points if fold(g) >= 2)
    holdout_ids = sorted(g for g in points if fold(g) < 2)
    train = [points[g] for g in train_ids]
    holdout = [points[g] for g in holdout_ids]
    result = {
        "input": feature,
        "measured_endpoint": target,
        "units": "log1p(mg per 100g edible portion)",
        "eligible_records": sum(map(len, groups.values())),
        "exclusions": dict(exclusions),
        "training_genus_groups": len(train),
        "holdout_genus_groups": len(holdout),
        "overlap_genus_groups": len(set(train_ids) & set(holdout_ids)),
        "split_sha256": digest(canonical([train_ids, holdout_ids])),
        "verdict": "INSUFFICIENT_INDEPENDENT_GROUPS",
    }
    if len(train) < MIN_GROUPS or len(holdout) < MIN_GROUPS:
        return result
    model = fit(train)
    if model is None:
        result["verdict"] = "UNIDENTIFIABLE_TRAINING_RELATIONSHIP"
        return result
    slope, intercept, baseline = model
    errors = [(abs(y - max(0.0, slope * x + intercept)), abs(y - baseline)) for x, y in holdout]
    candidate_mae = fmean(e[0] for e in errors)
    baseline_mae = fmean(e[1] for e in errors)
    # The sensitivity range asks how much the holdout estimate depends on any
    # one genus, not a distribution-free confidence interval or clinical CI.
    differences = [base - pred for pred, base in errors]
    sensitivity = [fmean(differences[:i] + differences[i + 1 :]) for i in range(len(differences))]
    gain = None if baseline_mae <= 1e-12 else 1 - candidate_mae / baseline_mae
    passed = gain is not None and gain >= MIN_RELATIVE_GAIN and min(sensitivity) > 0
    result.update(
        {
            "candidate_mae": round(candidate_mae, 8),
            "training_median_baseline_mae": round(baseline_mae, 8),
            "relative_mae_gain": None if gain is None else round(gain, 8),
            "holdout_leave_one_group_gain_range": [
                round(min(sensitivity), 8),
                round(max(sensitivity), 8),
            ],
            "verdict": "SUPPORTED_ON_HELD_OUT_COMPILATION" if passed else "NOT_SUPPORTED",
        }
    )
    return result


def readiness(report=None):
    """Fail closed for every real-world claim; no user-supplied approval flag."""
    return {
        "status": "BLOCKED_UNBOUND_BIOLOGICAL_ENDPOINT",
        "observational_benchmark": (
            "REPLAY_VERIFIED_COMPILED_MEASUREMENTS"
            if report is not None
            else "NO_REPLAY_VERIFIED_BENCHMARK"
        ),
        "benchmark_passed_endpoints": (
            sum(
                r["verdict"] == "SUPPORTED_ON_HELD_OUT_COMPILATION"
                for r in report["challenger"]["endpoints"]
            )
            if report is not None
            else 0
        ),
        "unmet_requirements": [
            "specified biological endpoint linked to the exact model",
            "measured endpoints from appropriate independent studies",
            "experimental controls, replication and uncertainty assessment",
            "qualified scientific and ethical review",
        ],
        "clinical_or_therapeutic_validation": "NOT_ESTABLISHED",
    }


def describe(raw):
    records = extract(raw)
    counts = {}
    for tag in sorted({tag for pair in PAIRS for tag in pair}):
        counts[tag] = dict(Counter(cell_status(c[tag]) for _, c in records.values()))
    return {
        "schema": SCHEMA,
        "processing_level": "compiled-food-composition-private",
        "scope": SCOPE,
        "source": SOURCE,
        "source_sha256": digest(raw),
        "source_provenance": "Operator-provided FAO/INFOODS WAFCT 2019 compilation; reported values not independently authenticated or remeasured.",
        "license_note": "Local-only authorized copy. No source rows or individual prediction values exported.",
        "eagle_eye": {
            "food_reference_records": len(records),
            "ambiguous_genus_records": sum(g is None for g, _ in records.values()),
            "coverage_by_field": counts,
        },
        "dream": {
            "candidate": "ordinary least squares on genus-average log1p measurements",
            "baseline": "training-only median, no predictor",
            "split": "fixed hash by genus: folds 0-1 holdout, 2-4 training",
            "minimum_groups_per_partition": MIN_GROUPS,
            "prespecified_pairs": [list(p) for p in PAIRS],
        },
        "challenger": {
            "endpoints": [challenge(records, *pair) for pair in PAIRS],
            "decision_rule": "at least 5% held-out MAE improvement and positive leave-one-genus gain across all exclusions",
            "uncertainty_scope": "Sensitivity range within one held-out compilation, not a confidence interval or causal/clinical finding.",
        },
        "readiness": {
            k: v
            for k, v in readiness().items()
            if k not in ("observational_benchmark", "benchmark_passed_endpoints")
        },
    }


def run(vault, raw):
    report = describe(raw)
    vault.put(raw)
    return vault.put(canonical(report))


def verify(vault, ref):
    payload = vault.get(ref)
    try:
        r = json.loads(payload)
        if r["schema"] != SCHEMA or payload != canonical(describe(vault.get(r["source_sha256"]))):
            raise IntegrityError("Preclinical benchmark report does not reproduce")
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise IntegrityError("Malformed preclinical benchmark") from exc
    return r


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, required=True)
    op = parser.add_mutually_exclusive_group(required=True)
    op.add_argument("--workbook", type=Path)
    op.add_argument("--verify")
    args = parser.parse_args(argv)
    vault = Vault(args.vault)
    if args.workbook:
        with args.workbook.open("rb") as stream:
            ref = run(vault, stream.read(MAX_BYTES + 1))
    else:
        ref = args.verify
    report = verify(vault, ref)
    print(
        json.dumps(
            {"report_sha256": ref, "report": report, "readiness": readiness(report)}, indent=2
        )
    )


if __name__ == "__main__":
    main()
