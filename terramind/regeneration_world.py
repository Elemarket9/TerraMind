"""Regeneration-inspired repair of an inert grid.

No actual cells, genes, molecules, biological pathways, intervention doses,
or experimental protocols. This is a virtual system analogy to investigate
beneficial recovery without capacity violations or uncontrolled creation.
"""

from hashlib import sha256
from itertools import product
from .worlds import definition
from .physics_world import check
from .invention import require, keys, exact_int
from .vault import canonical

MODEL = "repair.virtual-regeneration-grid.v1"
GENERATOR = "dream.regeneration-inspired-repair.v1"
VALIDATOR = "challenger.bounded-repair.v1"
DOMAIN = "REGENERATION_INSPIRED_SYSTEMS"
LANE = "SIMULATION"
EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
SCOPE = (
    "Inert fixed-capacity grid repair under abstract damage and maintenance resource constraints; "
    "no cell behavior, disease treatment, clinical or wet-lab prediction."
)
SIDE = 8
SIZE = SIDE * SIDE
TRAIN = ("central_damage", "scattered_damage", "boundary_damage")
HOLDOUT = (
    "repeated_shock",
    "resource_scarcity",
    "moving_damage",
    "dense_cluster",
    "quiet",
    "fragmented",
)
PROFILES = TRAIN + HOLDOUT
BASELINES = (
    {"mode": "scan", "old": 0, "near": 0, "parity": 0},
    {"mode": "reverse", "old": 0, "near": 0, "parity": 0},
    {"mode": "oldest", "old": 0, "near": 0, "parity": 0},
    {"mode": "boundary", "old": 0, "near": 0, "parity": 0},
    {"mode": "isolated", "old": 0, "near": 0, "parity": 0},
)


def protocol():
    return {"steps": 60, "minimum_gain_ppm": 30000}


def policy_valid(p):
    return (
        keys(p, "mode old near parity")
        and p["mode"] in ("scan", "reverse", "oldest", "boundary", "isolated", "weighted")
        and all(exact_int(p[k], 0, 8) for k in ("old", "near", "parity"))
        and (
            p["old"] + p["near"] + p["parity"] > 0
            if p["mode"] == "weighted"
            else p["old"] == p["near"] == p["parity"] == 0
        )
    )


def validate(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(s, "steps minimum_gain_ppm")
        and exact_int(s["steps"], 20, 150)
        and exact_int(s["minimum_gain_ppm"], 1, 1000000),
        "Invalid virtual repair budget",
    )
    require(
        keys(c, "kind")
        and c["kind"] in ("bounded_feasibility", "perfect_recovery", "portable_improvement"),
        "Unknown repair research claim",
    )
    if c["kind"] == "portable_improvement":
        require(p == {"profile": "ALL", "policy": None}, "Invalid complete repair search")
    else:
        require(
            keys(p, "profile policy") and p["profile"] in PROFILES and policy_valid(p["policy"]),
            "Invalid virtual repair scenario",
        )


def candidates(seed):
    return sorted(
        [
            {"mode": "weighted", "old": a, "near": b, "parity": c}
            for a, b, c in product((1, 2, 4, 8), (1, 2, 4, 8), (0, 1, 2, 4))
        ],
        key=lambda x: sha256(canonical([seed, x])).hexdigest(),
    )


def neighbors(i):
    x, y = i % SIDE, i // SIDE
    return [
        j
        for j in (
            i - 1 if x > 0 else -1,
            i + 1 if x < SIDE - 1 else -1,
            i - SIDE if y > 0 else -1,
            i + SIDE if y < SIDE - 1 else -1,
        )
        if j >= 0
    ]


NEIGHBORS = tuple(tuple(neighbors(i)) for i in range(SIZE))


def environment(profile, seed, steps):
    require(
        profile in PROFILES and exact_int(seed, 0, 2**63 - 1) and exact_int(steps, 20, 150),
        "Invalid fictional repair environment",
    )

    def key(t, i):
        return sha256(canonical([seed, profile, t, i])).digest()

    events = []
    for t in range(steps):
        ranked = sorted(range(SIZE), key=lambda i: key(t, i))
        if profile == "central_damage":
            sites = (
                [i for i in range(SIZE) if 2 <= i % SIDE <= 5 and 2 <= i // SIDE <= 5]
                if t == 0
                else ranked[:2]
                if t % 9 == 0
                else []
            )
        elif profile == "scattered_damage":
            sites = ranked[:10] if t == 0 else ranked[:3] if t % 5 == 0 else []
        elif profile == "boundary_damage":
            sites = (
                [i for i in range(SIZE) if i % SIDE in (0, SIDE - 1) or i // SIDE in (0, SIDE - 1)]
                if t == 0
                else []
            )
        elif profile == "repeated_shock":
            sites = ranked[:16] if t % 12 == 0 else []
        elif profile == "resource_scarcity":
            sites = ranked[:40] if t == 0 else ranked[:8] if t % 4 == 0 else []
        elif profile == "moving_damage":
            sites = [i for i in range(SIZE) if i // SIDE == t % SIDE] if t % 3 == 0 else []
        elif profile == "dense_cluster":
            sites = [i for i in range(SIZE) if i % SIDE < 6 and i // SIDE < 6] if t == 0 else []
        elif profile == "quiet":
            sites = []
        else:
            sites = ranked[:4] if t % 2 == 0 else []
        budget = 1 if profile == "resource_scarcity" else 4 if profile == "repeated_shock" else 6
        events.append((sorted(set(sites)), budget))
    return events


def priority(i, damage, policy, t):
    age = t - damage[i]
    intact = sum(j not in damage for j in NEIGHBORS[i])
    mode = policy["mode"]
    if mode == "scan":
        return (i,)
    if mode == "reverse":
        return (-i,)
    if mode == "oldest":
        return (-age, i)
    if mode == "boundary":
        return (-intact, -age, i)
    if mode == "isolated":
        return (intact, -age, i)
    # Arbitrary inert-grid policy scores, not cellular mechanisms.
    return (
        -(policy["old"] * age + policy["near"] * intact + policy["parity"] * int((i + t) % 2 == 0)),
        i,
    )


def independent_audit(initial, damage_sites, budget, repaired, final, t):
    expected = dict(initial)
    for i in damage_sites:
        expected.setdefault(i, t)
    applied = 0
    for i, cost in repaired:
        require(i in expected, "Repair applied to an intact or nonexistent slot")
        # Independent cost rule: a slot bordered by at least three damaged
        # orthogonal neighbors uses two abstract resource tokens.
        x, y = i % SIDE, i // SIDE
        adjacent = [j for j in expected if abs(j % SIDE - x) + abs(j // SIDE - y) == 1]
        require(cost == (2 if len(adjacent) >= 3 else 1), "Inert repair resource mismatch")
        applied += cost
        del expected[i]
    require(
        applied <= budget and expected == final and len(expected) <= SIZE,
        "Repair capacity or conservation violated",
    )
    return applied


def simulate(events, policy, trace=False):
    require(policy_valid(policy), "Unknown inert repair policy")
    state = {}
    rows = []
    stats = {
        "damage_burden": 0,
        "peak_damage": 0,
        "final_damage": 0,
        "repaired": 0,
        "resource_used": 0,
        "resource_supplied": 0,
        "steps": 0,
    }
    for t, (sites, budget) in enumerate(events):
        require(
            isinstance(sites, list)
            and sites == sorted(set(sites))
            and all(exact_int(i, 0, SIZE - 1) for i in sites)
            and exact_int(budget, 0, 100),
            "Invalid abstract damage event",
        )
        initial = dict(state)
        for i in sites:
            state.setdefault(i, t)
        repairs = []
        left = budget
        # Re-evaluate geometry after each local repair; capacity remains fixed.
        while state and left > 0:
            choices = sorted(state, key=lambda i: priority(i, state, policy, t))
            viable = [(i, 2 if sum(j in state for j in NEIGHBORS[i]) >= 3 else 1) for i in choices]
            viable = [(i, c) for i, c in viable if c <= left]
            if not viable:
                break
            i, c = viable[0]
            del state[i]
            left -= c
            repairs.append([i, c])
        cost = independent_audit(initial, sites, budget, repairs, state, t)
        require(cost == budget - left, "Resource ledger mismatch")
        stats["damage_burden"] += len(state)
        stats["peak_damage"] = max(stats["peak_damage"], len(state))
        stats["resource_used"] += cost
        stats["resource_supplied"] += budget
        stats["repaired"] += len(repairs)
        stats["steps"] += 1
        if trace:
            rows.append(
                {
                    "step": t,
                    "damage_sites": sites,
                    "budget": budget,
                    "repairs": repairs,
                    "damaged_after": sorted(state),
                    "intact_after": SIZE - len(state),
                    "resource_used": cost,
                }
            )
    stats["final_damage"] = len(state)
    return stats, rows


def generate(seed, ts):
    p = {"mode": "weighted", "old": 2, "near": 4, "parity": 1}
    for profile in PROFILES:
        yield definition(
            MODEL,
            {"profile": profile, "policy": p},
            protocol(),
            {"kind": "bounded_feasibility"},
            ts,
            seed,
        )
    yield definition(
        MODEL,
        {"profile": "resource_scarcity", "policy": p},
        protocol(),
        {"kind": "perfect_recovery"},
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


def rank(m):
    return m["damage_burden"], m["peak_damage"], m["final_damage"], m["resource_used"]


def score(w, profiles, options):
    rows = []
    groups = {canonical(p): [] for p in options}
    for f in profiles:
        e = environment(f, w["seed"], w["protocol"]["steps"])
        base = [{"policy": p, "metrics": simulate(e, p)[0]} for p in BASELINES]
        best = min(base, key=lambda b: (rank(b["metrics"]), canonical(b["policy"])))
        rows.append({"profile": f, "baselines": base})
        for p in options:
            m, _ = simulate(e, p)
            ok = all(
                m[k] <= best["metrics"][k]
                for k in ("damage_burden", "peak_damage", "final_damage", "resource_used")
            )
            r = {"profile": f, "policy": p, "metrics": m, "baseline": best, "no_regression": ok}
            rows.append(r)
            groups[canonical(p)].append(r)
    return rows, groups


def meets(rows, gain):
    b = sum(r["baseline"]["metrics"]["damage_burden"] for r in rows)
    m = sum(r["metrics"]["damage_burden"] for r in rows)
    return (
        bool(rows)
        and b > 0
        and all(r["no_regression"] for r in rows)
        and (b - m) * 1000000 >= b * gain
    )


def challenge(w):
    p, c = w["parameters"], w["claim"]["kind"]
    steps = w["protocol"]["steps"]
    if c != "portable_improvement":
        m, rows = simulate(environment(p["profile"], w["seed"], steps), p["policy"], True)
        require(
            all(x["intact_after"] + len(x["damaged_after"]) == SIZE for x in rows),
            "Virtual slot capacity mismatch",
        )
        checks = [
            check(
                "fixed_capacity", "PASS", "The inert model never creates additional repair slots."
            ),
            check(
                "independent_transitions",
                "PASS",
                "Each repair is checked against prior damage and resource supply; no actual biology.",
            ),
        ]
        verdict = "SIMULATION_SUPPORTED"
        if c == "perfect_recovery":
            ok = m["final_damage"] == 0
            checks.append(
                check(
                    "perfect_recovery",
                    "PASS" if ok else "FAIL",
                    "Scarce-resource recovery claim evaluated at fixed horizon.",
                )
            )
            if not ok:
                verdict = "CONTRADICTED_IN_SCOPE"
        return (
            verdict,
            checks,
            {"claim_scope": c, "profile": p["profile"], "policy": p["policy"], "metrics": m},
            rows,
        )
    options = candidates(w["seed"])
    gain = w["protocol"]["minimum_gain_ppm"]
    rows, groups = score(w, TRAIN, options)
    winners = [
        (sum(r["metrics"]["damage_burden"] for r in g), k, g[0]["policy"])
        for k, g in groups.items()
        if len(g) == len(TRAIN) and meets(g, gain)
    ]
    winner = min(winners)[2] if winners else None
    chosen = winner or options[0]
    later, held = score(w, HOLDOUT, [chosen])
    rows += later
    passed = winner is not None and meets(held[canonical(chosen)], gain)
    checks = [
        check(
            "frozen_search",
            "PASS",
            "Every abstract candidate is evaluated against simple repair policies.",
        ),
        check(
            "bounded_improvement",
            "PASS" if winner else "FAIL",
            "Require predeclared improvement with no resource or damage regression.",
        ),
        check(
            "new_worlds",
            "PASS" if passed else "FAIL",
            "Only a selected candidate can pass six frozen virtual confirmation worlds.",
        ),
    ]
    return (
        "SIMULATION_SUPPORTED" if passed else "CONTRADICTED_IN_SCOPE",
        checks,
        {
            "candidates": len(options),
            "baselines": len(BASELINES),
            "training_worlds": len(TRAIN),
            "holdout_worlds": len(HOLDOUT),
            "screen_survivors": len(winners),
            "selected": winner,
            "evaluated": chosen,
            "evaluation_role": "selected_candidate" if winner else "negative_control",
        },
        rows,
    )
