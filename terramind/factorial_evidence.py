"""Measured, benign factorial research with split discovery and challenge.

The registered reference is a grass photosynthesis experiment. No medicinal,
pathogen, chemical-toxicity, organism engineering or clinical optimization.
"""

from __future__ import annotations

import argparse
import io
import json
from collections import defaultdict
from fractions import Fraction
from itertools import combinations, product
from math import comb
from pathlib import Path

from .vault import IntegrityError, Vault, canonical, digest

SOURCE = {
    "dataset": "R datasets::CO2 — Carbon Dioxide Uptake in Grass Plants",
    "documentation": "https://stat.ethz.ch/R-manual/R-devel/library/datasets/html/zCO2.html",
    "source": "https://github.com/wch/r-source/blob/385987d9f0575e72473fd7013c5c28b0caaf072b/src/library/datasets/data/CO2.rda",
    "citation": "Potvin, Lechowicz and Tardif (1990), Ecology 71, 1389–1400, doi:10.2307/1938276",
    "license": "Distributed with base R; source retained locally under its distribution terms.",
    "original_sha256": "ed7a9018ffb3e9e0a1a90e700589ba35ab21b990705ff57e6c8c8e46d5ba2aa3",
    "canonical_measurements_sha256": "0799ca92aa746e982704f5fefe7a9bf342f516a562e24c27359b91fb7fd069b2",
}
PROPOSAL = "terramind.reference-factorial-proposal.v1"
# Existing proposal bytes remain valid. Report v1 is replay-only; new
# challenges use v2 to distinguish unattainable thresholds from a null result.
REPORT_V1 = "terramind.reference-factorial-report.v1"
REPORT = "terramind.reference-factorial-report.v2"
MODEL = "plant.reference-uptake-factorial.v1"
SCOPE = (
    "Observed grass carbon dioxide uptake under two environmental factors; "
    "Quebec discovery and Mississippi cross-population holdout from one published "
    "experiment, not independently conducted studies. No therapy or pathogen inference."
)
CONCENTRATIONS = (95, 175, 250, 350, 500, 675, 1000)
BASE = CONCENTRATIONS[0]
ALPHA = Fraction(1, 20)
ARM_NAMES = ("control", "A_only", "B_only", "combined")
DISCOVERY = "Quebec"
HOLDOUT = "Mississippi"
TREATMENTS = ("nonchilled", "chilled")
EXPECTED_PLANTS = {
    f"{prefix}{c}{i}": (population, treatment)
    for prefix, population in (("Q", DISCOVERY), ("M", HOLDOUT))
    for c, treatment in (("n", "nonchilled"), ("c", "chilled"))
    for i in (1, 2, 3)
}
MAX_SIZE = 128 * 1024


def decode(raw):
    """Optional acquisition decoder; only the pinned R source can be decoded."""
    if digest(raw) != SOURCE["original_sha256"]:
        raise IntegrityError("Only the pinned benign R datasets::CO2 source is registered")
    try:
        import rdata
    except ImportError as exc:
        raise IntegrityError(
            "Install the optional requirements-factorial.txt to decode R data"
        ) from exc
    converted = rdata.read_rda(io.BytesIO(raw))
    if set(converted) != {"CO2"}:
        raise IntegrityError("Unexpected R dataset")
    frame = converted["CO2"]
    if tuple(frame.columns) != ("Plant", "Type", "Treatment", "conc", "uptake"):
        raise IntegrityError("Unexpected source columns")
    records = []
    for plant, population, chilling, concentration, uptake in frame.itertuples(
        index=False, name=None
    ):
        tenths = Fraction(str(uptake)) * 10
        if tenths.denominator != 1 or concentration != int(concentration):
            raise IntegrityError("Unexpected measurement precision")
        records.append(
            {
                "plant": str(plant),
                "population": str(population),
                "chilling": str(chilling),
                "concentration": int(concentration),
                "uptake_tenths": int(tenths),
            }
        )
    result = canonical(sorted(records, key=lambda r: (r["plant"], r["concentration"])))
    if digest(result) != SOURCE["canonical_measurements_sha256"]:
        raise IntegrityError("Source decoding differs from pinned canonical measurements")
    return result


def parse(records):
    """Generic structural tests for this registered repeated-measure design."""
    if not isinstance(records, list) or len(records) != 84:
        raise IntegrityError("Complete observed factorial grid is required")
    units = {}
    for r in records:
        if (
            not isinstance(r, dict)
            or set(r) != {"plant", "population", "chilling", "concentration", "uptake_tenths"}
            or not isinstance(r["plant"], str)
            or EXPECTED_PLANTS.get(r["plant"]) != (r["population"], r["chilling"])
            or type(r["concentration"]) is not int
            or r["concentration"] not in CONCENTRATIONS
            or type(r["uptake_tenths"]) is not int
            or not 0 <= r["uptake_tenths"] <= 10000
        ):
            raise IntegrityError("Unexpected reference observation")
        u = units.setdefault(r["plant"], {})
        if r["concentration"] in u:
            raise IntegrityError("Duplicate reading in plant")
        u[r["concentration"]] = r["uptake_tenths"]
    if set(units) != set(EXPECTED_PLANTS) or any(
        set(u) != set(CONCENTRATIONS) for u in units.values()
    ):
        raise IntegrityError("Missing observed control or combined arm")
    return units


def source_units(raw, measurements):
    if (
        digest(raw) != SOURCE["original_sha256"]
        or digest(measurements) != SOURCE["canonical_measurements_sha256"]
    ):
        raise IntegrityError("Unregistered source or altered measurements")
    try:
        return parse(json.loads(measurements))
    except (TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
        raise IntegrityError("Invalid reference dataset") from exc


def mean(values):
    if not values:
        raise IntegrityError("Missing control arm")
    return Fraction(sum(values), len(values))


def directional_p(chilled, nonchilled, direction):
    """Conditional exact label-permutation test on independent plants, not readings."""
    if direction == 0:
        return Fraction(1)
    joined = tuple(chilled) + tuple(nonchilled)
    n = len(chilled)
    observed = direction * (mean(chilled) - mean(nonchilled))
    extreme, total = 0, 0
    for chosen in combinations(range(len(joined)), n):
        chosen_set = set(chosen)
        diff = mean([joined[i] for i in chosen]) - mean(
            [x for i, x in enumerate(joined) if i not in chosen_set]
        )
        total += 1
        extreme += int(direction * diff >= observed)
    return Fraction(extreme, total)


def permutation_resolution(n_chilled, n_nonchilled, comparisons):
    """Best possible p-value resolution, not a power estimate.

    The observed labeling is included among the exact permutations, so at
    least one assignment must be equally or more extreme. Ties can only make
    the attainable p-value larger. Neither effect magnitudes nor holdout
    outcomes enter this design diagnostic.
    """
    if not all(type(n) is int and n > 0 for n in (n_chilled, n_nonchilled, comparisons)):
        raise IntegrityError("Positive independent group and comparison counts required")
    assignments = comb(n_chilled + n_nonchilled, n_chilled)
    raw_floor = Fraction(1, assignments)
    adjusted_floor = min(Fraction(1), raw_floor * comparisons)
    return {
        "label_assignments": assignments,
        "family_comparisons": comparisons,
        "minimum_theoretical_conditional_p_exact": str(raw_floor),
        "minimum_theoretical_bonferroni_p_exact": str(adjusted_floor),
        "alpha_exact": str(ALPHA),
        "threshold_attainable_by_resolution": adjusted_floor <= ALPHA,
        "scope": (
            "Lower bound under exact directional label permutations, not a power "
            "estimate or evidence that the null is true; ties can increase the minimum."
        ),
    }


def uncertainty(chilled, nonchilled):
    """Descriptive exact enumerated plant bootstrap, plus leave-one-unit-out range."""
    resampled = sorted(
        mean(a) - mean(b)
        for a in product(chilled, repeat=len(chilled))
        for b in product(nonchilled, repeat=len(nonchilled))
    )
    n = len(resampled)
    lo, hi = resampled[(n - 1) // 40], resampled[((n - 1) * 39 + 39) // 40]
    loo = [mean(chilled[:i] + chilled[i + 1 :]) - mean(nonchilled) for i in range(len(chilled))] + [
        mean(chilled) - mean(nonchilled[:i] + nonchilled[i + 1 :]) for i in range(len(nonchilled))
    ]
    return (lo, hi), (min(loo), max(loo)), n


def observed_arms(units, population, contrast):
    """Reconstruct all four means and unit-level paired contrasts without imputation."""
    if population not in (DISCOVERY, HOLDOUT) or contrast not in CONCENTRATIONS[1:]:
        raise IntegrityError("Unknown reference contrast")
    grouped = defaultdict(list)
    for plant, (origin, chilling) in sorted(EXPECTED_PLANTS.items()):
        if origin != population:
            continue
        if plant not in units or BASE not in units[plant] or contrast not in units[plant]:
            raise IntegrityError("Missing observed control or combined arm")
        grouped[chilling].append((units[plant][BASE], units[plant][contrast]))
    a, b = (grouped[t] for t in TREATMENTS)
    if len(a) != 3 or len(b) != 3:
        raise IntegrityError("Missing factorial arm replicates")
    arm_means = [mean([x[i] for x in group]) for group in (a, b) for i in (0, 1)]
    # Nonchilled/low, nonchilled/high, chilled/low, chilled/high.
    control, a_only, b_only, combined = arm_means
    da, db = ([high - low for low, high in group] for group in (a, b))
    contrast_a = mean(db) - mean(da)
    contrast_b = combined - (a_only + b_only - control)
    if contrast_a != contrast_b:
        raise IntegrityError("Paired contrast and independent four-mean arithmetic disagree")
    return dict(zip(ARM_NAMES, arm_means)), da, db, contrast_a


def number(value):
    # Metrics remain exact until presentation; values are reported in original uptake units.
    return round(float(value / 10), 8)


def discover(units):
    hypotheses = []
    for contrast in CONCENTRATIONS[1:]:
        _, _, _, interaction = observed_arms(units, DISCOVERY, contrast)
        direction = int(interaction > 0) - int(interaction < 0)
        h = {
            "baseline_concentration": BASE,
            "comparison_concentration": contrast,
            "direction": direction,
            "training_interaction_tenths_exact": str(interaction),
        }
        h["id"] = digest(canonical(h))
        hypotheses.append(h)
    return {
        "schema": PROPOSAL,
        "model": MODEL,
        "scope": SCOPE,
        "source": SOURCE,
        "discovery_population": DISCOVERY,
        "holdout_population": HOLDOUT,
        "endpoint": "measured CO2 uptake, micromol per square metre per second",
        "factor_A": "observed concentration contrast",
        "factor_B": "observed chilling context",
        "independent_unit": "plant; paired readings within plant",
        "alpha": str(ALPHA),
        "correction": "Bonferroni over all six generated contrasts",
        "minimum_decision": "same direction, positive leave-one-plant sensitivity, improvement over additive baseline, adjusted p <= alpha",
        "hypotheses": hypotheses,
    }


def evaluate(units, proposal, *, report_schema=REPORT):
    if report_schema not in (REPORT_V1, REPORT):
        raise IntegrityError("Unknown factorial report version")
    if canonical(proposal) != canonical(discover(units)):
        raise IntegrityError("DREAM proposal does not reproduce from discovery only")
    results = []
    for h in proposal["hypotheses"]:
        arms, nonchilled, chilled, measured = observed_arms(
            units, HOLDOUT, h["comparison_concentration"]
        )
        resolution = (
            permutation_resolution(len(chilled), len(nonchilled), len(proposal["hypotheses"]))
            if report_schema == REPORT
            else None
        )
        direction = h["direction"]
        train_effect = Fraction(h["training_interaction_tenths_exact"])
        base = arms["A_only"] + arms["B_only"] - arms["control"]
        candidate = base + train_effect
        base_error = abs(arms["combined"] - base)
        candidate_error = abs(arms["combined"] - candidate)
        boot, loo, n_boot = uncertainty(chilled, nonchilled)
        raw_p = directional_p(chilled, nonchilled, direction)
        adjusted_p = min(Fraction(1), raw_p * len(proposal["hypotheses"]))
        tests = {
            "direction_replicates": direction * measured > 0,
            "leave_one_plant_direction_stable": all(direction * x > 0 for x in loo),
            "beats_no_interaction_baseline": candidate_error < base_error,
            "passes_multiplicity_threshold": adjusted_p <= ALPHA,
        }
        status = "SUPPORTED_WITHIN_REFERENCE_EXPERIMENT" if all(tests.values()) else "NOT_SUPPORTED"
        if resolution is not None and not resolution["threshold_attainable_by_resolution"]:
            status = "INSUFFICIENT_DESIGN_RESOLUTION"
        result = {
            "hypothesis": h["id"],
            "comparison_concentration": h["comparison_concentration"],
            "verdict": status,
            "checks": tests,
            "independent_plants_per_chilling_group": [len(nonchilled), len(chilled)],
            "observed_four_arm_means": {k: number(v) for k, v in arms.items()},
            "discovery_interaction": number(train_effect),
            "holdout_interaction": number(measured),
            "no_interaction_prediction_absolute_error": number(base_error),
            "frozen_discovery_interaction_prediction_absolute_error": number(candidate_error),
            "descriptive_plant_bootstrap_percentile_range": [number(v) for v in boot],
            "bootstrap_resamples": n_boot,
            "leave_one_plant_range": [number(v) for v in loo],
            "conditional_permutation_p": float(raw_p),
            "bonferroni_adjusted_p": float(adjusted_p),
        }
        if resolution is not None:
            result["permutation_resolution"] = resolution
        results.append(result)
    return results


def summarize(results, *, report_schema=REPORT):
    if report_schema not in (REPORT_V1, REPORT):
        raise IntegrityError("Unknown factorial report version")
    summary = {
        "assessed": len(results),
        "supported_in_scope": sum(
            r["verdict"] == "SUPPORTED_WITHIN_REFERENCE_EXPERIMENT" for r in results
        ),
        "multiple_testing": "Bonferroni",
        "readiness": "BLOCKED_UNBOUND_BIOLOGICAL_ENDPOINT",
        "clinical_or_therapeutic_validation": "NOT_ESTABLISHED",
    }
    if report_schema == REPORT:
        summary["insufficient_design_resolution"] = sum(
            r["verdict"] == "INSUFFICIENT_DESIGN_RESOLUTION" for r in results
        )
        summary["not_supported"] = sum(r["verdict"] == "NOT_SUPPORTED" for r in results)
    return summary


def propose(vault, raw, measurements=None):
    if measurements is None:
        measurements = decode(raw)
    units = source_units(raw, measurements)
    vault.put(raw)
    vault.put(measurements)
    return vault.put(canonical(discover(units)))


def load_proposal(vault, reference):
    try:
        data = vault.get(reference)
        p = json.loads(data)
        units = source_units(
            vault.get(SOURCE["original_sha256"]), vault.get(SOURCE["canonical_measurements_sha256"])
        )
        if data != canonical(discover(units)):
            raise IntegrityError("Factorial proposal not reproducible")
    except (TypeError, KeyError, ValueError) as exc:
        raise IntegrityError("Invalid factorial proposal or source") from exc
    return units, p


def make_report(vault, reference, *, report_schema=REPORT):
    units, p = load_proposal(vault, reference)
    results = evaluate(units, p, report_schema=report_schema)
    return {
        "schema": report_schema,
        "model": MODEL,
        "scope": SCOPE,
        "source": SOURCE,
        "proposal": reference,
        "observations": 84,
        "independent_plants": 12,
        "discovery_plants": 6,
        "holdout_plants": 6,
        "uncertainty_scope": (
            "Bootstrap range is descriptive for tiny plant groups, not a calibrated "
            "confidence interval. Conditional permutation assumes exchangeable plant labels; "
            "randomization not established here. Holdout is part of same experiment."
        ),
        "challenger": results,
        "summary": summarize(results, report_schema=report_schema),
    }


def challenge(vault, reference):
    return vault.put(canonical(make_report(vault, reference)))


def verify(vault, reference):
    try:
        payload = vault.get(reference)
        result = json.loads(payload)
        if result["schema"] not in (REPORT_V1, REPORT) or payload != canonical(
            make_report(vault, result["proposal"], report_schema=result["schema"])
        ):
            raise IntegrityError("Factorial report does not reproduce")
    except (TypeError, KeyError, ValueError) as exc:
        raise IntegrityError("Invalid factorial report") from exc
    return result


def read_bounded(path):
    with path.open("rb") as stream:
        data = stream.read(MAX_SIZE + 1)
    if len(data) > MAX_SIZE:
        raise IntegrityError("Source byte budget exceeded")
    return data


def run_reference(vault, source_path, measurements_path=None):
    """Bounded DREAM -> CHALLENGER runner shared by both native entry points."""
    reference = propose(
        vault,
        read_bounded(source_path),
        read_bounded(measurements_path) if measurements_path else None,
    )
    receipt = challenge(vault, reference)
    return {"report_sha256": receipt, "report": verify(vault, receipt)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, required=True)
    op = parser.add_mutually_exclusive_group(required=True)
    op.add_argument(
        "--rda", type=Path, help="Decode the pinned official R source, then both stages"
    )
    op.add_argument(
        "--discover", type=Path, help="Decode source and freeze discovery proposal only"
    )
    op.add_argument("--challenge", help="Challenge a saved source-bound proposal")
    op.add_argument("--verify", help="Replay an existing report by hash")
    parser.add_argument(
        "--measurements",
        type=Path,
        help="Optional pinned canonical decoded table, avoiding R decoder dependency",
    )
    args = parser.parse_args(argv)
    if args.measurements and not (args.rda or args.discover):
        parser.error("--measurements requires --rda or --discover")
    vault = Vault(args.vault)
    if args.rda:
        print(json.dumps(run_reference(vault, args.rda, args.measurements), indent=2))
        return
    if args.discover:
        reference = propose(
            vault,
            read_bounded(args.rda or args.discover),
            read_bounded(args.measurements) if args.measurements else None,
        )
        print(
            json.dumps(
                {"proposal_sha256": reference, "proposal": load_proposal(vault, reference)[1]},
                indent=2,
            )
        )
        return
    elif args.challenge:
        report = challenge(vault, args.challenge)
    else:
        report = args.verify
    print(json.dumps({"report_sha256": report, "report": verify(vault, report)}, indent=2))


if __name__ == "__main__":
    main()
