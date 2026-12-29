"""Virtual mineral-inspired inert material systems, not pharmaceutical chemistry.

Abstract particles and material archetypes deliberately have no mapping to
actual mineral compositions, hazardous substances or biological targets.
"""

from itertools import product
from hashlib import sha256
from .invention import require, keys, exact_int
from .worlds import definition
from .physics_world import check
from .vault import canonical

MODEL = "materials.virtual-mineral-capture.v1"
GENERATOR = "dream.mineral-material-layout.v1"
VALIDATOR = "challenger.material-conservation.v1"
DOMAIN = "MINERALS_AND_MATERIALS"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
SCOPE = (
    "Abstract nonreactive particle-retention barrier in fictional environments; "
    "no chemical composition, treatment, drinking-water safety or real mineral-property claim."
)
# Capacity is shared and fixed; properties are dimensionless hypotheticals.
ARCHETYPES = ((800, 400, 3), (450, 950, 2), (650, 750, 4), (300, 990, 1))
CAPACITY = 120
TRAIN = ("steady", "pulsed", "fluctuating")
HOLDOUT = ("sudden_load", "disturbance", "quiet", "persistent_load", "alternating", "long_tail")
PROFILES = TRAIN + HOLDOUT


def protocol():
    return {"steps": 90, "minimum_gain_ppm": 30000}


def valid_design(d):
    return (
        isinstance(d, list) and len(d) == 4 and all(exact_int(x, 0, len(ARCHETYPES) - 1) for x in d)
    )


def validate(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(s, "steps minimum_gain_ppm")
        and exact_int(s["steps"], 30, 365)
        and exact_int(s["minimum_gain_ppm"], 1, 1000000),
        "Invalid materials experiment budget",
    )
    require(
        keys(c, "kind") and c["kind"] in ("feasibility", "zero_emission", "portable_improvement"),
        "Invalid materials research claim",
    )
    if c["kind"] == "portable_improvement":
        require(
            p == {"profile": "ALL", "design": None}, "Expected complete virtual layout campaign"
        )
    else:
        require(
            keys(p, "profile design") and p["profile"] in PROFILES and valid_design(p["design"]),
            "Invalid inert material design",
        )


def designs(seed):
    return sorted(
        [list(d) for d in product(range(4), repeat=4) if len(set(d)) >= 3],
        key=lambda d: sha256(canonical([seed, d])).hexdigest(),
    )


def baselines():
    # All arrangements of one or two abstract types, on identical total capacity.
    return [list(d) for d in product(range(4), repeat=4) if len(set(d)) <= 2]


def inputs(profile, seed, steps):
    require(
        profile in PROFILES and exact_int(seed, 0, 2**63 - 1) and exact_int(steps, 30, 365),
        "Invalid fictional material environment",
    )
    stream = []
    for i in range(steps):
        r = int.from_bytes(sha256(canonical([seed, profile, i])).digest()[:4], "big")
        if profile == "steady":
            n, z = 8, 50
        elif profile == "pulsed":
            n, z = (40 if i % 8 == 0 else 2), 100
        elif profile == "fluctuating":
            n, z = 3 + r % 15, r % 250
        elif profile == "sudden_load":
            n, z = (100 if steps // 3 <= i < steps // 3 + 3 else 3), 200
        elif profile == "disturbance":
            n, z = 5, (1000 if i % 9 == 0 else 80)
        elif profile == "quiet":
            n, z = 0, 0
        elif profile == "persistent_load":
            n, z = 28, 125
        elif profile == "alternating":
            n, z = (3 if i % 2 else 7), (20 if i % 2 else 900)
        else:
            n, z = (22 if i < steps // 3 else 0), (600 if i >= steps // 3 else 20)
        stream.append((n, z))
    return stream


def audit_stage(row, archetype, old, entering, disturbance):
    require(
        keys(row, "stage initial incoming disturbance released retained outgoing final")
        and all(exact_int(x, 0, 10**9) for x in row.values()),
        "Invalid material ledger record",
    )
    require(
        row["initial"] == old and row["incoming"] == entering and row["disturbance"] == disturbance,
        "Material ledger input mismatch",
    )
    caprate, retention, _ = ARCHETYPES[archetype]
    release = (old * disturbance * (1000 - retention)) // 1000000
    room = CAPACITY - (old - release)
    captured = min(entering * caprate // 1000, room)
    require(
        0 <= row["final"] <= CAPACITY
        and row["released"] == release
        and row["retained"] == captured
        and row["outgoing"] == entering - captured + release
        and row["final"] == old - release + captured,
        "Independent material transition mismatch",
    )
    require(old + entering == row["final"] + row["outgoing"], "Abstract mass conservation mismatch")


def simulate(stream, design, trace=False):
    require(valid_design(design), "Unsupported material layout")
    states = [0] * len(design)
    rows = []
    totals = {
        "incoming": 0,
        "outgoing": 0,
        "released_total": 0,
        "maximum_outgoing": 0,
        "maximum_release": 0,
        "steps": 0,
        "resistance_proxy": sum(ARCHETYPES[x][2] for x in design),
    }
    for i, (n, z) in enumerate(stream):
        require(
            exact_int(n, 0, 100000) and exact_int(z, 0, 1000), "Invalid abstract particle input"
        )
        current = n
        initial_total = sum(states)
        released_sum = 0
        stages = []
        for index, k in enumerate(design):
            old = states[index]
            rate, retention, _ = ARCHETYPES[k]
            released = old * (1000 - retention) * z // 1000000
            remaining = old - released
            captured = min(CAPACITY - remaining, current * rate // 1000)
            final = remaining + captured
            outgoing = current - captured + released
            row = {
                "stage": index,
                "initial": old,
                "incoming": current,
                "disturbance": z,
                "released": released,
                "retained": captured,
                "outgoing": outgoing,
                "final": final,
            }
            audit_stage(row, k, old, current, z)
            states[index] = final
            current = outgoing
            released_sum += released
            if trace:
                stages.append(row)
        require(
            initial_total + n == sum(states) + current, "Full system mass conservation violated"
        )
        totals["incoming"] += n
        totals["outgoing"] += current
        totals["released_total"] += released_sum
        totals["maximum_outgoing"] = max(totals["maximum_outgoing"], current)
        totals["maximum_release"] = max(totals["maximum_release"], released_sum)
        totals["steps"] += 1
        if trace:
            rows.append(
                {
                    "step": i,
                    "input": n,
                    "disturbance": z,
                    "output": current,
                    "stored": sum(states),
                    "stages": stages,
                }
            )
    totals["stored"] = sum(states)
    require(
        totals["incoming"] == totals["outgoing"] + totals["stored"],
        "Aggregate particle conservation violated",
    )
    return totals, rows


def generate(seed, ts):
    for profile in PROFILES:
        yield definition(
            MODEL,
            {"profile": profile, "design": [0, 1, 2, 3]},
            protocol(),
            {"kind": "feasibility"},
            ts,
            seed,
        )
    yield definition(
        MODEL,
        {"profile": "persistent_load", "design": [0, 1, 2, 3]},
        protocol(),
        {"kind": "zero_emission"},
        ts,
        seed,
    )
    yield definition(
        MODEL,
        {"profile": "ALL", "design": None},
        protocol(),
        {"kind": "portable_improvement"},
        ts,
        seed,
    )


def rank(m):
    return (
        m["outgoing"],
        m["maximum_outgoing"],
        m["maximum_release"],
        m["released_total"],
        m["resistance_proxy"],
    )


def compare(m, b):
    return (
        m["outgoing"] <= b["outgoing"]
        and m["maximum_outgoing"] <= b["maximum_outgoing"]
        and m["maximum_release"] <= b["maximum_release"]
        and m["released_total"] <= b["released_total"]
        and m["resistance_proxy"] <= b["resistance_proxy"]
    )


def score(w, profiles, options):
    rows = []
    groups = {canonical(o): [] for o in options}
    for profile in profiles:
        seq = inputs(profile, w["seed"], w["protocol"]["steps"])
        existing = [{"design": d, "metrics": simulate(seq, d)[0]} for d in baselines()]
        rows.append({"profile": profile, "baselines": existing})
        for d in options:
            m, _ = simulate(seq, d)
            eligible = [
                b for b in existing if b["metrics"]["resistance_proxy"] <= m["resistance_proxy"]
            ]
            require(bool(eligible), "No same-resource comparison")
            best = min(eligible, key=lambda b: (rank(b["metrics"]), canonical(b["design"])))
            row = {
                "profile": profile,
                "design": d,
                "metrics": m,
                "baseline": best,
                "no_regression": compare(m, best["metrics"]),
            }
            rows.append(row)
            groups[canonical(d)].append(row)
    return rows, groups


def meets(rows, gain):
    base = sum(r["baseline"]["metrics"]["outgoing"] for r in rows)
    emitted = sum(r["metrics"]["outgoing"] for r in rows)
    return (
        bool(rows)
        and base > 0
        and all(r["no_regression"] for r in rows)
        and (base - emitted) * 1000000 >= base * gain
    )


def challenge(w):
    p = w["parameters"]
    kind = w["claim"]["kind"]
    steps = w["protocol"]["steps"]
    if kind != "portable_improvement":
        seq = inputs(p["profile"], w["seed"], steps)
        m, rows = simulate(seq, p["design"], True)
        require(
            sum(r["input"] for r in rows) == sum(r["output"] for r in rows) + rows[-1]["stored"],
            "Independent whole-system mass verification failed",
        )
        checks = [
            check(
                "mass_balance",
                "PASS",
                "Independent stage and aggregate abstract particle balances agree.",
            ),
            check(
                "model_scope",
                "PASS",
                "No real materials, toxicity, biological or water-safety claims.",
            ),
        ]
        verdict = "SIMULATION_SUPPORTED"
        if kind == "zero_emission":
            ok = m["outgoing"] == 0
            checks.append(
                check(
                    "zero_emission",
                    "PASS" if ok else "FAIL",
                    "Every output is counted, including releases and capacity overflow.",
                )
            )
            if not ok:
                verdict = "CONTRADICTED_IN_SCOPE"
        return (
            verdict,
            checks,
            {"profile": p["profile"], "design": p["design"], "claim_scope": kind, "metrics": m},
            rows,
        )
    options = designs(w["seed"])
    gain = w["protocol"]["minimum_gain_ppm"]
    rows, groups = score(w, TRAIN, options)
    winners = [
        (sum(r["metrics"]["outgoing"] for r in group), k, group[0]["design"])
        for k, group in groups.items()
        if len(group) == len(TRAIN) and meets(group, gain)
    ]
    winner = min(winners)[2] if winners else None
    selected = winner or options[0]
    later, confirmed = score(w, HOLDOUT, [selected])
    rows += later
    passes = winner is not None and meets(confirmed[canonical(selected)], gain)
    checks = [
        check(
            "frozen_search",
            "PASS",
            "All mixed four-stage candidates compared with every simple one/two-type layout under candidate resistance budget.",
        ),
        check(
            "training_improvement",
            "PASS" if winner else "FAIL",
            "No regression on emission, released particles or resistance and at least the frozen improvement.",
        ),
        check(
            "virtual_holdout",
            "PASS" if passes else "FAIL",
            "Only an actual training winner can pass the six further hypothetical environments.",
        ),
    ]
    return (
        "SIMULATION_SUPPORTED" if passes else "CONTRADICTED_IN_SCOPE",
        checks,
        {
            "candidates": len(options),
            "baseline_designs": len(baselines()),
            "training_environments": len(TRAIN),
            "confirmation_environments": len(HOLDOUT),
            "screen_survivors": len(winners),
            "selected": winner,
            "evaluated": selected,
            "evaluation_role": "selected_candidate" if winner else "negative_control",
        },
        rows,
    )
