"""Virtual preclinical reference-cohort verification.

A dimensionless conserved-marker experiment with paired zero-marker controls.
The labels designate *separate research contexts*, not species physiology.
No drug, toxin, dose, organ target, disease endpoint, or treatment optimization
is accepted. Clinical and biological validation require external evidence.
"""

from __future__ import annotations

import math
from copy import deepcopy

from .invention import keys, require
from .physics_world import check
from .vault import canonical, digest
from .worlds import definition, number

MODEL = "biology.virtual-preclinical-reference.v1"
DOMAIN = "VIRTUAL_PRECLINICAL"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
GENERATOR = "dream.preclinical-reference-cohort.v1"
VALIDATOR = "challenger.preclinical-rk4-closed-form.v1"
SCOPE = (
    "Dimensionless inert-marker reference cohorts in distinct animal-study and "
    "human-study contexts. Not a calibrated organism, clinical trial, drug/dose, "
    "organ toxicity, disease outcome, therapeutic effect or safety prediction."
)
PROFILES = {
    # Synthetic stress scenarios, not biological conversion or physiology.
    "ANIMAL_REFERENCE": (
        (0.8, 1.15, 1.0),
        (0.9, 0.8, 1.1),
        (1.0, 1.0, 1.0),
        (1.1, 1.2, 0.9),
        (1.2, 0.9, 1.15),
    ),
    "HUMAN_REFERENCE": (
        (0.85, 0.9, 1.15),
        (0.95, 1.15, 0.95),
        (1.0, 1.0, 1.0),
        (1.05, 0.85, 1.1),
        (1.15, 1.1, 0.85),
    ),
}
CLAIMS = ("reference_agreement", "no_peripheral_marker", "complete_clearance")
UNCERTAINTY_SCOPE = (
    "Fixed scenario envelope, not a biological population estimate or confidence interval"
)
EVIDENCE_REQUIREMENTS = (
    "Defined intended use",
    "Benign measured reference-marker data for the specific species",
    "Independent measured validation and uncertainty assessment",
    "Qualified scientific and ethical review",
)

PROTOCOL = {
    "steps": [128, 256, 512],
    "sample_intervals": 32,
    "reference_tolerance": 1e-6,
    "mass_tolerance": 1e-10,
    "claim_tolerance": 1e-8,
    "units": "dimensionless",
    "arms": ["ZERO_MARKER_CONTROL", "NORMALIZED_INERT_MARKER"],
}
# No real dose/subject data can be inserted through the typed world schema.
BASE_CASES = (
    (0.35, 0.6, 0.25, 3.0),
    (0.75, 0.4, 0.5, 2.0),
    (0.2, 1.0, 0.15, 4.0),
)


def validate(w):
    p, protocol, claim = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(p, "profile transfer return_rate clearance duration")
        and isinstance(p["profile"], str)
        and p["profile"] in PROFILES
        and all(number(p[k], 0.05, 1.5) for k in ("transfer", "return_rate", "clearance"))
        and number(p["duration"], 0.5, 5.0)
        and protocol == PROTOCOL
        and keys(claim, "kind")
        and claim["kind"] in CLAIMS,
        "Invalid virtual preclinical reference definition; only normalized marker scenarios",
    )


def validate_report(report, world=None):
    m = report["metrics"]
    require(
        keys(
            m,
            "profile virtual_members_per_arm real_subjects reference_errors max_mass_error max_bound_error control_error terminal_peripheral_envelope terminal_removed_envelope uncertainty_scope external_validation scientist_review evidence_requirements",
        )
        and isinstance(m["profile"], str)
        and m["profile"] in PROFILES
        and type(m["real_subjects"]) is int
        and m["real_subjects"] == 0
        and type(m["virtual_members_per_arm"]) is int
        and m["virtual_members_per_arm"] == len(PROFILES[m["profile"]])
        and m["external_validation"] == "NOT_VALIDATED_FOR_EITHER_SPECIES"
        and m["scientist_review"] == "REQUIRED_BEFORE_ANY_REAL_WORLD_INTERPRETATION"
        and m["uncertainty_scope"] == UNCERTAINTY_SCOPE
        and m["evidence_requirements"] == list(EVIDENCE_REQUIREMENTS)
        and isinstance(m["reference_errors"], list)
        and len(m["reference_errors"]) == len(PROTOCOL["steps"])
        and all(number(v, 0, 1000) for v in m["reference_errors"])
        and all(
            number(m[k], 0, 1000) for k in ("max_mass_error", "max_bound_error", "control_error")
        )
        and all(
            isinstance(m[k], list)
            and len(m[k]) == 2
            and all(number(v, -1000, 1000) for v in m[k])
            and m[k][0] <= m[k][1]
            for k in ("terminal_peripheral_envelope", "terminal_removed_envelope")
        )
        and report["scope"] == SCOPE
        and report["trace"]["count"]
        == m["virtual_members_per_arm"] * 2 * (PROTOCOL["sample_intervals"] + 1)
        and (world is None or m["profile"] == world["parameters"]["profile"]),
        "Preclinical model cannot represent a real-subject or clinical validation report",
    )


def generate(seed, ts):
    items = []
    for profile in PROFILES:
        for a, b, c, duration in BASE_CASES:
            p = {
                "profile": profile,
                "transfer": a,
                "return_rate": b,
                "clearance": c,
                "duration": duration,
            }
            items.append((p, "reference_agreement"))
        p = {
            "profile": profile,
            "transfer": BASE_CASES[0][0],
            "return_rate": BASE_CASES[0][1],
            "clearance": BASE_CASES[0][2],
            "duration": BASE_CASES[0][3],
        }
        items.extend((p, claim) for claim in CLAIMS[1:])
    # Deterministic ordering changes; not falsely counted as new subject data.
    for p, claim in sorted(items, key=lambda x: digest(canonical([seed, *x]))):
        yield definition(MODEL, deepcopy(p), deepcopy(PROTOCOL), {"kind": claim}, ts, seed)


def derivative(state, a, b, c):
    central, peripheral, _ = state
    onward, returning, removed = a * central, b * peripheral, c * central
    return (-onward + returning - removed, onward - returning, removed)


def rk4(state, h, a, b, c):
    k1 = derivative(state, a, b, c)
    k2 = derivative(tuple(x + h * y / 2 for x, y in zip(state, k1)), a, b, c)
    k3 = derivative(tuple(x + h * y / 2 for x, y in zip(state, k2)), a, b, c)
    k4 = derivative(tuple(x + h * y for x, y in zip(state, k3)), a, b, c)
    return tuple(
        x + h * (u + 2 * v + 2 * w + z) / 6 for x, u, v, w, z in zip(state, k1, k2, k3, k4)
    )


def exact(t, a, b, c, marker):
    """Independent analytic solution, not the numerical update rule."""
    if marker == 0:
        return (0.0, 0.0, 0.0)
    total = a + b + c
    # Stable form of the discriminant and negative smaller eigenvalue.
    spread = math.sqrt((a + b - c) ** 2 + 4 * a * c)
    fast = -(total + spread) / 2
    slow = b * c / fast
    k = (-(a + c) - fast) / (slow - fast)
    j = 1 - k
    s, f = math.exp(slow * t), math.exp(fast * t)
    central = marker * (k * s + j * f)
    dc = marker * (k * slow * s + j * fast * f)
    peripheral = (dc + (a + c) * central) / b
    return (central, peripheral, marker - central - peripheral)


def measure(w):
    p = w["parameters"]
    rows = []
    errors = []
    conservation, bounds, control_error, monotonic = 0.0, 0.0, 0.0, True
    terminals = []
    for steps in PROTOCOL["steps"]:
        max_error = 0.0
        h = p["duration"] / steps
        for member, factors in enumerate(PROFILES[p["profile"]]):
            a, b, c = (
                p["transfer"] * factors[0],
                p["return_rate"] * factors[1],
                p["clearance"] * factors[2],
            )
            for arm, marker in (("ZERO_MARKER_CONTROL", 0.0), ("NORMALIZED_INERT_MARKER", 1.0)):
                state = (marker, 0.0, 0.0)
                previous_eliminated = 0.0
                for i in range(steps + 1):
                    if not all(math.isfinite(v) for v in state):
                        raise ValueError("Non-finite normalized reference state")
                    ref = exact(i * h, a, b, c, marker)
                    max_error = max(max_error, max(abs(x - y) for x, y in zip(state, ref)))
                    conservation = max(conservation, abs(math.fsum(state) - marker))
                    bounds = max(bounds, max(0.0, -min(state), max(state) - marker))
                    monotonic = monotonic and state[2] + 1e-12 >= previous_eliminated
                    previous_eliminated = state[2]
                    if marker == 0:
                        control_error = max(control_error, max(abs(x) for x in state))
                    if (
                        steps == PROTOCOL["steps"][-1]
                        and i % (steps // PROTOCOL["sample_intervals"]) == 0
                    ):
                        rows.append(
                            {
                                "profile": p["profile"],
                                "member": member,
                                "arm": arm,
                                "time_normalized": i * h,
                                "marker_fractions": list(state),
                                "independent_reference": list(ref),
                                "evidence_kind": EVIDENCE_KIND,
                            }
                        )
                    if i < steps:
                        state = rk4(state, h, a, b, c)
                if steps == PROTOCOL["steps"][-1] and marker:
                    terminals.append(state)
        errors.append(max_error)
    return {
        "errors": errors,
        "conservation": conservation,
        "bounds": bounds,
        "control_error": control_error,
        "monotonic": monotonic,
        "terminals": terminals,
    }, rows


def challenge(w):
    validate(w)
    m, rows = measure(w)
    terms = m["terminals"]
    peripheral = [p[1] for p in terms]
    cleared = [p[2] for p in terms]
    checks = [
        (
            "unit_mass_balance",
            m["conservation"] <= PROTOCOL["mass_tolerance"],
            "Marker inventory is conserved.",
        ),
        (
            "nonnegative_normalized_fractions",
            m["bounds"] <= PROTOCOL["mass_tolerance"],
            "All compartments preserve bounded fractions.",
        ),
        (
            "zero_marker_controls",
            m["control_error"] == 0.0,
            "Matched zero-marker controls remain zero.",
        ),
        (
            "monotone_removed_marker",
            m["monotonic"],
            "Removed marker does not return in the declared model.",
        ),
        (
            "independent_analytic_reference",
            m["errors"][-1] <= PROTOCOL["reference_tolerance"],
            "Independent analytic result agrees with refined numerical solver.",
        ),
        (
            "step_refinement",
            all(b <= max(0.4 * a, 1e-12) for a, b in zip(m["errors"], m["errors"][1:])),
            "Refinement converges without changing the claim.",
        ),
        (
            "cohort_complete",
            len(terms) == len(PROFILES[w["parameters"]["profile"]])
            and len(rows) == len(terms) * 2 * (PROTOCOL["sample_intervals"] + 1),
            "All registered virtual members and controls are retained.",
        ),
    ]
    checked = [check(n, "PASS" if ok else "INCONCLUSIVE", detail) for n, ok, detail in checks]
    if not all(ok for _, ok, _ in checks):
        verdict = "INCONCLUSIVE"
    else:
        kind = w["claim"]["kind"]
        rejected = (
            kind == "no_peripheral_marker"
            and any(v > PROTOCOL["claim_tolerance"] for v in peripheral)
        ) or (
            kind == "complete_clearance"
            and any(v < 1 - PROTOCOL["claim_tolerance"] for v in cleared)
        )
        verdict = "CONTRADICTED_IN_SCOPE" if rejected else "SIMULATION_SUPPORTED"
        if kind != "reference_agreement":
            checked.append(
                check(
                    "frozen_claim",
                    "FAIL" if rejected else "PASS",
                    "Checked only against the normalized mathematical model.",
                )
            )
    metrics = {
        "profile": w["parameters"]["profile"],
        "virtual_members_per_arm": len(terms),
        "real_subjects": 0,
        "reference_errors": m["errors"],
        "max_mass_error": m["conservation"],
        "max_bound_error": m["bounds"],
        "control_error": m["control_error"],
        "terminal_peripheral_envelope": [min(peripheral), max(peripheral)],
        "terminal_removed_envelope": [min(cleared), max(cleared)],
        "uncertainty_scope": UNCERTAINTY_SCOPE,
        "external_validation": "NOT_VALIDATED_FOR_EITHER_SPECIES",
        "scientist_review": "REQUIRED_BEFORE_ANY_REAL_WORLD_INTERPRETATION",
        "evidence_requirements": list(EVIDENCE_REQUIREMENTS),
    }
    return verdict, checked, metrics, rows
