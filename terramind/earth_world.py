"""Counterfactual Earth: transparent linear energy-balance research model.

Declared radiative forcing, feedback and heat capacity, not an Earth-system
forecast or concentration-to-forcing model.
"""

from __future__ import annotations
import math

from .vault import canonical, digest
from .invention import keys, require, exact_int
from .worlds import number, definition
from .physics_world import check

MODEL = "earth.linear-energy-balance.v1"
GENERATOR = "dream.earth-energy-world-sweep.v1"
VALIDATOR = "challenger.earth-energy-refinement.v1"
DOMAIN = "COUNTERFACTUAL_EARTH"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
SCOPE = "Idealized linear temperature-anomaly energy balance under declared forcing and feedback; not a calibrated real-Earth or CO2 forecast."
DAY = 86400


def defaults():
    return {
        "forcing_w_m2": 2.0,
        "feedback_w_m2_k": 1.5,
        "heat_capacity_j_m2_k": 1e8,
        "initial_anomaly_k": 0.0,
    }


def protocol():
    return {
        "horizon_days": 3650.0,
        "steps": 512,
        "state_tolerance": 0.001,
        "balance_tolerance": 0.001,
    }


def validate(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(p, "forcing_w_m2 feedback_w_m2_k heat_capacity_j_m2_k initial_anomaly_k")
        and number(p["forcing_w_m2"], -20, 20)
        and number(p["feedback_w_m2_k"], 0.1, 10)
        and number(p["heat_capacity_j_m2_k"], 1e7, 1e10)
        and number(p["initial_anomaly_k"], -10, 10),
        "Invalid illustrative energy-balance parameters",
    )
    require(
        keys(s, "horizon_days steps state_tolerance balance_tolerance")
        and number(s["horizon_days"], 1, 36500)
        and exact_int(s["steps"], 8, 8192)
        and number(s["state_tolerance"], 1e-10, 0.05)
        and number(s["balance_tolerance"], 1e-10, 0.05),
        "Invalid Earth research solver protocol",
    )
    require(
        isinstance(c, dict)
        and (
            c == {"kind": "trajectory_agreement"}
            or (
                keys(c, "kind lower_k upper_k")
                and c["kind"] == "terminal_anomaly_interval"
                and number(c["lower_k"], -250, 250)
                and number(c["upper_k"], -250, 250)
                and c["lower_k"] < c["upper_k"]
            )
        ),
        "Unsupported Earth research claim",
    )


def generate(seed, ts):
    base = definition(MODEL, defaults(), protocol(), {"kind": "trajectory_agreement"}, ts, seed)
    yield base
    parent = digest(canonical(base))
    changes = (
        [{"forcing_w_m2": v} for v in (-2.0, 0.0, 4.0, 8.0)]
        + [{"feedback_w_m2_k": v} for v in (0.75, 3.0)]
        + [{"heat_capacity_j_m2_k": v} for v in (5e7, 2e8)]
    )
    for change in sorted(changes, key=lambda p: digest(canonical([seed, p]))):
        yield definition(
            MODEL,
            {**defaults(), **change},
            protocol(),
            {"kind": "trajectory_agreement"},
            ts,
            seed,
            parent,
        )


def analytic(t, theta, forcing, feedback, capacity):
    # Stable around t=0; avoids cancellation of exp(-x)-1.
    equilibrium = forcing / feedback
    return theta + (equilibrium - theta) * (-math.expm1(-feedback * t / capacity))


def solve(theta, forcing, feedback, capacity, n, dt, method):
    states = [theta]
    integrated = 0.0
    max_residual = 0.0
    stored0 = capacity * theta
    energy_scale = max(1.0, abs(stored0), abs(forcing) * n * dt, capacity * abs(forcing / feedback))
    for _ in range(n):
        net0 = forcing - feedback * theta
        if method == "trapezoid":
            ratio = feedback * dt / (2 * capacity)
            new = ((1 - ratio) * theta + dt * forcing / capacity) / (1 + ratio)
        else:
            k1 = net0 / capacity
            k2 = (forcing - feedback * (theta + dt * k1 / 2)) / capacity
            k3 = (forcing - feedback * (theta + dt * k2 / 2)) / capacity
            k4 = (forcing - feedback * (theta + dt * k3)) / capacity
            new = theta + dt * (k1 + 2 * k2 + 2 * k3 + k4) / 6
        if not math.isfinite(new) or abs(new) > 10000:
            return None
        net1 = forcing - feedback * new
        # Independent trapezoidal integral of the calculated net radiative flux.
        integrated += dt * (net0 + net1) / 2
        max_residual = max(max_residual, abs(capacity * new - stored0 - integrated) / energy_scale)
        theta = new
        states.append(theta)
    return states, max_residual


def challenge(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    f, l, capacity, t0 = (
        p[k]
        for k in ("forcing_w_m2", "feedback_w_m2_k", "heat_capacity_j_m2_k", "initial_anomaly_k")
    )
    horizon = s["horizon_days"] * DAY
    steps = s["steps"]
    ratio = l * horizon / (steps * capacity)
    if ratio >= 2.5:
        return (
            "INCONCLUSIVE",
            [
                check(
                    "explicit_solver_stability",
                    "INCONCLUSIVE",
                    "Coarse step too large relative to the relaxation timescale.",
                )
            ],
            {"coarse_dimensionless_step": ratio},
            [],
        )
    scale = max(1.0, abs(t0), abs(f / l))
    refinements = []
    finest = None
    for multiplier in (1, 2, 4):
        n = steps * multiplier
        dt = horizon / n
        result = solve(t0, f, l, capacity, n, dt, "trapezoid")
        if result is None:
            return (
                "INCONCLUSIVE",
                [
                    check(
                        "finite_state", "INCONCLUSIVE", "Linear solver exceeded its numeric limits."
                    )
                ],
                {},
                [],
            )
        states, residual = result
        errors = [
            abs(theta - analytic(i * dt, t0, f, l, capacity)) / scale
            for i, theta in enumerate(states)
        ]
        refinements.append(
            {
                "steps": n,
                "normalized_analytic_error": max(errors),
                "normalized_energy_residual": residual,
            }
        )
        finest = states
    n = 4 * steps
    dt = horizon / n
    independent = solve(t0, f, l, capacity, n, dt, "rk4")
    if independent is None:
        return (
            "INCONCLUSIVE",
            [
                check(
                    "independent_rk4", "INCONCLUSIVE", "Independent solver exceeded numeric limits."
                )
            ],
            {},
            [],
        )
    rk, residual = independent
    assert finest is not None
    err = max(
        abs(theta - analytic(i * dt, t0, f, l, capacity)) / scale for i, theta in enumerate(rk)
    )
    disagree = max(abs(a - b) / scale for a, b in zip(finest, rk))
    convergence = all(
        b["normalized_analytic_error"] <= a["normalized_analytic_error"] * 0.6
        or b["normalized_analytic_error"] <= s["state_tolerance"] * 0.05
        for a, b in zip(refinements, refinements[1:])
    )
    state = (
        refinements[-1]["normalized_analytic_error"] <= s["state_tolerance"]
        and err <= s["state_tolerance"]
    )
    balance = (
        refinements[-1]["normalized_energy_residual"] <= s["balance_tolerance"]
        and residual <= s["balance_tolerance"]
    )
    solver = disagree <= s["state_tolerance"]
    checks = [
        check(
            "step_refinement",
            "PASS" if convergence else "INCONCLUSIVE",
            "Two step halvings converge or meet a tighter tolerance.",
        ),
        check(
            "analytic_relaxation",
            "PASS" if state else "INCONCLUSIVE",
            "Independent solvers compared with analytic linear relaxation.",
        ),
        check(
            "energy_balance",
            "PASS" if balance else "INCONCLUSIVE",
            "Integrated radiative net flux compared with stored heat anomaly for both methods.",
        ),
        check(
            "solver_agreement",
            "PASS" if solver else "INCONCLUSIVE",
            "Implicit trapezoid and explicit RK4 agree within the declared state tolerance.",
        ),
    ]
    terminal = analytic(horizon, t0, f, l, capacity)
    metrics = {
        "refinements": refinements,
        "rk4_error": err,
        "rk4_energy_residual": residual,
        "solver_disagreement": disagree,
        "equilibrium_anomaly_k": f / l,
        "relaxation_days": capacity / l / DAY,
        "terminal_anomaly_k": terminal,
        "modeled_stored_heat_change_j_m2": capacity * (terminal - t0),
    }
    verdict = (
        "SIMULATION_SUPPORTED" if all(x["status"] == "PASS" for x in checks) else "INCONCLUSIVE"
    )
    if c["kind"] == "terminal_anomaly_interval" and verdict == "SIMULATION_SUPPORTED":
        margin = scale * s["state_tolerance"]
        if terminal + margin < c["lower_k"] or terminal - margin > c["upper_k"]:
            verdict = "CONTRADICTED_IN_SCOPE"
            checks.append(
                check(
                    "registered_interval",
                    "FAIL",
                    "Analytic terminal anomaly contradicts the registered interval outside numerical margin.",
                )
            )
        elif c["lower_k"] <= terminal - margin and terminal + margin <= c["upper_k"]:
            checks.append(
                check(
                    "registered_interval",
                    "PASS",
                    "The numerical-margin interval is contained in the registered interval.",
                )
            )
        else:
            verdict = "INCONCLUSIVE"
            checks.append(
                check(
                    "registered_interval",
                    "INCONCLUSIVE",
                    "Numerical margin overlaps interval boundary.",
                )
            )
    rows = [
        {
            "time_days": i * dt / DAY,
            "trapezoid_anomaly_k": a,
            "rk4_anomaly_k": b,
            "analytic_anomaly_k": analytic(i * dt, t0, f, l, capacity),
            "net_flux_w_m2": f - l * a,
            "stored_heat_change_j_m2": capacity * (a - t0),
            "evidence_kind": EVIDENCE_KIND,
        }
        for i, (a, b) in enumerate(zip(finest, rk))
    ]
    return verdict, checks, metrics, rows


def compare_reference(world, parent, metrics, rows):
    """Model-relative difference at the child horizon; not an observed counterfactual."""
    p = parent["parameters"]
    f, l, c, t0 = (
        p[x]
        for x in ("forcing_w_m2", "feedback_w_m2_k", "heat_capacity_j_m2_k", "initial_anomaly_k")
    )
    horizon = world["protocol"]["horizon_days"] * DAY
    baseline = analytic(horizon, t0, f, l, c)
    if "terminal_anomaly_k" in metrics:
        metrics["reference"] = {
            "world": world["parent"],
            "reference_anomaly_k": baseline,
            "delta_anomaly_k": metrics["terminal_anomaly_k"] - baseline,
        }
    for row in rows:
        r = analytic(row["time_days"] * DAY, t0, f, l, c)
        row["reference_analytic_anomaly_k"] = r
        row["counterfactual_delta_k"] = row["analytic_anomaly_k"] - r
