"""Abstract closed marine trophic inventory, no species or intervention design."""

from __future__ import annotations
import math
from .invention import exact_int, keys, require
from .physics_world import check
from .vault import canonical, digest
from .worlds import definition, number

MODEL = "marine.closed-trophic-cycle.v1"
GENERATOR = "dream.marine-inventory-sweep.v1"
VALIDATOR = "challenger.marine-uniformization.v1"
DOMAIN = "MARINE_ECOSYSTEMS"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
SCOPE = (
    "Abstract closed normalized resource, biomass and recycled-material inventories "
    "with first-order transfer rates. Not a calibrated deep-sea food web, species, "
    "biological growth or real-world ecosystem intervention model."
)


def defaults():
    return {"uptake_rate": 0.5, "recycling_rate": 0.3, "turnover_rate": 0.7, "duration": 2.0}


def protocol():
    return {"steps": 128, "state_tolerance": 0.005, "inventory_tolerance": 1e-9}


def validate(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(p, "uptake_rate recycling_rate turnover_rate duration")
        and all(number(p[k], 0.05, 2) for k in ("uptake_rate", "recycling_rate", "turnover_rate"))
        and number(p["duration"], 0.1, 5),
        "Invalid abstract inventory parameters",
    )
    require(
        keys(s, "steps state_tolerance inventory_tolerance")
        and exact_int(s["steps"], 16, 2048)
        and number(s["state_tolerance"], 1e-9, 0.02)
        and number(s["inventory_tolerance"], 1e-12, 1e-6),
        "Invalid inventory protocol",
    )
    require(c == {"kind": "inventory_agreement"}, "Unsupported marine inventory claim")


def generate(seed, ts):
    claim = {"kind": "inventory_agreement"}
    base = definition(MODEL, defaults(), protocol(), claim, ts, seed)
    yield base
    parent = digest(canonical(base))
    for change in sorted(
        (
            {"uptake_rate": 0.1},
            {"recycling_rate": 0.1},
            {"turnover_rate": 1.5},
            {"uptake_rate": 1.5, "recycling_rate": 1.2},
        ),
        key=lambda p: digest(canonical([seed, p])),
    ):
        yield definition(MODEL, {**defaults(), **change}, protocol(), claim, ts, seed, parent)


def step(state, rates, dt):
    resource, biomass, recycled = state
    uptake, turnover, recycle = (
        rates[0] * resource * dt,
        rates[1] * biomass * dt,
        rates[2] * recycled * dt,
    )
    return resource - uptake + recycle, biomass - turnover + uptake, recycled - recycle + turnover


def uniformized(t, rates):
    # Uniformization of a finite continuous-time Markov transfer generator.
    # A stochastic transition matrix (I+Q/lambda) is independently applied
    # to the state; Poisson weights give exp(tQ) with a bounded residual.
    lam = max(rates)
    mean = t * lam
    weight = math.exp(-mean)
    state = (1.0, 0.0, 0.0)
    uptake, turnover, recycle = (rate / lam for rate in rates)
    transition = (
        (1 - uptake, 0.0, recycle),
        (uptake, 1 - turnover, 0.0),
        (0.0, turnover, 1 - recycle),
    )
    result = [weight, 0.0, 0.0]
    mass = weight
    tail = 1.0
    for k in range(1, 128):
        # Independent matrix application; do not call the time-step solver.
        state = tuple(math.fsum(a * b for a, b in zip(row, state)) for row in transition)
        weight *= mean / k
        mass += weight
        for i, v in enumerate(state):
            result[i] += weight * v
        if k > mean:
            # All later Poisson terms have successively smaller ratios.
            tail = weight * mean / (k + 1) / (1 - mean / (k + 2))
            if tail < 1e-17:
                break
    return tuple(result), max(tail, abs(1 - mass))


def challenge(w):
    p, s = w["parameters"], w["protocol"]
    rates = (p["uptake_rate"], p["turnover_rate"], p["recycling_rate"])
    duration = p["duration"]
    refs = []
    rows = []
    for factor in (1, 2, 4):
        n = s["steps"] * factor
        h = duration / n
        if max(rates) * h > 1:
            return (
                "INCONCLUSIVE",
                [
                    check(
                        "nonnegative_step",
                        "INCONCLUSIVE",
                        "Transfer step exceeds positivity bound.",
                    )
                ],
                {},
                [],
            )
        state = (1.0, 0.0, 0.0)
        max_error = max_mass_error = max_tail = max_negative = 0.0
        for i in range(n + 1):
            if i == n or i % max(1, n // 32) == 0:
                reference, tail = uniformized(i * h, rates)
                max_tail = max(max_tail, tail)
                max_error = max(max_error, max(abs(a - b) for a, b in zip(state, reference)))
                if factor == 4:
                    rows.append(
                        {
                            "time": i * h,
                            "inventory": list(state),
                            "independent_inventory": list(reference),
                            "evidence_kind": EVIDENCE_KIND,
                        }
                    )
            max_mass_error = max(max_mass_error, abs(math.fsum(state) - 1))
            max_negative = max(max_negative, -min(state))
            if i < n:
                state = step(state, rates, h)
        refs.append(
            {
                "steps": n,
                "maximum_sample_error": max_error,
                "maximum_inventory_error": max_mass_error,
                "maximum_negative_inventory": max_negative,
                "maximum_poisson_tail": max_tail,
            }
        )
    tol, inv = s["state_tolerance"], s["inventory_tolerance"]
    converged = all(
        y["maximum_sample_error"] <= 0.65 * x["maximum_sample_error"]
        or y["maximum_sample_error"] <= tol * 0.05
        for x, y in zip(refs, refs[1:])
    )
    criteria = (
        (
            "step_refinement",
            converged,
            "Time refinements reduce error against uniformized transfer solution.",
        ),
        (
            "independent_solution",
            refs[-1]["maximum_sample_error"] <= tol
            and max(x["maximum_poisson_tail"] for x in refs) <= inv,
            "Sampled numerical states agree with independent Poisson-weighted transfer solution.",
        ),
        (
            "inventory_conservation",
            max(x["maximum_inventory_error"] for x in refs) <= inv,
            "Closed total inventory is conserved.",
        ),
        (
            "nonnegative_inventory",
            max(x["maximum_negative_inventory"] for x in refs) <= inv,
            "All compartments remain nonnegative.",
        ),
    )
    checks = [
        check(name, "PASS" if ok else "INCONCLUSIVE", detail) for name, ok, detail in criteria
    ]
    return (
        "SIMULATION_SUPPORTED" if all(ok for _, ok, _ in criteria) else "INCONCLUSIVE",
        checks,
        {"refinements": refs, "terminal_inventory": list(state)},
        rows,
    )
