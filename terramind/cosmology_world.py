"""Flat matter-plus-cosmological-constant expansion; model-relative only."""

from __future__ import annotations
import math
from .invention import exact_int, keys, require
from .physics_world import check
from .vault import canonical, digest
from .worlds import definition, number

MODEL = "cosmology.flat-matter-lambda.v1"
GENERATOR = "dream.flat-expansion-sweep.v1"
VALIDATOR = "challenger.friedmann-expansion-refinement.v1"
DOMAIN = "COSMOLOGY"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
SCOPE = (
    "Homogeneous spatially flat expanding model with pressureless matter and a "
    "nonnegative cosmological constant, normalized Hubble units. Not fitted cosmology, "
    "radiation, structure formation, dark-matter identity or an origin-of-universe claim."
)


def defaults():
    return {"matter_fraction": 0.3, "initial_scale": 0.2, "duration": 1.0}


def protocol():
    return {"steps": 64, "state_tolerance": 1e-5, "inverse_time_tolerance": 1e-6}


def validate(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(p, "matter_fraction initial_scale duration")
        and number(p["matter_fraction"], 0.05, 1)
        and number(p["initial_scale"], 0.1, 1)
        and number(p["duration"], 0.05, 2),
        "Invalid flat expansion parameters",
    )
    require(
        keys(s, "steps state_tolerance inverse_time_tolerance")
        and exact_int(s["steps"], 16, 2048)
        and number(s["state_tolerance"], 1e-9, 0.01)
        and number(s["inverse_time_tolerance"], 1e-9, 0.01),
        "Invalid expansion protocol",
    )
    require(c == {"kind": "expansion_agreement"}, "Unsupported expansion claim")


def generate(seed, ts):
    claim = {"kind": "expansion_agreement"}
    base = definition(MODEL, defaults(), protocol(), claim, ts, seed)
    yield base
    parent = digest(canonical(base))
    for matter in sorted((0.1, 0.5, 0.8, 1.0), key=lambda v: digest(canonical([seed, v]))):
        yield definition(
            MODEL, {**defaults(), "matter_fraction": matter}, protocol(), claim, ts, seed, parent
        )


def rate(a, m):
    return math.sqrt(m / a + (1 - m) * a * a)


def analytic(t, a0, m):
    vacuum = 1 - m
    if vacuum == 0:
        return (a0**1.5 + 1.5 * math.sqrt(m) * t) ** (2 / 3)
    k = math.sqrt(vacuum)
    initial = math.asinh(math.sqrt(vacuum / m) * a0**1.5)
    return (math.sqrt(m / vacuum) * math.sinh(initial + 1.5 * k * t)) ** (2 / 3)


def integrate(a0, m, duration, n):
    h = duration / n
    a = a0
    rows = [a]
    for _ in range(n):
        k1 = rate(a, m)
        k2 = rate(a + h * k1 / 2, m)
        k3 = rate(a + h * k2 / 2, m)
        k4 = rate(a + h * k3, m)
        a += h * (k1 + 2 * k2 + 2 * k3 + k4) / 6
        rows.append(a)
    return rows


def challenge(w):
    p, s = w["parameters"], w["protocol"]
    m, a0, tmax = p["matter_fraction"], p["initial_scale"], p["duration"]
    ref = analytic(tmax, a0, m)
    metrics = []
    rows = []
    for factor in (1, 2, 4):
        n = s["steps"] * factor
        h = tmax / n
        states = integrate(a0, m, tmax, n)
        errors = [abs(a - analytic(i * h, a0, m)) / ref for i, a in enumerate(states)]
        metrics.append({"steps": n, "maximum_relative_error": max(errors)})
    # Independently estimate elapsed time by trapezoid integration of 1/a'
    # over the analytic scale interval, rather than solving the ODE again.
    n = 4096
    delta = (ref - a0) / n
    time_est = delta * (
        0.5 / rate(a0, m)
        + 0.5 / rate(ref, m)
        + math.fsum(1 / rate(a0 + i * delta, m) for i in range(1, n))
    )
    time_error = abs(time_est - tmax) / tmax
    tol = s["state_tolerance"]
    converged = all(
        y["maximum_relative_error"] <= 0.6 * x["maximum_relative_error"]
        or y["maximum_relative_error"] <= tol * 0.05
        for x, y in zip(metrics, metrics[1:])
    )
    monotone = all(b > a for a, b in zip(states, states[1:]))
    criteria = (
        (
            "step_refinement",
            converged,
            "RK4 refinements converge toward the closed-form scale factor.",
        ),
        (
            "analytic_expansion",
            metrics[-1]["maximum_relative_error"] <= tol,
            "Independent analytic scale-factor trajectory agrees.",
        ),
        (
            "inverse_elapsed_time",
            time_error <= s["inverse_time_tolerance"],
            "Inverse expansion-rate quadrature recovers elapsed time within declared quadrature margin.",
        ),
        ("expanding_branch", monotone, "All numerical steps remain on the expanding branch."),
    )
    checks = [
        check(name, "PASS" if ok else "INCONCLUSIVE", detail) for name, ok, detail in criteria
    ]
    for i, a in enumerate(states):
        if i == len(states) - 1 or i % max(1, (len(states) - 1) // 64) == 0:
            t = i * h
            rows.append(
                {
                    "time": t,
                    "scale_factor": a,
                    "analytic_scale_factor": analytic(t, a0, m),
                    "evidence_kind": EVIDENCE_KIND,
                }
            )
    return (
        "SIMULATION_SUPPORTED" if all(ok for _, ok, _ in criteria) else "INCONCLUSIVE",
        checks,
        {
            "refinements": metrics,
            "terminal_scale_factor": states[-1],
            "analytic_terminal_scale_factor": ref,
            "inverse_time_error": time_error,
        },
        rows,
    )
