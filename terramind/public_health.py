"""Retrospective observational HIV treatment-access research (no clinical inference)."""

from __future__ import annotations

import argparse
from collections import defaultdict
from fractions import Fraction
import json
import math
from pathlib import Path
import random
import re
from statistics import fmean, median

from .vault import Vault, IntegrityError, canonical, digest

SCHEMA = "terramind.public-health-coverage.v1"
INDICATOR = "SH.HIV.ARTC.ZS"
SOURCE = "https://data.worldbank.org/indicator/SH.HIV.ARTC.ZS"
COUNTRIES = "https://api.worldbank.org/v2/country?format=json&per_page=400"
LICENSE = "World Bank/UNAIDS estimates, CC BY 4.0"
MAX_BYTES = 8 * 1024 * 1024
MODELS = ("persistence", "four_year_trend", "median_annual_trend")
SCOPE = (
    "Country/economy aggregate retrospective estimates; no patient data, causal inference, "
    "clinical efficacy, disease biology, or therapeutic claims. Revised historical estimates "
    "are not prospective forecasts. Complete-case coverage and equal economy weighting may bias results."
)


def unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise IntegrityError("Duplicate JSON field")
        result[name] = value
    return result


def records(raw, cap):
    if not 0 < len(raw) <= MAX_BYTES:
        raise IntegrityError("Source byte budget exceeded")
    try:
        payload = json.loads(raw, object_pairs_hook=unique_object)
        meta, items = payload
        if (
            not isinstance(meta, dict)
            or not isinstance(items, list)
            or int(meta["pages"]) != 1
            or len(items) != int(meta["total"])
            or len(items) > cap
            or not all(isinstance(x, dict) for x in items)
        ):
            raise ValueError
    except (ValueError, TypeError, KeyError) as exc:
        raise IntegrityError("Malformed or incomplete World Bank response") from exc
    return meta, items


def parse(coverage_raw, country_raw):
    _, countries = records(country_raw, 400)
    meta, coverage = records(coverage_raw, 50000)
    economies, seen, aggregate_ids = {}, set(), set()
    for row in countries:
        try:
            code, region = row["id"], row["region"]["value"]
            if not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9]{3}", code):
                raise ValueError
            if code in seen or not isinstance(region, str) or not region.strip():
                raise ValueError
            seen.add(code)
            if region.strip() != "Aggregates":
                economies[code] = region.strip()
            else:
                aggregate_ids.add(row["iso2Code"])
        except (TypeError, KeyError, ValueError) as exc:
            raise IntegrityError("Invalid or duplicate economy metadata") from exc
    values, keys = {}, set()
    for row in coverage:
        try:
            if row["indicator"]["id"] != INDICATOR:
                raise ValueError
            code, date, value = row["countryiso3code"], row["date"], row["value"]
            if not isinstance(date, str) or not re.fullmatch(r"[0-9]{4}", date):
                raise ValueError
            year = int(date)
            if code == "" and row["country"]["id"] in aggregate_ids:
                code = "aggregate:" + row["country"]["id"]
            elif code not in seen:
                raise ValueError
            if not 1900 <= year <= 2100 or (code, year) in keys:
                raise ValueError
            keys.add((code, year))
            if value is None:
                continue
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100:
                raise ValueError
            if code in economies:
                values[code, year] = Fraction(str(value))
        except (TypeError, KeyError, ValueError, OverflowError) as exc:
            raise IntegrityError("Invalid or duplicate coverage estimate") from exc
    return economies, values, meta.get("lastupdated")


def clip(value):
    return min(100, max(0, value))


def prediction(history, horizon, method, exact):
    # Challenger evaluates the algebraically equivalent formulation independently.
    if exact:
        current = history[-1]
        if method == "persistence":
            return current
        if method == "four_year_trend":
            return clip(current + (current - history[0]) * Fraction(horizon, 4))
        return clip(current + horizon * median([b - a for a, b in zip(history, history[1:])]))
    xs = list(map(float, history))
    if method == "persistence":
        return xs[-1]
    if method == "four_year_trend":
        return clip((1 + horizon / 4) * xs[-1] - horizon / 4 * xs[0])
    changes = sorted(xs[i] - xs[i - 1] for i in range(1, 5))
    return clip(xs[-1] + horizon * (changes[1] + changes[2]) / 2)


def freeze(values, economies, base):
    # This routine reads only years <= base; eligibility is independent of outcomes.
    rows = {}
    for code in sorted(economies):
        if not all((code, year) in values for year in range(base - 4, base + 1)):
            continue
        history = [values[code, year] for year in range(base - 4, base + 1)]
        for method in MODELS:
            for horizon in (1, 2):
                p = prediction(history, horizon, method, True)
                q = prediction(history, horizon, method, False)
                if abs(float(p) - q) > 1e-10:
                    raise IntegrityError("Independent forecast computations disagree")
                rows[code, base + horizon, method] = p
    return rows


def score(frozen, values, method):
    grouped = defaultdict(list)
    for (code, year, model), target in frozen.items():
        if model == method and (code, year) in values:
            grouped[code].append(abs(target - values[code, year]))
    complete = {code: sum(err) / 2 for code, err in grouped.items() if len(err) == 2}
    if len(complete) < 10:
        raise IntegrityError("Insufficient complete held-out economies")
    if (
        abs(float(sum(complete.values()) / len(complete)) - fmean(map(float, complete.values())))
        > 1e-10
    ):
        raise IntegrityError("Independent score calculations disagree")
    return complete


def bootstrap(deltas):
    # Paired economy-block resampling, a descriptive sensitivity interval only.
    rng = random.Random(48119)
    samples = sorted(fmean(rng.choices(deltas, k=len(deltas))) for _ in range(1000))
    return [round(samples[25], 8), round(samples[974], 8)]


def fmt(x):
    return round(float(x), 8)


def describe(coverage_raw, country_raw):
    economies, values, updated = parse(coverage_raw, country_raw)
    # Fixed protocol: DREAM selects on 2020-21, not the later 2024-25 endpoint.
    selection = freeze(values, economies, 2019)
    scores = {m: score(selection, values, m) for m in MODELS}
    chosen = min(MODELS, key=lambda m: (sum(scores[m].values()) / len(scores[m]), MODELS.index(m)))
    # All candidate predictions are frozen before reading outcomes; the selected
    # model is not changed if it fails on the final held-out observations.
    frozen = freeze(values, economies, 2023)
    frozen_payload = [
        [code, year, model, str(v)] for (code, year, model), v in sorted(frozen.items())
    ]
    candidate = score(frozen, values, chosen)
    baseline = score(frozen, values, "persistence")
    if candidate.keys() != baseline.keys():
        raise IntegrityError("Mismatched comparison cohort")
    deltas = [float(candidate[k] - baseline[k]) for k in sorted(candidate)]
    interval = bootstrap(deltas)
    regions = defaultdict(list)
    for k in candidate:
        regions[economies[k]].append(candidate[k] - baseline[k])
    latest = [float(v) for (k, year), v in values.items() if year == 2025]
    if not latest:
        raise IntegrityError("No 2025 coverage estimates")
    pred_cohort = {k for k, _, _ in frozen}
    return {
        "schema": SCHEMA,
        "scope": SCOPE,
        "sources": {
            "coverage": SOURCE,
            "country_metadata": COUNTRIES,
            "source_sha256": digest(coverage_raw),
            "metadata_sha256": digest(country_raw),
            "updated": updated,
            "license": LICENSE,
        },
        "eagle_eye": {
            "total_economies": len(economies),
            "reporting_2025": len(latest),
            "missing_2025": len(economies) - len(latest),
            "under_50_percent_coverage": sum(v < 50 for v in latest),
            "median_estimated_coverage": median(latest),
            "forecast_eligible_economies": len(pred_cohort),
            "missing_holdout_economies": len(pred_cohort) - len(candidate),
            "region_deltas_pp": {
                k: {"n": len(v), "mean_candidate_minus_baseline": fmt(sum(v) / len(v))}
                for k, v in sorted(regions.items())
            },
        },
        "dream": {
            "selected": chosen,
            "selection_years": [2020, 2021],
            "selection_economies": len(scores[chosen]),
            "selection_mae_pp": {m: fmt(sum(v.values()) / len(v)) for m, v in scores.items()},
            "frozen_predictions_sha256": digest(canonical(frozen_payload)),
        },
        "challenger": {
            "holdout_years": [2024, 2025],
            "test_economies": len(candidate),
            "test_observations": len(candidate) * 2,
            "candidate_mae_pp": fmt(sum(candidate.values()) / len(candidate)),
            "baseline_mae_pp": fmt(sum(baseline.values()) / len(baseline)),
            "paired_economy_delta_interval_pp": interval,
            "uncertainty": "Empirical 95% paired economy-block bootstrap sensitivity interval; not population or clinical uncertainty.",
            "worse_economies": sum(x > 0 for x in deltas),
            "verdict": "OBSERVATIONAL_MODEL_SUPPORTED"
            if chosen != "persistence" and interval[1] < 0
            else "NOT_SUPPORTED",
            "human_therapy_status": "NOT_EVALUATED",
        },
    }


def run(vault, coverage, countries):
    report = describe(coverage, countries)
    vault.put(coverage)
    vault.put(countries)
    return vault.put(canonical(report))


def verify(vault, ref):
    payload = vault.get(ref)
    try:
        r = json.loads(payload)
        if r["schema"] != SCHEMA or payload != canonical(
            describe(
                vault.get(r["sources"]["source_sha256"]),
                vault.get(r["sources"]["metadata_sha256"]),
            )
        ):
            raise IntegrityError("Coverage report does not reproduce")
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise IntegrityError("Malformed coverage report") from exc
    return r


def read_bounded(path):
    with path.open("rb") as stream:
        return stream.read(MAX_BYTES + 1)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--coverage", type=Path)
    mode.add_argument("--verify")
    parser.add_argument("--countries", type=Path)
    args = parser.parse_args(argv)
    v = Vault(args.vault)
    if args.coverage:
        if args.countries is None:
            parser.error("--countries is required with --coverage")
        ref = run(v, read_bounded(args.coverage), read_bounded(args.countries))
    else:
        if args.countries is not None:
            parser.error("--countries cannot be used with --verify")
        ref = args.verify
    print(json.dumps({"report_sha256": ref, "report": verify(v, ref)}, indent=2))


if __name__ == "__main__":
    main()
