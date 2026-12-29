"""Finite statistical matter: independent enumeration of a two-level ensemble."""

from __future__ import annotations
import math
from .invention import exact_int, keys, require
from .physics_world import check
from .vault import canonical, digest
from .worlds import definition, number

MODEL = "matter.two-level-ensemble.v1"
GENERATOR = "dream.two-level-ensemble-sweep.v1"
VALIDATOR = "challenger.two-level-enumeration.v1"
DOMAIN = "MATTER"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
SCOPE = (
    "Finite independent two-level degrees of freedom in thermal equilibrium, "
    "dimensionless energy gap and inverse temperature. No real chemical or material prediction."
)


def defaults():
    return {"sites": 12, "inverse_temperature_gap": 1.0}


def protocol():
    return {"tolerance": 1e-10}


def validate(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(p, "sites inverse_temperature_gap")
        and exact_int(p["sites"], 2, 16)
        and number(p["inverse_temperature_gap"], 0, 20),
        "Invalid finite ensemble parameters",
    )
    require(
        keys(s, "tolerance") and number(s["tolerance"], 1e-13, 1e-6), "Invalid ensemble tolerance"
    )
    require(c == {"kind": "equilibrium_agreement"}, "Unsupported ensemble claim")


def generate(seed, ts):
    claim = {"kind": "equilibrium_agreement"}
    base = definition(MODEL, defaults(), protocol(), claim, ts, seed)
    yield base
    parent = digest(canonical(base))
    for gap in sorted((0.0, 0.25, 3.0, 10.0), key=lambda g: digest(canonical([seed, g]))):
        yield definition(
            MODEL,
            {**defaults(), "inverse_temperature_gap": gap},
            protocol(),
            claim,
            ts,
            seed,
            parent,
        )


def challenge(w):
    n, gap = w["parameters"]["sites"], w["parameters"]["inverse_temperature_gap"]
    tol = w["protocol"]["tolerance"]
    counts = [0] * (n + 1)
    # Enumerate all microstates, independently of the analytic binomial weights.
    for state in range(1 << n):
        counts[state.bit_count()] += 1
    weights = [count * math.exp(-gap * k) for k, count in enumerate(counts)]
    partition = math.fsum(weights)
    probabilities = [weight / partition for weight in weights]
    expectation = math.fsum(k * p for k, p in enumerate(probabilities))
    variance = math.fsum((k - expectation) ** 2 * p for k, p in enumerate(probabilities))
    z = math.exp(-gap)
    p = z / (1 + z)
    analytic = [math.comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(n + 1)]
    partition_error = abs(math.log(partition) - n * math.log1p(z))
    distribution_error = max(abs(a - b) for a, b in zip(probabilities, analytic))
    criteria = (
        (
            "microstate_count",
            sum(counts) == 1 << n and counts == [math.comb(n, k) for k in range(n + 1)],
            "Every enumerated microstate belongs to an exact degeneracy class.",
        ),
        (
            "partition_function",
            partition_error <= tol,
            "Enumerated partition agrees with independent factorization.",
        ),
        (
            "probability_distribution",
            distribution_error <= tol and abs(math.fsum(probabilities) - 1) <= tol,
            "Normalized distribution agrees with the analytic independent-site law.",
        ),
        (
            "energy_moments",
            abs(expectation - n * p) <= tol * n and abs(variance - n * p * (1 - p)) <= tol * n,
            "Enumerated mean and fluctuation agree with analytic moments.",
        ),
    )
    checks = [
        check(name, "PASS" if ok else "INCONCLUSIVE", detail) for name, ok, detail in criteria
    ]
    rows = [
        {
            "excited_sites": k,
            "microstates": counts[k],
            "probability": probabilities[k],
            "analytic_probability": analytic[k],
            "evidence_kind": EVIDENCE_KIND,
        }
        for k in range(n + 1)
    ]
    return (
        "SIMULATION_SUPPORTED" if all(ok for _, ok, _ in criteria) else "INCONCLUSIVE",
        checks,
        {
            "microstates": sum(counts),
            "mean_excited_sites": expectation,
            "variance_excited_sites": variance,
            "log_partition": math.log(partition),
            "partition_error": partition_error,
            "distribution_error": distribution_error,
        },
        rows,
    )
