"""Counterfactual natural two-body orbits in normalized gravitational units."""

from __future__ import annotations

import math

from .invention import exact_int, keys, require
from .physics_world import check
from .vault import canonical, digest
from .worlds import definition, number

MODEL = "space.kepler-orbit.v1"
GENERATOR = "dream.kepler-eccentricity-sweep.v1"
VALIDATOR = "challenger.kepler-orbit-refinement.v1"
DOMAIN = "SPACE"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
SCOPE = (
    "Normalized Newtonian elliptic two-body motion, with semimajor axis and "
    "gravitational parameter equal to one. No empirical orbit, spacecraft "
    "trajectory, relativistic, or multi-body claim."
)
PERIOD = 2 * math.pi


def defaults():
    return {"eccentricity": 0.0}


def protocol():
    return {"periods": 1.0, "steps": 1024, "state_tolerance": 0.003, "invariant_tolerance": 0.0005}


def validate(world):
    p, s, c = (world[k] for k in ("parameters", "protocol", "claim"))
    require(
        keys(p, "eccentricity") and number(p["eccentricity"], 0, 0.7),
        "Expected bounded elliptic eccentricity",
    )
    require(
        keys(s, "periods steps state_tolerance invariant_tolerance")
        and number(s["periods"], 0.25, 3)
        and exact_int(s["steps"], 16, 4096)
        and number(s["state_tolerance"], 1e-9, 0.02)
        and number(s["invariant_tolerance"], 1e-9, 0.02),
        "Invalid normalized orbit protocol",
    )
    require(
        c == {"kind": "trajectory_agreement"}
        or (
            keys(c, "kind lower upper")
            and c["kind"] == "terminal_radius_interval"
            and number(c["lower"], 0, 2)
            and number(c["upper"], 0, 2)
            and c["lower"] < c["upper"]
        ),
        "Unsupported orbital claim",
    )


def generate(seed, ts):
    claim = {"kind": "trajectory_agreement"}
    base = definition(MODEL, defaults(), protocol(), claim, ts, seed)
    yield base
    parent = digest(canonical(base))
    for eccentricity in sorted((0.15, 0.3, 0.45, 0.6), key=lambda e: digest(canonical([seed, e]))):
        yield definition(MODEL, {"eccentricity": eccentricity}, protocol(), claim, ts, seed, parent)


def analytic(t, e):
    """Independently solve Kepler's strictly monotone equation by bisection."""
    mean = t % PERIOD
    lo, hi = 0.0, PERIOD
    for _ in range(54):
        mid = (lo + hi) / 2
        if mid - e * math.sin(mid) < mean:
            lo = mid
        else:
            hi = mid
    anomaly = (lo + hi) / 2
    cosine, sine = math.cos(anomaly), math.sin(anomaly)
    minor = math.sqrt(1 - e * e)
    radius = 1 - e * cosine
    return cosine - e, minor * sine, -sine / radius, minor * cosine / radius


def acceleration(x, y):
    radius = math.hypot(x, y)
    if not 0.05 <= radius <= 10:
        return None
    return -x / radius**3, -y / radius**3


def integrate(e, horizon, steps):
    """Integrate the force law independently of the analytic reference."""
    x, y, vx, vy = 1 - e, 0.0, 0.0, math.sqrt((1 + e) / (1 - e))
    h = horizon / steps
    force = acceleration(x, y)
    out = [(x, y, vx, vy)]
    for _ in range(steps):
        ax, ay = force
        hx, hy = vx + h * ax / 2, vy + h * ay / 2
        x, y = x + h * hx, y + h * hy
        force = acceleration(x, y)
        if force is None:
            return None
        vx, vy = hx + h * force[0] / 2, hy + h * force[1] / 2
        if not all(math.isfinite(v) for v in (x, y, vx, vy)):
            return None
        out.append((x, y, vx, vy))
    return out


def invariants(state):
    x, y, vx, vy = state
    return (vx * vx + vy * vy) / 2 - 1 / math.hypot(x, y), x * vy - y * vx


def state_error(state, ref):
    return max(
        math.hypot(state[0] - ref[0], state[1] - ref[1]),
        math.hypot(state[2] - ref[2], state[3] - ref[3]),
    )


def challenge(world):
    e = world["parameters"]["eccentricity"]
    s, c = world["protocol"], world["claim"]
    horizon = PERIOD * s["periods"]
    initial_h = math.sqrt(1 - e * e)
    refinements, rows = [], []
    for factor in (1, 2, 4):
        n = s["steps"] * factor
        trajectory = integrate(e, horizon, n)
        if trajectory is None:
            return (
                "INCONCLUSIVE",
                [
                    check(
                        "finite_orbit",
                        "INCONCLUSIVE",
                        "Numerical trajectory left the solver's bounded radius domain.",
                    )
                ],
                {},
                [],
            )
        error = energy_drift = momentum_drift = 0.0
        for i, state in enumerate(trajectory):
            t = i * horizon / n
            ref = analytic(t, e)
            energy, momentum = invariants(state)
            error = max(error, state_error(state, ref))
            energy_drift = max(energy_drift, abs(energy + 0.5) / 0.5)
            momentum_drift = max(momentum_drift, abs(momentum - initial_h) / initial_h)
            if factor == 4:
                rows.append(
                    {
                        "normalized_time": t,
                        "numerical_state": list(state),
                        "analytic_state": list(ref),
                        "specific_energy": energy,
                        "angular_momentum": momentum,
                        "evidence_kind": EVIDENCE_KIND,
                    }
                )
        refinements.append(
            {
                "steps": n,
                "state_error": error,
                "relative_energy_drift": energy_drift,
                "relative_angular_momentum_drift": momentum_drift,
            }
        )
    fine = refinements[-1]
    converged = all(
        b["state_error"] <= 0.6 * a["state_error"]
        or b["state_error"] <= 0.05 * s["state_tolerance"]
        for a, b in zip(refinements, refinements[1:])
    )
    criteria = [
        (
            "step_refinement",
            converged,
            "Two refinements reduce state error or reach tighter tolerance.",
        ),
        (
            "analytic_kepler_solution",
            fine["state_error"] <= s["state_tolerance"],
            "Full numerical position and velocity trajectory agrees with Kepler's equation.",
        ),
        (
            "energy_conservation",
            fine["relative_energy_drift"] <= s["invariant_tolerance"],
            "Specific energy agrees with the normalized elliptic invariant.",
        ),
        (
            "angular_momentum_conservation",
            fine["relative_angular_momentum_drift"] <= s["invariant_tolerance"],
            "Angular momentum agrees with the normalized elliptic invariant.",
        ),
    ]
    checks = [
        check(name, "PASS" if ok else "INCONCLUSIVE", detail) for name, ok, detail in criteria
    ]
    verdict = "SIMULATION_SUPPORTED" if all(ok for _, ok, _ in criteria) else "INCONCLUSIVE"
    final = math.hypot(*analytic(horizon, e)[:2])
    if c["kind"] == "terminal_radius_interval" and verdict == "SIMULATION_SUPPORTED":
        margin = s["state_tolerance"]
        if final + margin < c["lower"] or final - margin > c["upper"]:
            verdict, status = "CONTRADICTED_IN_SCOPE", "FAIL"
        elif c["lower"] <= final - margin and final + margin <= c["upper"]:
            status = "PASS"
        else:
            verdict, status = "INCONCLUSIVE", "INCONCLUSIVE"
        checks.append(
            check(
                "registered_radius_interval",
                status,
                "Analytic terminal radius with declared numerical margin compared with interval.",
            )
        )
    return (
        verdict,
        checks,
        {
            "refinements": refinements,
            "terminal_radius": final,
            "periapsis_radius": 1 - e,
            "apoapsis_radius": 1 + e,
            "normalized_period": PERIOD,
        },
        rows,
    )
