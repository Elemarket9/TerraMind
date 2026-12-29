"""Physics laboratory: bounded, idealized natural harmonic oscillator worlds.

The solver is an inert-data experiment. A second numerical method and the
analytic solution independently challenge each simulated trajectory.
"""

from __future__ import annotations
import math

from .vault import canonical, digest
from .invention import keys, require, exact_int
from .worlds import number, definition

MODEL = "physics.harmonic-oscillator.v1"
GENERATOR = "dream.harmonic-world-sweep.v1"
VALIDATOR = "challenger.oscillator-refinement.v1"
DOMAIN = "PHYSICS"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
SCOPE = "Idealized undamped 1D oscillator with declared mass/stiffness; no field, materials, or empirical claim."


def defaults():
    return {"mass_kg": 1.0, "stiffness_n_per_m": 1.0, "position_m": 1.0, "velocity_m_per_s": 0.0}


def protocol():
    return {"horizon_s": 12.0, "steps": 512, "state_tolerance": 0.002, "energy_tolerance": 0.0005}


def validate(w):
    p = w["parameters"]
    s = w["protocol"]
    c = w["claim"]
    require(
        keys(p, "mass_kg stiffness_n_per_m position_m velocity_m_per_s")
        and number(p["mass_kg"], 0.05, 100)
        and number(p["stiffness_n_per_m"], 0.01, 100)
        and all(number(p[k], -100, 100) for k in ("position_m", "velocity_m_per_s")),
        "Invalid oscillator parameters",
    )
    require(
        keys(s, "horizon_s steps state_tolerance energy_tolerance")
        and number(s["horizon_s"], 0.01, 100)
        and exact_int(s["steps"], 8, 8192)
        and number(s["state_tolerance"], 1e-10, 0.05)
        and number(s["energy_tolerance"], 1e-10, 0.05),
        "Invalid solver protocol",
    )
    require(
        isinstance(c, dict)
        and (
            c == {"kind": "trajectory_agreement"}
            or (
                keys(c, "kind lower_m upper_m")
                and c["kind"] == "terminal_position_interval"
                and number(c["lower_m"], -10000, 10000)
                and number(c["upper_m"], -10000, 10000)
                and c["lower_m"] < c["upper_m"]
            )
        ),
        "Unsupported oscillator claim",
    )


def generate(seed, ts):
    base = definition(MODEL, defaults(), protocol(), {"kind": "trajectory_agreement"}, ts, seed)
    parent = digest(canonical(base))
    yield base
    # Independent numerical worlds: change mass or spring coupling relative
    # to fixed reference scales. No Earth observation as simulation input.
    pairs = [(1.0, 0.25), (1.0, 0.5), (1.0, 2.0), (1.0, 4.0), (2.0, 1.0), (0.5, 1.0)]
    for mass, k in sorted(pairs, key=lambda p: digest(canonical([seed, *p]))):
        yield definition(
            MODEL,
            {**defaults(), "mass_kg": mass, "stiffness_n_per_m": k},
            protocol(),
            {"kind": "trajectory_agreement"},
            ts,
            seed,
            parent,
        )


def verlet(x, v, h, w2, n):
    out = [(0.0, x, v)]
    for i in range(1, n + 1):
        half = v - 0.5 * h * w2 * x
        x = x + h * half
        v = half - 0.5 * h * w2 * x
        if not math.isfinite(x) or not math.isfinite(v) or abs(x) > 1e9 or abs(v) > 1e9:
            return None
        out.append((i * h, x, v))
    return out


def rk4(x, v, h, w2, n):
    out = [(0.0, x, v)]
    for i in range(1, n + 1):
        a, b = v, -w2 * x
        c, d = v + h * b / 2, -w2 * (x + h * a / 2)
        e, f = v + h * d / 2, -w2 * (x + h * c / 2)
        g, j = v + h * f, -w2 * (x + h * e)
        x += h * (a + 2 * c + 2 * e + g) / 6
        v += h * (b + 2 * d + 2 * f + j) / 6
        if not math.isfinite(x) or not math.isfinite(v) or abs(x) > 1e9 or abs(v) > 1e9:
            return None
        out.append((i * h, x, v))
    return out


def analytic(t, x, v, w):
    return x * math.cos(w * t) + v / w * math.sin(w * t), -x * w * math.sin(w * t) + v * math.cos(
        w * t
    )


def check(name, status, detail):
    return {"name": name, "status": status, "detail": detail}


def challenge(world):
    p, s, c = world["parameters"], world["protocol"], world["claim"]
    m, k, x0, v0 = (
        p[k] for k in ("mass_kg", "stiffness_n_per_m", "position_m", "velocity_m_per_s")
    )
    w2 = k / m
    w = math.sqrt(w2)
    initial = 0.5 * (m * v0 * v0 + k * x0 * x0)
    scale = max(1.0, math.hypot(x0, v0 / w))
    vscale = max(1.0, w * scale)
    steps = s["steps"]
    h = s["horizon_s"] / steps
    if h * w >= 2:
        return (
            "INCONCLUSIVE",
            [
                check(
                    "stability",
                    "INCONCLUSIVE",
                    "Coarse Verlet step is outside its harmonic stability interval.",
                )
            ],
            {"step_times_frequency": h * w},
            [],
        )
    metrics = []
    finest = None
    for factor in (1, 2, 4):
        n = steps * factor
        dt = s["horizon_s"] / n
        trajectory = verlet(x0, v0, dt, w2, n)
        if trajectory is None:
            return (
                "INCONCLUSIVE",
                [
                    check(
                        "finite_trajectory",
                        "INCONCLUSIVE",
                        "Numerical magnitude or finite-state limit exceeded.",
                    )
                ],
                {},
                [],
            )
        errors = []
        drifts = []
        for t, x, v in trajectory:
            ax, av = analytic(t, x0, v0, w)
            errors.append(max(abs(x - ax) / scale, abs(v - av) / vscale))
            drifts.append(abs(0.5 * (m * v * v + k * x * x) - initial) / max(initial, 1e-15))
        metrics.append(
            {
                "steps": n,
                "step_s": dt,
                "normalized_state_error": max(errors),
                "relative_energy_drift": max(drifts),
            }
        )
        finest = trajectory
    reference = rk4(x0, v0, s["horizon_s"] / (steps * 4), w2, steps * 4)
    if reference is None:
        return (
            "INCONCLUSIVE",
            [
                check(
                    "independent_solver", "INCONCLUSIVE", "RK4 trajectory exceeded numerical bound."
                )
            ],
            {"refinements": metrics},
            [],
        )
    assert finest is not None
    discrepancy = max(
        max(abs(a[1] - b[1]) / scale, abs(a[2] - b[2]) / vscale) for a, b in zip(finest, reference)
    )
    ref_error = max(
        max(
            abs(r[1] - analytic(r[0], x0, v0, w)[0]) / scale,
            abs(r[2] - analytic(r[0], x0, v0, w)[1]) / vscale,
        )
        for r in reference
    )
    # Conservative convergence: both successive refinements must improve,
    # or already meet a much smaller tolerance (roundoff or exact equilibrium).
    conv = all(
        b["normalized_state_error"] <= a["normalized_state_error"] * 0.6
        or b["normalized_state_error"] <= s["state_tolerance"] * 0.05
        for a, b in zip(metrics, metrics[1:])
    )
    state_ok = (
        metrics[-1]["normalized_state_error"] <= s["state_tolerance"]
        and ref_error <= s["state_tolerance"]
    )
    energy_ok = metrics[-1]["relative_energy_drift"] <= s["energy_tolerance"]
    solver_ok = discrepancy <= s["state_tolerance"]
    checks = [
        check(
            "step_refinement",
            "PASS" if conv else "INCONCLUSIVE",
            "Two step halvings improve state error or meet a tighter numerical tolerance.",
        ),
        check(
            "analytic_solution",
            "PASS" if state_ok else "INCONCLUSIVE",
            "Both numerical solvers compared with closed-form oscillator solution.",
        ),
        check(
            "energy_conservation",
            "PASS" if energy_ok else "INCONCLUSIVE",
            "Relative finest-step energy drift compared with declared tolerance.",
        ),
        check(
            "independent_rk4",
            "PASS" if solver_ok else "INCONCLUSIVE",
            "Finest Verlet and independently implemented RK4 trajectories agree within tolerance.",
        ),
    ]
    final = analytic(s["horizon_s"], x0, v0, w)[0]
    summary = {
        "refinements": metrics,
        "rk4_normalized_error": ref_error,
        "solver_disagreement": discrepancy,
        "angular_frequency_rad_per_s": w,
        "period_s": 2 * math.pi / w,
        "initial_energy_j": initial,
        "analytic_terminal_position_m": final,
    }
    verdict = (
        "SIMULATION_SUPPORTED" if all(q["status"] == "PASS" for q in checks) else "INCONCLUSIVE"
    )
    if c["kind"] == "terminal_position_interval" and verdict == "SIMULATION_SUPPORTED":
        uncertainty = s["state_tolerance"] * scale
        if final + uncertainty < c["lower_m"] or final - uncertainty > c["upper_m"]:
            checks.append(
                check(
                    "registered_interval",
                    "FAIL",
                    "Analytic and numerical trajectory contradict the claimed interval outside the declared numerical margin.",
                )
            )
            verdict = "CONTRADICTED_IN_SCOPE"
        elif c["lower_m"] <= final - uncertainty and final + uncertainty <= c["upper_m"]:
            checks.append(
                check(
                    "registered_interval",
                    "PASS",
                    "Analytic terminal position with declared numerical margin lies in interval.",
                )
            )
        else:
            checks.append(
                check(
                    "registered_interval",
                    "INCONCLUSIVE",
                    "Interval boundary overlaps the numerical margin.",
                )
            )
            verdict = "INCONCLUSIVE"
    rows = []
    for a, b in zip(finest, reference):
        t, x, v = a
        ax, av = analytic(t, x0, v0, w)
        rows.append(
            {
                "time_s": t,
                "verlet_position_m": x,
                "verlet_velocity_m_per_s": v,
                "rk4_position_m": b[1],
                "rk4_velocity_m_per_s": b[2],
                "analytic_position_m": ax,
                "analytic_velocity_m_per_s": av,
                "energy_j": 0.5 * (m * v * v + k * x * x),
                "evidence_kind": EVIDENCE_KIND,
            }
        )
    return verdict, checks, summary, rows
