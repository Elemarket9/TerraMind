"""Plant-water systems: inert irrigation designs, real rainfall, hypothetical plant response.
A water balance is not a field crop model or agronomic recommendation.
"""

from datetime import datetime, timezone
from itertools import product
from collections import deque
from .vault import canonical, digest
from .invention import require, keys, exact_int, address, dates, timestamp, descriptor
from .water import partition

PLAN = "terramind.invention-plant-plan.v1"
SCREEN = "terramind.invention-plant-screen.v1"
CONFIRM = "terramind.invention-plant-confirmation.v1"
GENERATOR = "dream.plant-root-water-grid.v1"
VALIDATOR = "challenger.plant-water-balance.v1"
LANE = "MODEL_GENERATED_WITH_OBSERVED_RAINFALL_NOT_PLANT_MEASUREMENT"


def default_scenario():
    # Integer tenths of millimetres over an abstract unit area.
    return {
        "soil_capacity": 600,
        "stress_threshold": 300,
        "demand": 35,
        "supply_capacity": 300,
        "supply_daily": 20,
        "delivery_cap": 50,
    }


def valid_scenario(s):
    return (
        keys(s, "soil_capacity stress_threshold demand supply_capacity supply_daily delivery_cap")
        and exact_int(s["soil_capacity"], 100, 5000)
        and exact_int(s["stress_threshold"], 1, s["soil_capacity"])
        and exact_int(s["demand"], 1, 300)
        and exact_int(s["supply_capacity"], 1, 3000)
        and exact_int(s["supply_daily"], 1, 300)
        and exact_int(s["delivery_cap"], 1, 500)
    )


def policy(mode, trigger=0, target=0, lookback=0, bonus=0):
    return {
        "mode": mode,
        "trigger": trigger,
        "target": target,
        "lookback": lookback,
        "bonus": bonus,
    }


def valid_policy(p):
    return (
        keys(p, "mode trigger target lookback bonus")
        and p["mode"] in ("adaptive", "threshold", "daily", "none")
        and exact_int(p["trigger"], 0, 1000)
        and exact_int(p["target"], p["trigger"], 1000)
        and exact_int(p["lookback"], 0, 30)
        and exact_int(p["bonus"], 0, 500)
        and (
            (p["lookback"] > 0 and p["bonus"] > 0)
            if p["mode"] == "adaptive"
            else p["lookback"] == p["bonus"] == 0
        )
        and (p["trigger"] == p["target"] == 0 if p["mode"] in ("daily", "none") else True)
    )


def candidates(seed):
    options = [
        policy("adaptive", t, u, w, b)
        for t, u, w, b in product(
            (250, 400, 550, 700), (750, 900, 1000), (3, 7, 14), (100, 200, 300)
        )
    ]
    return sorted(options, key=lambda p: digest(canonical([seed, p])))


def baselines():
    yield policy("none")
    yield policy("daily")
    for t in range(0, 1001, 100):
        for u in range(t, 1001, 100):
            yield policy("threshold", t, u)


def variants(s):
    yield "nominal", s
    yield "hotter_demand", {**s, "demand": (s["demand"] * 120 + 99) // 100}
    cap = s["soil_capacity"] * 80 // 100
    yield (
        "shallower_root_zone",
        {**s, "soil_capacity": cap, "stress_threshold": max(1, s["stress_threshold"] * 80 // 100)},
    )


def audit_day(e, s, rain, start, water, request):
    """Check a transition from original input; reject arithmetic and policy tampering."""
    cap, sc = s["soil_capacity"], s["supply_capacity"]
    vals = (
        "rain",
        "root_start",
        "supply_start",
        "supply_inflow",
        "supply_overflow",
        "irrigation",
        "rain_drainage",
        "irrigation_drainage",
        "uptake",
        "unmet",
        "root_end",
        "supply_end",
    )
    require(
        keys(e, " ".join(vals)) and all(exact_int(e[k], 0, 10**9) for k in vals),
        "Invalid plant transition",
    )
    require(
        e["rain"] == rain
        and e["root_start"] == start
        and e["supply_start"] == water
        and e["supply_inflow"] == s["supply_daily"],
        "Plant transition input mismatch",
    )
    supply = min(sc, water + s["supply_daily"])
    root = min(cap, start + rain)
    applied = min(request, supply, s["delivery_cap"], cap - root)
    wet = root + applied
    expect = (
        s["demand"] if wet >= s["stress_threshold"] else wet * s["demand"] // s["stress_threshold"]
    )
    expect = min(wet, expect)
    require(
        e["supply_overflow"] == water + s["supply_daily"] - supply
        and e["rain_drainage"] == start + rain - root
        and e["irrigation_drainage"] == 0
        and e["irrigation"] == applied
        and e["uptake"] == expect
        and e["unmet"] == s["demand"] - expect
        and e["root_end"] == wet - expect
        and e["supply_end"] == supply - applied,
        "Plant transition violates independent balance",
    )
    require(
        start + rain + applied
        == e["root_end"] + e["uptake"] + e["rain_drainage"] + e["irrigation_drainage"]
        and water + s["supply_daily"] == e["supply_end"] + e["irrigation"] + e["supply_overflow"],
        "Mass conservation violated",
    )


def simulate(segments, s, p, trace=False):
    require(valid_policy(p), "Invalid plant controller")
    cap = s["soil_capacity"]
    sc = s["supply_capacity"]
    stats = {
        k: 0
        for k in (
            "days",
            "rain",
            "irrigation",
            "uptake",
            "unmet",
            "drainage",
            "supply_overflow",
            "stress_days",
            "max_stress_run",
        )
    }
    rows = []
    for segment in segments:
        # No water or rainfall history transported across an unknown day.
        root = cap // 2
        supply = 0
        history = deque(maxlen=max(p["lookback"], 1))
        run = 0
        init = root
        seg_rain = seg_irr = seg_drain = seg_uptake = seg_in = seg_spill = 0
        previous = None
        for d, rain in segment:
            require(
                exact_int(rain, 0, 10**8) and (previous is None or (d - previous).days == 1),
                "Invalid or noncontiguous rainfall segment",
            )
            previous = d
            start = root
            water = supply
            root += rain
            drainage = max(0, root - cap)
            root -= drainage
            supply += s["supply_daily"]
            spill = max(0, supply - sc)
            supply -= spill
            if p["mode"] == "daily":
                request = s["supply_daily"]
            elif p["mode"] == "none":
                request = 0
            else:
                trigger = p["trigger"]
                target = p["target"]
                # Past-only dry-history signal; today's rain is already observed.
                if (
                    p["mode"] == "adaptive"
                    and len(history) == p["lookback"]
                    and sum(history) < len(history) * s["demand"]
                ):
                    trigger = min(1000, trigger + p["bonus"])
                    target = min(1000, target + p["bonus"])
                request = (
                    max(0, cap * target // 1000 - root) if root <= cap * trigger // 1000 else 0
                )
            # Independent policy check: calculate the expected request directly
            # from capacity, observed rainfall and the prefix, never future data.
            wet_before = min(cap, start + rain)
            if p["mode"] == "adaptive":
                dry = len(history) == p["lookback"] and sum(history) < s["demand"] * p["lookback"]
                bump = p["bonus"] if dry else 0
            else:
                bump = 0
            if p["mode"] in ("adaptive", "threshold"):
                lo = min(1000, p["trigger"] + bump) * cap // 1000
                hi = min(1000, p["target"] + bump) * cap // 1000
                expected_request = max(0, hi - wet_before) if wet_before <= lo else 0
            else:
                expected_request = s["supply_daily"] if p["mode"] == "daily" else 0
            require(
                request == expected_request,
                "Controller request differs from independent policy check",
            )
            irrig = min(request, supply, s["delivery_cap"], cap - root)
            root += irrig
            supply -= irrig
            uptake = min(
                root, s["demand"] * min(root, s["stress_threshold"]) // s["stress_threshold"]
            )
            root -= uptake
            missed = s["demand"] - uptake
            history.append(rain)
            e = {
                "rain": rain,
                "root_start": start,
                "supply_start": water,
                "supply_inflow": s["supply_daily"],
                "supply_overflow": spill,
                "irrigation": irrig,
                "rain_drainage": drainage,
                "irrigation_drainage": 0,
                "uptake": uptake,
                "unmet": missed,
                "root_end": root,
                "supply_end": supply,
            }
            audit_day(e, s, rain, start, water, request)
            for k, v in (
                ("days", 1),
                ("rain", rain),
                ("irrigation", irrig),
                ("uptake", uptake),
                ("unmet", missed),
                ("drainage", drainage),
                ("supply_overflow", spill),
            ):
                stats[k] += v
            run = run + 1 if missed else 0
            stats["stress_days"] += int(missed > 0)
            stats["max_stress_run"] = max(stats["max_stress_run"], run)
            seg_rain += rain
            seg_irr += irrig
            seg_drain += drainage
            seg_uptake += uptake
            seg_in += s["supply_daily"]
            seg_spill += spill
            if trace:
                rows.append({"date": d.isoformat(), "requested": request, **e})
        require(
            init + seg_rain + seg_irr == root + seg_drain + seg_uptake
            and seg_in == supply + seg_irr + seg_spill,
            "Segment water conservation violated",
        )
    return stats, rows


def plan_valid(m):
    return (
        keys(
            m,
            "schema algorithm created_at seed scenario training holdouts policies minimum_coverage_ppm minimum_gain_ppm lane",
        )
        and m["algorithm"] == GENERATOR
        and m["lane"] == LANE
        and timestamp(m["created_at"])
        and exact_int(m["seed"], 0, 2**63 - 1)
        and valid_scenario(m["scenario"])
        and dates(m["training"])
        and isinstance(m["holdouts"], list)
        and 1 <= len(m["holdouts"]) <= 4
        and all(dates(x) for x in m["holdouts"])
        and m["policies"] == candidates(m["seed"])
        and exact_int(m["minimum_coverage_ppm"], 500000, 1000000)
        and exact_int(m["minimum_gain_ppm"], 1, 1000000)
    )


def validate(m):
    k = m["schema"]
    if k == PLAN:
        require(plan_valid(m), "Invalid frozen plant research plan")
        return
    require(k in (SCREEN, CONFIRM), "Unknown plant manifest")
    fields = (
        "schema algorithm plan rows selected verdict lane"
        if k == SCREEN
        else "schema algorithm screen rows trace evaluation_role verdict lane"
    )
    require(
        keys(m, fields)
        and m["algorithm"] == VALIDATOR
        and m["lane"] == LANE
        and address(m["plan"] if k == SCREEN else m["screen"])
        and keys(m["rows"], "sha256 count")
        and address(m["rows"]["sha256"])
        and exact_int(m["rows"]["count"], 0, 1000),
        "Invalid plant assessment",
    )
    if k == SCREEN:
        require(
            m["verdict"] in ("SCREENED", "REJECTED", "INCONCLUSIVE")
            and (
                (valid_policy(m["selected"]) and m["verdict"] == "SCREENED")
                or (m["selected"] is None and m["verdict"] != "SCREENED")
            ),
            "Invalid plant selection",
        )
    else:
        require(
            m["verdict"] in ("MODEL_SUPPORTED", "REJECTED", "INCONCLUSIVE")
            and m["evaluation_role"]
            in ("selected_candidate", "negative_control", "coverage_diagnostic")
            and keys(m["trace"], "sha256 count")
            and address(m["trace"]["sha256"])
            and exact_int(m["trace"]["count"], 0, 50000),
            "Invalid plant confirmation",
        )


def manifest_refs(m):
    if m["schema"] == PLAN:
        return sorted(set([m["training"]["source"], *[x["source"] for x in m["holdouts"]]]))
    return [m["plan"] if m["schema"] == SCREEN else m["screen"]]


def blob_refs(m):
    if m["schema"] == PLAN:
        return []
    return [m["rows"]["sha256"]] + ([m["trace"]["sha256"]] if m["schema"] == CONFIRM else [])


def verify_links(vault, m):
    if m["schema"] == PLAN:
        parts = [m["training"], *m["holdouts"]]
        ids = []
        for p in parts:
            src = vault.verify(p["source"])
            require(
                src["schema"] == "terramind.snapshot.v1", "Expected rainfall observation snapshot"
            )
            ids.append(src["station"]["station_id"])
        for i, a in enumerate(parts):
            for j, b in enumerate(parts[i + 1 :], i + 1):
                if ids[i] == ids[j]:
                    require(a["end"] <= b["start"], "Rainfall partitions overlap or run backwards")
        return
    root = vault.verify(m["plan"] if m["schema"] == SCREEN else m["screen"])
    require(
        root["schema"] == (PLAN if m["schema"] == SCREEN else SCREEN),
        "Plant evidence source mismatch",
    )
    if m["schema"] == SCREEN:
        require(
            m["selected"] is None or m["selected"] in root["policies"], "Unregistered plant design"
        )
    for f in ("rows",) if m["schema"] == SCREEN else ("rows", "trace"):
        d = m[f]
        require(vault.verify_blob(d["sha256"]) <= 16 * 1024 * 1024, "Plant evidence exceeds bound")
        require(
            len(vault.get(d["sha256"]).splitlines()) == d["count"], "Plant evidence count mismatch"
        )


def generate(vault, training, holdouts, seed=0, scenario=None, created_at=None):
    m = {
        "schema": PLAN,
        "algorithm": GENERATOR,
        "created_at": created_at or datetime.now(timezone.utc).isoformat(),
        "seed": seed,
        "scenario": default_scenario() if scenario is None else scenario,
        "training": training,
        "holdouts": holdouts,
        "policies": candidates(seed),
        "minimum_coverage_ppm": 800000,
        "minimum_gain_ppm": 30000,
        "lane": LANE,
    }
    validate(m)
    verify_links(vault, m)
    return vault.publish_manifest(m)


def rank(m):
    return m["unmet"], m["max_stress_run"], m["stress_days"], m["irrigation"], m["drainage"]


def gates(m, b, min_gain):
    if m["max_stress_run"] > b["max_stress_run"] or m["stress_days"] > b["stress_days"]:
        return "REJECTED", "plant_stress_tail"
    if m["irrigation"] > b["irrigation"] or m["drainage"] > b["drainage"]:
        return "REJECTED", "water_use_or_drainage"
    if not b["unmet"] or (b["unmet"] - m["unmet"]) * 1000000 < b["unmet"] * min_gain:
        return "REJECTED", "unmet_demand"
    return "PASS", "model_only_conservation_and_stress"


def evaluate(vault, plan, part, policies, keep_trace=False):
    station, days, segments = partition(vault, part, 7)
    eligible = sum(map(len, segments))
    rows = []
    trace = []
    if not eligible or eligible * 1000000 < days * plan["minimum_coverage_ppm"]:
        return [
            {
                "station": station,
                "partition": part,
                "candidate": p,
                "scenario": "all",
                "eligible_days": eligible,
                "possible_days": days,
                "status": "INCONCLUSIVE",
                "reason": "coverage",
            }
            for p in policies
        ], trace
    for label, s in variants(plan["scenario"]):
        all_base = [{"policy": p, "metrics": simulate(segments, s, p)[0]} for p in baselines()]
        best = min(all_base, key=lambda b: (rank(b["metrics"]), canonical(b["policy"])))
        rows.append(
            {"station": station, "partition": part, "scenario": label, "baseline_search": all_base}
        )
        for p in policies:
            m, events = simulate(segments, s, p, trace=keep_trace)
            status, reason = gates(m, best["metrics"], plan["minimum_gain_ppm"])
            rows.append(
                {
                    "station": station,
                    "partition": part,
                    "candidate": p,
                    "scenario": label,
                    "eligible_days": eligible,
                    "possible_days": days,
                    "status": status,
                    "reason": reason,
                    "metrics": m,
                    "baseline": best,
                }
            )
            trace.extend(
                {"station": station, "partition": part, "scenario": label, **x} for x in events
            )
    return rows, trace


def trace_descriptor(vault, rows):
    data = b"".join(canonical(x) for x in rows)
    require(len(data) <= 16 * 1024 * 1024 and len(rows) <= 50000, "Plant trace resource bound")
    return {"sha256": vault.put(data), "count": len(rows)}


def computed_screen(vault, plan_id):
    p = vault.verify(plan_id)
    require(p["schema"] == PLAN, "Expected plant plan")
    rows, _ = evaluate(vault, p, p["training"], p["policies"])
    groups = {canonical(c): [] for c in p["policies"]}
    for r in rows:
        if "candidate" in r:
            groups[canonical(r["candidate"])].append(r)
    winners = [
        (sum(x["metrics"]["unmet"] for x in g), k, g[0]["candidate"])
        for k, g in groups.items()
        if len(g) == 3 and all(x["status"] == "PASS" for x in g)
    ]
    selected = min(winners)[2] if winners else None
    verdict = (
        "SCREENED"
        if selected
        else "INCONCLUSIVE"
        if any(r.get("status") == "INCONCLUSIVE" for r in rows)
        else "REJECTED"
    )
    return {
        "schema": SCREEN,
        "algorithm": VALIDATOR,
        "plan": plan_id,
        "rows": descriptor(vault, rows),
        "selected": selected,
        "verdict": verdict,
        "lane": LANE,
    }


def screen(vault, plan_id):
    return vault.publish_manifest(computed_screen(vault, plan_id))


def computed_confirm(vault, screen_id):
    a = vault.verify(screen_id)
    require(a["schema"] == SCREEN, "Expected plant screen")
    require(computed_screen(vault, a["plan"]) == a, "Plant screen replay mismatch")
    p = vault.manifest(a["plan"])
    selected = a["selected"]
    role = (
        "selected_candidate"
        if selected
        else "coverage_diagnostic"
        if a["verdict"] == "INCONCLUSIVE"
        else "negative_control"
    )
    candidate = selected or p["policies"][0]
    rows = []
    trace = []
    for part in p["holdouts"]:
        r, t = evaluate(vault, p, part, [candidate], True)
        rows.extend(r)
        trace.extend(t)
    status = [r["status"] for r in rows if "candidate" in r]
    verdict = (
        a["verdict"]
        if not selected
        else "REJECTED"
        if "REJECTED" in status
        else "MODEL_SUPPORTED"
        if status and all(x == "PASS" for x in status)
        else "INCONCLUSIVE"
    )
    return {
        "schema": CONFIRM,
        "algorithm": VALIDATOR,
        "screen": screen_id,
        "rows": descriptor(vault, rows),
        "trace": trace_descriptor(vault, trace),
        "evaluation_role": role,
        "verdict": verdict,
        "lane": LANE,
    }


def confirm(vault, screen_id):
    return vault.publish_manifest(computed_confirm(vault, screen_id))


def replay(vault, a):
    m = vault.verify(a)
    require(m["schema"] in (SCREEN, CONFIRM), "Expected plant assessment")
    expected = (
        computed_screen(vault, m["plan"])
        if m["schema"] == SCREEN
        else computed_confirm(vault, m["screen"])
    )
    require(expected == m, "Plant replay differs")
    return a
