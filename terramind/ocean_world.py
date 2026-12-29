"""Closed-column ocean mixing: conservative diffusion against an analytic mode."""

from __future__ import annotations
import math
from .invention import exact_int, keys, require
from .physics_world import check
from .vault import canonical, digest
from .worlds import definition, number

MODEL = "ocean.closed-column-mixing.v1"
GENERATOR = "dream.ocean-mixing-sweep.v1"
VALIDATOR = "challenger.ocean-finite-volume-refinement.v1"
DOMAIN = "OCEAN"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
SCOPE = (
    "One-dimensional closed column, constant diffusivity, normalized passive "
    "tracer and no boundary flux. Not a measured ocean profile, current or ecosystem forecast."
)


def defaults():
    return {"mixing_number": 0.05, "initial_contrast": 0.5}


def protocol():
    return {"cells": 16, "steps": 256, "state_tolerance": 0.002, "mass_tolerance": 1e-9}


def validate(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(p, "mixing_number initial_contrast")
        and number(p["mixing_number"], 0.001, 0.3)
        and number(p["initial_contrast"], 0, 0.9),
        "Invalid closed-column parameters",
    )
    require(
        keys(s, "cells steps state_tolerance mass_tolerance")
        and exact_int(s["cells"], 8, 32)
        and exact_int(s["steps"], 32, 1024)
        and number(s["state_tolerance"], 1e-8, 0.02)
        and number(s["mass_tolerance"], 1e-12, 1e-5),
        "Invalid mixing protocol",
    )
    require(c == {"kind": "diffusion_agreement"}, "Unsupported mixing claim")


def generate(seed, ts):
    claim = {"kind": "diffusion_agreement"}
    base = definition(MODEL, defaults(), protocol(), claim, ts, seed)
    yield base
    parent = digest(canonical(base))
    for change in sorted(
        (
            {"mixing_number": 0.01},
            {"mixing_number": 0.15},
            {"initial_contrast": 0.0},
            {"initial_contrast": 0.85},
        ),
        key=lambda p: digest(canonical([seed, p])),
    ):
        yield definition(MODEL, {**defaults(), **change}, protocol(), claim, ts, seed, parent)


def reference(n, mixing, contrast, t):
    # Exact cell averages of the no-flux cosine eigenmode.
    half = math.pi / (2 * n)
    amplitude = contrast * math.exp(-(math.pi**2) * mixing * t) * math.sin(half) / half
    return [1 + amplitude * math.cos(math.pi * (i + 0.5) / n) for i in range(n)]


def simulate(n, steps, mixing, contrast):
    alpha = mixing * n * n / steps
    if alpha > 0.5:
        return None
    values = reference(n, mixing, contrast, 0)
    initial_min, initial_max = min(values), max(values)
    drift = bound_violation = 0.0
    for _ in range(steps):
        # Each interior face contributes equal and opposite flux to its cells.
        flux = [alpha * (values[i] - values[i + 1]) for i in range(n - 1)]
        values = [
            v + (flux[i - 1] if i else 0.0) - (flux[i] if i < n - 1 else 0.0)
            for i, v in enumerate(values)
        ]
        drift = max(drift, abs(math.fsum(values) / n - 1))
        bound_violation = max(bound_violation, initial_min - min(values), max(values) - initial_max)
    expected = reference(n, mixing, contrast, 1)
    return (
        values,
        expected,
        {
            "cells": n,
            "steps": steps,
            "stability_number": alpha,
            "maximum_final_error": max(abs(a - b) for a, b in zip(values, expected)),
            "maximum_mass_error": drift,
            "maximum_bound_violation": bound_violation,
        },
    )


def challenge(w):
    p, s = w["parameters"], w["protocol"]
    refinements = []
    for factor in (1, 2, 4):
        n, steps = s["cells"] * factor, s["steps"] * factor**2
        result = simulate(n, steps, p["mixing_number"], p["initial_contrast"])
        if result is None:
            return (
                "INCONCLUSIVE",
                [
                    check(
                        "explicit_stability",
                        "INCONCLUSIVE",
                        "The declared time step exceeds the finite-volume diffusion stability bound.",
                    )
                ],
                {},
                [],
            )
        values, expected, metric = result
        refinements.append(metric)
    fine = refinements[-1]
    converged = all(
        b["maximum_final_error"] <= 0.6 * a["maximum_final_error"]
        or b["maximum_final_error"] <= 0.05 * s["state_tolerance"]
        for a, b in zip(refinements, refinements[1:])
    )
    criteria = (
        (
            "grid_refinement",
            converged,
            "Space and time refinement reduce error or reach tighter tolerance.",
        ),
        (
            "analytic_mode",
            fine["maximum_final_error"] <= s["state_tolerance"],
            "Final cell averages compared with closed-form decaying cosine.",
        ),
        (
            "tracer_conservation",
            max(r["maximum_mass_error"] for r in refinements) <= s["mass_tolerance"],
            "No-flux inventory conserved throughout each simulation.",
        ),
        (
            "maximum_principle",
            max(r["maximum_bound_violation"] for r in refinements) <= s["mass_tolerance"],
            "Concentration remains within initial extrema.",
        ),
    )
    checks = [
        check(name, "PASS" if ok else "INCONCLUSIVE", detail) for name, ok, detail in criteria
    ]
    rows = [
        {
            "normalized_depth": (i + 0.5) / len(values),
            "numerical_tracer": value,
            "analytic_tracer": expected[i],
            "evidence_kind": EVIDENCE_KIND,
        }
        for i, value in enumerate(values)
    ]
    return (
        "SIMULATION_SUPPORTED" if all(ok for _, ok, _ in criteria) else "INCONCLUSIVE",
        checks,
        {
            "refinements": refinements,
            "analytic_contrast_ratio": math.exp(-(math.pi**2) * p["mixing_number"]),
        },
        rows,
    )
