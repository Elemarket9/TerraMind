"""Fully hypothetical Plant Worlds: no Earth observation, labels or external data.

A registered model is an explicit set of assumptions, not a description of
reality. Conservation feasibility and performance improvement are separate claims.
"""

from datetime import date, timedelta
from hashlib import sha256
from .invention import keys, require, exact_int
from .physics_world import check
from .worlds import definition
from .vault import canonical
from . import plant

MODEL = "plant.counterfactual-water.v1"
GENERATOR = "dream.virtual-plant-sweep.v1"
VALIDATOR = "challenger.virtual-plant-model.v1"
DOMAIN = "VIRTUAL_PLANT_WORLD"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
SCOPE = (
    "Hypothetical root-zone and bounded supply system; exact modeled water balance "
    "and conditional stress proxy. No observed rain, measured plant response, field "
    "validation or biological/therapeutic claim."
)
TRAIN = ("steady_dry", "periodic_rain", "wet_season")
HOLDOUT = (
    "long_dry_gap",
    "burst_rain",
    "alternating",
    "shallow_root",
    "hot_demand",
    "scarce_supply",
)
PROFILES = TRAIN + HOLDOUT


def protocol():
    return {"days": 180, "minimum_gain_ppm": 30000}


def validate(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(s, "days minimum_gain_ppm")
        and exact_int(s["days"], 30, 366)
        and exact_int(s["minimum_gain_ppm"], 1, 1000000),
        "Invalid virtual plant budget",
    )
    require(
        isinstance(c, dict)
        and c.get("kind") in ("conservation_feasible", "stress_free", "portable_improvement")
        and keys(c, "kind"),
        "Invalid virtual plant claim",
    )
    if c["kind"] == "portable_improvement":
        require(
            p == {"profile": "ALL", "policy": None}, "Expected frozen virtual controller search"
        )
    else:
        require(
            keys(p, "profile policy")
            and p["profile"] in PROFILES
            and plant.valid_policy(p["policy"]),
            "Invalid virtual environment or inert policy",
        )


def weather(profile, seed, days):
    """Explicit scenario generator. None of these numbers is an observation."""
    require(
        profile in PROFILES and exact_int(seed, 0, 2**63 - 1) and exact_int(days, 30, 366),
        "Invalid virtual weather",
    )
    s = plant.default_scenario()
    if profile == "shallow_root":
        s.update(soil_capacity=300, stress_threshold=150)
    if profile == "hot_demand":
        s.update(demand=65)
    if profile == "scarce_supply":
        s.update(supply_daily=1, supply_capacity=25, delivery_cap=5)
    start = date(2000, 1, 1)
    # A versioned deterministic stream, not random Earth measurements.
    seq = []
    for i in range(days):
        r = int.from_bytes(sha256(canonical([seed, profile, i])).digest()[:4], "big")
        if profile == "steady_dry":
            rain = 0 if r % 7 else 15
        elif profile == "periodic_rain":
            rain = 180 if i % 11 == 0 else r % 4
        elif profile == "wet_season":
            rain = 60 + r % 30 if i % 3 else 0
        elif profile == "long_dry_gap":
            rain = 140 if i < days // 4 or i >= 3 * days // 4 else 0
        elif profile == "burst_rain":
            rain = 380 + r % 100 if i % 19 == 0 else 0
        elif profile == "alternating":
            rain = 100 if (i // 7) % 2 else 0
        elif profile in ("shallow_root", "hot_demand"):
            rain = 85 + r % 50 if r % 5 == 0 else 0
        else:
            rain = 0
        seq.append((start + timedelta(days=i), rain))
    return s, [seq]


def generate(seed, ts):
    # First prove feasibility, not improvement, in nine imagined environments.
    q = plant.policy("adaptive", 450, 850, 7, 200)
    for f in PROFILES:
        yield definition(
            MODEL,
            {"profile": f, "policy": q},
            protocol(),
            {"kind": "conservation_feasible"},
            ts,
            seed,
        )
    # Deliberately falsifiable claim with inadequate water in a dry world.
    yield definition(
        MODEL,
        {"profile": "scarce_supply", "policy": q},
        protocol(),
        {"kind": "stress_free"},
        ts,
        seed,
    )
    yield definition(
        MODEL,
        {"profile": "ALL", "policy": None},
        protocol(),
        {"kind": "portable_improvement"},
        ts,
        seed,
    )


def run_one(w):
    p, c = w["parameters"], w["claim"]["kind"]
    s, seg = weather(p["profile"], w["seed"], w["protocol"]["days"])
    metrics, trace = plant.simulate(seg, s, p["policy"], True)
    # A second aggregate balance across the entire trace, independently of
    # the detailed transaction checks inside simulate.
    first, last = trace[0], trace[-1]
    soil_correct = first["root_start"] + sum(x["rain"] + x["irrigation"] for x in trace) == last[
        "root_end"
    ] + sum(x["rain_drainage"] + x["irrigation_drainage"] + x["uptake"] for x in trace)
    supply_correct = first["supply_start"] + sum(x["supply_inflow"] for x in trace) == last[
        "supply_end"
    ] + sum(x["supply_overflow"] + x["irrigation"] for x in trace)
    require(soil_correct and supply_correct, "Counterfactual aggregate water balance violated")
    checks = [
        check(
            "mass_balance",
            "PASS",
            "Root and supply flows match the independently summed virtual trace.",
        ),
        check("model_domain", "PASS", "All modeled transitions are bounded; no observation input."),
    ]
    if c == "stress_free":
        ok = metrics["unmet"] == 0
        checks.append(
            check(
                "stress_free",
                "PASS" if ok else "FAIL",
                "The proposed zero-unmet-demand claim is checked against every generated day.",
            )
        )
        verdict = "SIMULATION_SUPPORTED" if ok else "CONTRADICTED_IN_SCOPE"
    else:
        verdict = "SIMULATION_SUPPORTED"
    return (
        verdict,
        checks,
        {
            "profile": p["profile"],
            "scenario": s,
            "policy": p["policy"],
            "metrics": metrics,
            "claim_scope": c,
        },
        trace,
    )


def comparison_pass(m, b):
    return (
        m["unmet"] <= b["unmet"]
        and m["stress_days"] <= b["stress_days"]
        and m["max_stress_run"] <= b["max_stress_run"]
        and m["irrigation"] <= b["irrigation"]
        and m["drainage"] <= b["drainage"]
    )


def score(w, profiles, policies):
    rows = []
    gates = {canonical(p): [] for p in policies}
    for profile in profiles:
        s, seg = weather(profile, w["seed"], w["protocol"]["days"])
        comparisons = [
            {"policy": q, "metrics": plant.simulate(seg, s, q)[0]} for q in plant.baselines()
        ]
        b = min(comparisons, key=lambda x: (plant.rank(x["metrics"]), canonical(x["policy"])))
        rows.append({"profile": profile, "baseline_search": comparisons})
        for p in policies:
            m, _ = plant.simulate(seg, s, p)
            ok = comparison_pass(m, b["metrics"])
            row = {
                "profile": profile,
                "candidate": p,
                "metrics": m,
                "baseline": b,
                "no_regression": ok,
            }
            rows.append(row)
            gates[canonical(p)].append(row)
    return rows, gates


def meets(rows, gain):
    base = sum(r["baseline"]["metrics"]["unmet"] for r in rows)
    current = sum(r["metrics"]["unmet"] for r in rows)
    return (
        bool(rows)
        and all(r["no_regression"] for r in rows)
        and base > 0
        and (base - current) * 1000000 >= base * gain
    )


def search(w):
    p = plant.candidates(w["seed"])
    gain = w["protocol"]["minimum_gain_ppm"]
    rows, scored = score(w, TRAIN, p)
    candidates = [
        (sum(x["metrics"]["unmet"] for x in r), k, r[0]["candidate"])
        for k, r in scored.items()
        if len(r) == len(TRAIN) and meets(r, gain)
    ]
    selected = min(candidates)[2] if candidates else None
    # A prespecified negative-control diagnostic if screening has no survivor.
    evaluated = selected or p[0]
    other, gates = score(w, HOLDOUT, [evaluated])
    rows += other
    no_regression = all(r["no_regression"] for r in gates[canonical(evaluated)])
    holdout_ok = meets(gates[canonical(evaluated)], gain)
    passed = selected is not None and holdout_ok
    checks = [
        check(
            "all_virtual_designs",
            "PASS",
            "Every frozen controller is evaluated on the three fictional training worlds.",
        ),
        check(
            "scope", "PASS", "All nine environments are hypothetical and no dataset is required."
        ),
        check(
            "training_improvement",
            "PASS" if selected else "FAIL",
            "Candidate must beat strong matched policies with no regression.",
        ),
        check(
            "counterfactual_confirmation",
            "PASS" if passed else "FAIL",
            "Only a frozen screen winner may pass all six further environments.",
        ),
    ]
    return (
        "SIMULATION_SUPPORTED" if passed else "CONTRADICTED_IN_SCOPE",
        checks,
        {
            "candidates": len(p),
            "training_worlds": len(TRAIN),
            "confirmation_worlds": len(HOLDOUT),
            "screen_survivors": len(candidates),
            "selected": selected,
            "evaluated": evaluated,
            "confirmation_role": "selected_candidate" if selected else "negative_control",
            "confirmation_no_regression": no_regression,
            "confirmation_improvement": holdout_ok,
        },
        rows,
    )


def challenge(w):
    return search(w) if w["claim"]["kind"] == "portable_improvement" else run_one(w)
