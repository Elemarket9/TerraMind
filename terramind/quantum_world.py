"""Closed two-state quantum evolution under a fixed dimensionless Hamiltonian."""

from __future__ import annotations
import math
from .invention import exact_int, keys, require
from .physics_world import check
from .vault import canonical, digest
from .worlds import definition, number

MODEL = "quantum.two-state-unitary.v1"
GENERATOR = "dream.two-state-hamiltonian-sweep.v1"
VALIDATOR = "challenger.quantum-cayley-refinement.v1"
DOMAIN = "QUANTUM_MECHANICS"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
SCOPE = (
    "Closed two-dimensional Hilbert space, constant real symmetric traceless "
    "Hamiltonian and dimensionless time. No empirical quantum device or material claim."
)


def defaults():
    return {"coupling": 1.0, "detuning": 0.25, "duration": 3.0}


def protocol():
    return {"steps": 64, "state_tolerance": 0.002, "invariant_tolerance": 1e-10}


def validate(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(p, "coupling detuning duration")
        and number(p["coupling"], 0, 3)
        and number(p["detuning"], -3, 3)
        and number(p["duration"], 0.1, 10),
        "Invalid normalized Hamiltonian",
    )
    require(
        keys(s, "steps state_tolerance invariant_tolerance")
        and exact_int(s["steps"], 16, 2048)
        and number(s["state_tolerance"], 1e-9, 0.02)
        and number(s["invariant_tolerance"], 1e-13, 1e-6),
        "Invalid quantum solver protocol",
    )
    require(c == {"kind": "unitary_agreement"}, "Unsupported quantum claim")


def generate(seed, ts):
    claim = {"kind": "unitary_agreement"}
    base = definition(MODEL, defaults(), protocol(), claim, ts, seed)
    yield base
    parent = digest(canonical(base))
    for coupling, detuning in sorted(
        ((0.0, 0.0), (0.0, 1.0), (1.0, 0.0), (0.25, 1.0), (2.0, -0.5)),
        key=lambda v: digest(canonical([seed, *v])),
    ):
        yield definition(
            MODEL,
            {**defaults(), "coupling": coupling, "detuning": detuning},
            protocol(),
            claim,
            ts,
            seed,
            parent,
        )


def apply_h(a, b, g, d):
    return d * a + g * b, g * a - d * b


def exact(t, g, d):
    omega = math.hypot(g, d)
    if omega == 0:
        return 1 + 0j, 0j
    return complex(math.cos(omega * t), -d * math.sin(omega * t) / omega), complex(
        0, -g * math.sin(omega * t) / omega
    )


def cayley_step(a, b, g, d, h):
    # (I+i h H/2)^-1 (I-i h H/2), with H^2 = (g^2+d^2) I.
    q = h * h * (g * g + d * d) / 4
    ha, hb = apply_h(a, b, g, d)
    return ((1 - q) * a - 1j * h * ha) / (1 + q), ((1 - q) * b - 1j * h * hb) / (1 + q)


def error(a, b, ra, rb):
    return math.hypot(abs(a - ra), abs(b - rb))


def energy(a, b, g, d):
    ha, hb = apply_h(a, b, g, d)
    return (a.conjugate() * ha + b.conjugate() * hb).real


def challenge(w):
    p, s = w["parameters"], w["protocol"]
    g, d, duration = p["coupling"], p["detuning"], p["duration"]
    refinements = []
    rows = []
    for factor in (1, 2, 4):
        n = s["steps"] * factor
        h = duration / n
        a, b = 1 + 0j, 0j
        state_error = norm_drift = energy_drift = 0.0
        for i in range(n + 1):
            t = i * h
            ra, rb = exact(t, g, d)
            state_error = max(state_error, error(a, b, ra, rb))
            norm_drift = max(norm_drift, abs(abs(a) ** 2 + abs(b) ** 2 - 1))
            energy_drift = max(
                energy_drift, abs(energy(a, b, g, d) - d) / max(1.0, math.hypot(g, d))
            )
            if factor == 4 and (i == n or i % max(1, n // 64) == 0):
                rows.append(
                    {
                        "time": t,
                        "amplitude_0": [a.real, a.imag],
                        "amplitude_1": [b.real, b.imag],
                        "probability_1": abs(b) ** 2,
                        "analytic_probability_1": abs(rb) ** 2,
                        "evidence_kind": EVIDENCE_KIND,
                    }
                )
            if i < n:
                a, b = cayley_step(a, b, g, d, h)
        back_a, back_b = a, b
        for _ in range(n):
            back_a, back_b = cayley_step(back_a, back_b, g, d, -h)
        refinements.append(
            {
                "steps": n,
                "maximum_state_error": state_error,
                "maximum_norm_drift": norm_drift,
                "maximum_energy_drift": energy_drift,
                "inverse_error": error(back_a, back_b, 1 + 0j, 0j),
            }
        )
    tol, inv = s["state_tolerance"], s["invariant_tolerance"]
    conv = all(
        y["maximum_state_error"] <= 0.6 * x["maximum_state_error"]
        or y["maximum_state_error"] <= tol * 0.05
        for x, y in zip(refinements, refinements[1:])
    )
    criteria = (
        ("step_refinement", conv, "Two refinements reduce state error or reach tighter tolerance."),
        (
            "analytic_evolution",
            refinements[-1]["maximum_state_error"] <= tol,
            "Cayley evolution agrees with analytic amplitudes.",
        ),
        (
            "norm_conservation",
            max(r["maximum_norm_drift"] for r in refinements) <= inv,
            "Probability norm conserved throughout.",
        ),
        (
            "energy_conservation",
            max(r["maximum_energy_drift"] for r in refinements) <= inv,
            "Time-independent energy expectation conserved.",
        ),
        (
            "inverse_evolution",
            max(r["inverse_error"] for r in refinements) <= inv,
            "Reversing all steps recovers initial state.",
        ),
    )
    checks = [
        check(name, "PASS" if ok else "INCONCLUSIVE", detail) for name, ok, detail in criteria
    ]
    return (
        "SIMULATION_SUPPORTED" if all(ok for _, ok, _ in criteria) else "INCONCLUSIVE",
        checks,
        {
            "refinements": refinements,
            "terminal_excited_probability": abs(b) ** 2,
            "analytic_terminal_excited_probability": abs(exact(duration, g, d)[1]) ** 2,
        },
        rows,
    )
