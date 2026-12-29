"""Special-relativistic inertial clocks: invariant and inverse-transform checks."""

from __future__ import annotations
from decimal import Decimal, localcontext
import math
from .invention import keys, require
from .physics_world import check
from .vault import canonical, digest
from .worlds import definition, number

MODEL = "spacetime.inertial-clock.v1"
GENERATOR = "dream.inertial-clock-sweep.v1"
VALIDATOR = "challenger.lorentz-clock-invariance.v1"
DOMAIN = "SPACETIME"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
SCOPE = (
    "Flat spacetime, inertial clocks, one spatial coordinate and c=1 normalized "
    "units. No gravity, acceleration, time travel, or empirical clock measurement."
)


def defaults():
    return {"velocity_fraction_c": 0.5, "coordinate_elapsed": 10.0}


def protocol():
    return {"relative_tolerance": 1e-10}


def validate(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(p, "velocity_fraction_c coordinate_elapsed")
        and number(p["velocity_fraction_c"], -0.95, 0.95)
        and number(p["coordinate_elapsed"], 0.1, 1000),
        "Invalid inertial clock parameters",
    )
    require(
        keys(s, "relative_tolerance") and number(s["relative_tolerance"], 1e-13, 1e-6),
        "Invalid clock comparison margin",
    )
    require(
        c == {"kind": "clock_agreement"}
        or (
            keys(c, "kind lower upper")
            and c["kind"] == "proper_time_ratio_interval"
            and number(c["lower"], 0, 1)
            and number(c["upper"], 0, 1)
            and c["lower"] < c["upper"]
        ),
        "Unsupported clock claim",
    )


def generate(seed, ts):
    claim = {"kind": "clock_agreement"}
    base = definition(MODEL, defaults(), protocol(), claim, ts, seed)
    yield base
    parent = digest(canonical(base))
    for beta in sorted((0.0, -0.5, 0.8, 0.95), key=lambda v: digest(canonical([seed, v]))):
        yield definition(
            MODEL, {**defaults(), "velocity_fraction_c": beta}, protocol(), claim, ts, seed, parent
        )


def challenge(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    beta, t = p["velocity_fraction_c"], p["coordinate_elapsed"]
    gamma = 1 / math.sqrt((1 - beta) * (1 + beta))
    x = beta * t
    boosted_t = gamma * (t - beta * x)
    boosted_x = gamma * (x - beta * t)
    # Independent high-precision proper-time calculation from invariant interval.
    with localcontext() as ctx:
        ctx.prec = 60
        dt, dx = Decimal(str(t)), Decimal(str(beta)) * Decimal(str(t))
        reference = float((dt * dt - dx * dx).sqrt())
    inverse_t = gamma * (boosted_t + beta * boosted_x)
    inverse_x = gamma * (boosted_x + beta * boosted_t)
    rel = max(abs(boosted_t - reference), abs(boosted_x)) / t
    inverse = max(abs(inverse_t - t), abs(inverse_x - x)) / t
    invariant = abs((boosted_t**2 - boosted_x**2) - reference**2) / t**2
    rapidity = math.atanh(beta)
    rapidity_error = abs(1 / math.cosh(rapidity) - reference / t)
    tol = s["relative_tolerance"]
    criteria = (
        (
            "proper_time",
            rel <= tol,
            "Boost to the comoving frame agrees with high-precision interval.",
        ),
        (
            "inverse_boost",
            inverse <= tol,
            "Inverse Lorentz transformation recovers the original events.",
        ),
        (
            "interval_invariance",
            invariant <= tol,
            "Timelike interval is unchanged by the transform.",
        ),
        (
            "rapidity_crosscheck",
            rapidity_error <= tol,
            "Independent hyperbolic parameterization agrees.",
        ),
    )
    checks = [
        check(name, "PASS" if ok else "INCONCLUSIVE", detail) for name, ok, detail in criteria
    ]
    verdict = "SIMULATION_SUPPORTED" if all(ok for _, ok, _ in criteria) else "INCONCLUSIVE"
    ratio = reference / t
    if c["kind"] == "proper_time_ratio_interval" and verdict == "SIMULATION_SUPPORTED":
        if ratio + tol < c["lower"] or ratio - tol > c["upper"]:
            verdict, status = "CONTRADICTED_IN_SCOPE", "FAIL"
        elif c["lower"] <= ratio - tol and ratio + tol <= c["upper"]:
            status = "PASS"
        else:
            verdict, status = "INCONCLUSIVE", "INCONCLUSIVE"
        checks.append(
            check(
                "registered_ratio",
                status,
                "Proper-time ratio with declared numerical margin compared with interval.",
            )
        )
    rows = [
        {
            "coordinate_time": t,
            "coordinate_position": x,
            "comoving_time": boosted_t,
            "comoving_position": boosted_x,
            "evidence_kind": EVIDENCE_KIND,
        }
    ]
    return (
        verdict,
        checks,
        {
            "proper_time": reference,
            "proper_time_ratio": ratio,
            "lorentz_factor": gamma,
            "proper_time_error": rel,
            "inverse_error": inverse,
            "interval_error": invariant,
            "rapidity_error": rapidity_error,
        },
        rows,
    )
