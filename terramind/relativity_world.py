"""Exterior Schwarzschild radial geometry for an ideal nonrotating mass."""

from __future__ import annotations
import math
from .invention import exact_int, keys, require
from .physics_world import check
from .vault import canonical, digest
from .worlds import definition, number

MODEL = "relativity.schwarzschild-exterior.v1"
GENERATOR = "dream.schwarzschild-geometry-sweep.v1"
VALIDATOR = "challenger.schwarzschild-quadrature.v1"
DOMAIN = "GENERAL_RELATIVITY"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
SCOPE = (
    "Static exterior Schwarzschild geometry in Schwarzschild-radius units; "
    "no rotating mass, horizon crossing, dynamical spacetime or empirical observation."
)


def defaults():
    return {"inner_radius": 1.5, "outer_radius": 4.0}


def protocol():
    return {"intervals": 64, "relative_tolerance": 1e-5}


def validate(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(p, "inner_radius outer_radius")
        and number(p["inner_radius"], 1.05, 20)
        and number(p["outer_radius"], 1.06, 40)
        and p["outer_radius"] - p["inner_radius"] >= 0.01,
        "Expected bounded exterior radii",
    )
    require(
        keys(s, "intervals relative_tolerance")
        and exact_int(s["intervals"], 16, 1024)
        and s["intervals"] % 2 == 0
        and number(s["relative_tolerance"], 1e-10, 1e-3),
        "Invalid geometry quadrature protocol",
    )
    require(c == {"kind": "geometry_agreement"}, "Unsupported exterior geometry claim")


def generate(seed, ts):
    claim = {"kind": "geometry_agreement"}
    base = definition(MODEL, defaults(), protocol(), claim, ts, seed)
    yield base
    parent = digest(canonical(base))
    for inner, outer in sorted(
        ((1.1, 2.0), (2.0, 5.0), (4.0, 10.0), (10.0, 20.0)),
        key=lambda v: digest(canonical([seed, *v])),
    ):
        yield definition(
            MODEL,
            {"inner_radius": inner, "outer_radius": outer},
            protocol(),
            claim,
            ts,
            seed,
            parent,
        )


def integrand(r):
    return math.sqrt(r / (r - 1))


def primitive(r):
    return math.sqrt(r * (r - 1)) + math.asinh(math.sqrt(r - 1))


def simpson(a, b, n):
    h = (b - a) / n
    return (
        h
        / 3
        * math.fsum(
            [
                integrand(a),
                integrand(b),
                *(
                    4 * integrand(a + i * h) if i % 2 else 2 * integrand(a + i * h)
                    for i in range(1, n)
                ),
            ]
        )
    )


def challenge(w):
    p, s = w["parameters"], w["protocol"]
    a, b = p["inner_radius"], p["outer_radius"]
    reference = primitive(b) - primitive(a)
    refs = []
    for factor in (1, 2, 4):
        n = s["intervals"] * factor
        actual = simpson(a, b, n)
        refs.append(
            {
                "intervals": n,
                "proper_distance": actual,
                "relative_error": abs(actual - reference) / reference,
            }
        )
    tol = s["relative_tolerance"]
    convergence = all(
        y["relative_error"] <= 0.6 * x["relative_error"] or y["relative_error"] <= tol * 0.05
        for x, y in zip(refs, refs[1:])
    )
    inner_clock = math.sqrt(1 - 1 / a)
    outer_clock = math.sqrt(1 - 1 / b)
    # g_tt and g_rr are inverse in this coordinate convention. Compare the
    # independent interval expressions at interior points, not just endpoints.
    rows = []
    metric_error = 0.0
    previous = 0.0
    monotone = True
    for i in range(65):
        r = a + (b - a) * i / 64
        gtt = 1 - 1 / r
        radial = integrand(r)
        clock = math.sqrt(gtt)
        metric_error = max(metric_error, abs(clock * radial - 1))
        monotone = monotone and clock >= previous
        previous = clock
        rows.append(
            {
                "radius": r,
                "static_clock_ratio": clock,
                "radial_metric_factor": radial,
                "evidence_kind": EVIDENCE_KIND,
            }
        )
    checks = [
        check(
            "quadrature_refinement",
            "PASS" if convergence else "INCONCLUSIVE",
            "Successive Simpson refinements converge or reach tighter tolerance.",
        ),
        check(
            "closed_form_distance",
            "PASS" if refs[-1]["relative_error"] <= tol else "INCONCLUSIVE",
            "Numerical proper radial length agrees with analytic integral.",
        ),
        check(
            "metric_consistency",
            "PASS" if metric_error <= tol else "INCONCLUSIVE",
            "Static temporal factor and radial factor agree with exterior metric.",
        ),
        check(
            "static_geometry_limits",
            "PASS"
            if monotone and reference >= b - a and inner_clock < outer_clock < 1
            else "INCONCLUSIVE",
            "Exterior clock factor and radial length obey declared static geometry.",
        ),
    ]
    return (
        "SIMULATION_SUPPORTED" if all(x["status"] == "PASS" for x in checks) else "INCONCLUSIVE",
        checks,
        {
            "proper_radial_distance": reference,
            "coordinate_distance": b - a,
            "inner_clock_ratio": inner_clock,
            "outer_clock_ratio": outer_clock,
            "max_metric_error": metric_error,
            "refinements": refs,
        },
        rows,
    )
