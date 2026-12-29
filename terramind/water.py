"""DREAM/CHALLENGER for non-potable rainwater allocation systems.

Real daily precipitation; modeled water demand/storage, not hardware validation.
Integer millilitres, explicit losses and no interpolation of missing rainfall.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from itertools import product
import json

from .vault import canonical, digest
from .invention import (
    PROPOSAL,
    require,
    keys,
    refs,
    address,
    exact_int,
    dates,
    timestamp,
    text,
    graph_valid,
    descriptor,
)
from .temporal import read_series

GENERATOR = "dream.rainwater-reserve-grid.v1"
VALIDATOR = "challenger.rainwater-conservation.v1"
PLAN = "terramind.invention-water-plan.v1"
SCREEN = "terramind.invention-water-screen.v1"
CONFIRM = "terramind.invention-water-confirmation.v1"
SCHEMAS = {PLAN, SCREEN, CONFIRM}
DAY = timedelta(days=1)
MAX_TRACE_BYTES = 16 * 1024 * 1024


def default_scenario():
    return {
        "catchment_m2": 30,
        "tank_liters": 500,
        "capture_permille": 800,
        "priority_liters": 35,
        "flex_liters": 50,
        "deadline_days": 2,
    }


def scenario_valid(s):
    return (
        keys(
            s, "catchment_m2 tank_liters capture_permille priority_liters flex_liters deadline_days"
        )
        and exact_int(s["catchment_m2"], 1, 10000)
        and exact_int(s["tank_liters"], 1, 1000000)
        and exact_int(s["capture_permille"], 100, 1000)
        and exact_int(s["priority_liters"], 1, 100000)
        and exact_int(s["flex_liters"], 1, 100000)
        and exact_int(s["deadline_days"], 0, 7)
    )


def base_scenario_valid(s):
    # The 20% demand sensitivity must itself stay within the numerical domain.
    return scenario_valid(s) and max(s["priority_liters"], s["flex_liters"]) <= 83333


def policy_valid(p):
    if not keys(p, "mode base_permille bonus_permille window dry_tenths"):
        return False
    return (
        p["mode"] in ("static", "adaptive")
        and exact_int(p["base_permille"], 0, 1000)
        and exact_int(p["bonus_permille"], 0, 1000)
        and exact_int(p["window"], 0, 30)
        and exact_int(p["dry_tenths"], 0, 1000)
        and (
            p["bonus_permille"] == p["window"] == p["dry_tenths"] == 0
            if p["mode"] == "static"
            else p["bonus_permille"] > 0 and p["window"] > 0 and p["dry_tenths"] > 0
        )
    )


def policy(mode, base, bonus=0, window=0, trigger=0):
    return {
        "mode": mode,
        "base_permille": base,
        "bonus_permille": bonus,
        "window": window,
        "dry_tenths": trigger,
    }


def candidate_policies():
    for b, x, w, t in product((0, 100, 250, 400), (100, 250, 500), (3, 7, 14), (5, 10, 20)):
        yield policy("adaptive", b, x, w, t)


def baseline_policies():
    # Static 2.5%-of-capacity steps plus 36 simpler one-day rain-responsive
    # controllers, all with identical hardware and demand constraints.
    for b in range(0, 1001, 25):
        yield policy("static", b)
    for b, x, t in product((0, 250, 500, 750), (100, 250, 500), (5, 10, 20)):
        yield policy("adaptive", b, x, 1, t)


def graph():
    return {
        "nodes": [
            {"id": "catchment", "kind": "rainwater_capture"},
            {"id": "tank", "kind": "bounded_nonpotable_storage"},
            {"id": "controller", "kind": "causal_reserve_and_deadline_controller"},
            {"id": "priority", "kind": "scheduled_nonpotable_demand"},
            {"id": "flex", "kind": "deadline_constrained_nonpotable_demand"},
        ],
        "edges": [
            {"from": "catchment", "to": "tank", "relation": "captured_volume"},
            {"from": "tank", "to": "controller", "relation": "available_volume"},
            {"from": "controller", "to": "priority", "relation": "priority_allocation"},
            {"from": "controller", "to": "flex", "relation": "flexible_allocation"},
        ],
    }


def proposals(seed, ts, scenario):
    require(
        exact_int(seed, 0, 2**63 - 1) and timestamp(ts) and base_scenario_valid(scenario),
        "Invalid water generation conditions",
    )
    for p in sorted(candidate_policies(), key=lambda q: digest(canonical([seed, q]))):
        yield {
            "schema": PROPOSAL,
            "type": "SYSTEM",
            "domains": ["water resources", "environmental engineering"],
            "generator": GENERATOR,
            "created_at": ts,
            "seed": seed,
            "question": "Can past-rain-adaptive reserve allocation reduce unmet nonpotable water demand at fixed resources?",
            "claim": "A causal adaptive controller might improve service without increasing catchment area or storage.",
            "graph": graph(),
            "assumptions": [
                "Daily rainfall arrives before modeled daily service; actual intra-day timing unknown.",
                "Demand and efficiency are research scenarios, not measured consumption or water quality.",
                "Storage initially empty within each observed contiguous segment; missing rainfall not imputed.",
                "Only nonpotable allocations; no purification or drinking-water safety claim.",
            ],
            "prediction": "Lower total unmet demand without worse priority shortage or overflow than the strongest matched baseline.",
            "falsification": "Reject when any mandatory water balance, coverage, service or sensitivity gate fails.",
            "parameters": {"scenario": scenario, "policy": p},
            "evidence": [],
            "parents": [],
        }


def valid_proposal(m):
    par = m.get("parameters")
    return (
        m["type"] == "SYSTEM"
        and m["graph"] == graph()
        and m["evidence"] == []
        and m["parents"] == []
        and keys(par, "scenario policy")
        and base_scenario_valid(par["scenario"])
        and policy_valid(par["policy"])
        and par["policy"]["mode"] == "adaptive"
        and par["policy"]["window"] in (3, 7, 14)
    )


def validate(m):
    kind = m["schema"]
    require(kind in SCHEMAS, "Unknown water manifest")
    if kind == PLAN:
        require(
            keys(
                m,
                "schema algorithm created_at seed scenario training holdouts candidates minimum_coverage_ppm minimum_gain_ppm minimum_segment_days",
            )
            and m["algorithm"] == GENERATOR
            and timestamp(m["created_at"])
            and exact_int(m["seed"], 0, 2**63 - 1)
            and base_scenario_valid(m["scenario"])
            and dates(m["training"])
            and isinstance(m["holdouts"], list)
            and 1 <= len(m["holdouts"]) <= 8
            and all(dates(h) for h in m["holdouts"])
            and refs(m["candidates"], 256)
            and len(m["candidates"]) == 108
            and exact_int(m["minimum_coverage_ppm"], 500000, 1000000)
            and exact_int(m["minimum_gain_ppm"], 1, 1000000)
            and exact_int(m["minimum_segment_days"], 2, 90),
            "Invalid water plan",
        )
    else:
        expected = (
            "schema algorithm plan rows selected verdict"
            if kind == SCREEN
            else "schema algorithm screen rows trace evaluation_role verdict"
        )
        require(
            keys(m, expected)
            and m["algorithm"] == VALIDATOR
            and address(m["plan"] if kind == SCREEN else m["screen"])
            and keys(m["rows"], "sha256 count")
            and address(m["rows"]["sha256"])
            and exact_int(m["rows"]["count"], 0, 1000),
            "Invalid water assessment",
        )
        if kind == SCREEN:
            require(
                m["verdict"] in ("SCREENED", "REJECTED", "INCONCLUSIVE")
                and (
                    (address(m["selected"]) and m["verdict"] == "SCREENED")
                    or (m["selected"] is None and m["verdict"] != "SCREENED")
                ),
                "Invalid screen selection",
            )
        else:
            require(
                m["verdict"] in ("CONFIRMED_RETROSPECTIVE", "REJECTED", "INCONCLUSIVE")
                and m["evaluation_role"]
                in ("selected_candidate", "negative_control", "coverage_diagnostic")
                and keys(m["trace"], "sha256 count")
                and address(m["trace"]["sha256"])
                and exact_int(m["trace"]["count"], 0, 3 * 8 * 3660),
                "Invalid water confirmation",
            )


def manifest_refs(m):
    if m["schema"] == PLAN:
        return sorted(
            set([m["training"]["source"], *[h["source"] for h in m["holdouts"]], *m["candidates"]])
        )
    return [m["plan"] if m["schema"] == SCREEN else m["screen"]]


def blob_refs(m):
    if m["schema"] == PLAN:
        return []
    return [m["rows"]["sha256"]] + ([m["trace"]["sha256"]] if m["schema"] == CONFIRM else [])


def verify_links(vault, m):
    if m["schema"] == PLAN:
        expected = [
            digest(canonical(p)) for p in proposals(m["seed"], m["created_at"], m["scenario"])
        ]
        require(m["candidates"] == expected, "Water search denominator changed")
        parts = [m["training"], *m["holdouts"]]
        stations = {}
        for part in parts:
            r = part["source"]
            if r not in stations:
                s = vault.verify(r)
                require(
                    s["schema"] == "terramind.snapshot.v1",
                    "Rainfall source must be a verified snapshot",
                )
                stations[r] = s["station"]["station_id"]
        for i, a in enumerate(parts):
            for b in parts[i + 1 :]:
                if stations[a["source"]] == stations[b["source"]]:
                    require(
                        a["end"] <= b["start"],
                        "Same-station rainfall partitions overlap or run backwards",
                    )
        for p in m["candidates"]:
            require(vault.manifest(p)["schema"] == PROPOSAL, "Wrong water proposal")
        return
    root = vault.verify(m["plan"] if m["schema"] == SCREEN else m["screen"])
    require(
        root["schema"] == (PLAN if m["schema"] == SCREEN else SCREEN),
        "Water assessment source mismatch",
    )
    if m["schema"] == SCREEN:
        require(
            m["selected"] is None or m["selected"] in root["candidates"], "Unknown selected design"
        )
    for field in ("rows",) if m["schema"] == SCREEN else ("rows", "trace"):
        d = m[field]
        cap = 8 * 1024 * 1024 if field == "rows" else MAX_TRACE_BYTES
        require(vault.verify_blob(d["sha256"]) <= cap, "Water evidence exceeds bound")
        require(
            len(vault.get(d["sha256"]).splitlines()) == d["count"], "Water evidence count mismatch"
        )


def generate(
    vault,
    training,
    holdouts,
    scenario=None,
    seed=0,
    created_at=None,
    minimum_coverage_ppm=800000,
    minimum_gain_ppm=30000,
    minimum_segment_days=7,
):
    scenario = default_scenario() if scenario is None else scenario
    ts = created_at or datetime.now(timezone.utc).isoformat()
    candidates = list(proposals(seed, ts, scenario))
    plan = {
        "schema": PLAN,
        "algorithm": GENERATOR,
        "created_at": ts,
        "seed": seed,
        "scenario": scenario,
        "training": training,
        "holdouts": holdouts,
        "candidates": [digest(canonical(p)) for p in candidates],
        "minimum_coverage_ppm": minimum_coverage_ppm,
        "minimum_gain_ppm": minimum_gain_ppm,
        "minimum_segment_days": minimum_segment_days,
    }
    validate(plan)
    for p in candidates:
        vault.publish_manifest(p)
    verify_links(vault, plan)
    return vault.publish_manifest(plan)


def partition(vault, part, min_segment):
    from .ghcn import replay as raw_replay

    raw_replay(vault, part["source"])
    start, end = map(date.fromisoformat, (part["start"], part["end"]))
    try:
        station, unit, obs, _ = read_series(vault, part["source"], "PRCP")
    except ValueError as e:
        if str(e) != "No eligible observations for requested element":
            raise
        return vault.manifest(part["source"])["station"]["station_id"], (end - start).days, []
    require(unit == "mm", "Rainfall unit mismatch")
    segments = []
    current = []
    for d, o in sorted(obs.items()):
        if not start <= d < end:
            continue
        v = o.value * 10
        require(v >= 0 and v == int(v), "Rainfall must be nonnegative integer tenths of mm")
        if current and d - current[-1][0] != DAY:
            if len(current) >= min_segment:
                segments.append(current)
            current = []
        current.append((d, int(v)))
    if len(current) >= min_segment:
        segments.append(current)
    return station["station_id"], (end - start).days, segments


def variants(s):
    yield "nominal", s
    yield "reduced_capture", {**s, "capture_permille": max(100, s["capture_permille"] * 85 // 100)}
    yield (
        "higher_demand",
        {
            **s,
            "priority_liters": (s["priority_liters"] * 120 + 99) // 100,
            "flex_liters": (s["flex_liters"] * 120 + 99) // 100,
        },
    )


def reserve_ml(cap, p, history):
    level = p["base_permille"]
    if p["mode"] == "adaptive":
        n = p["window"]
        # Prior observations only. Cold starts are conservative.
        if len(history) < n or sum(history[-n:]) <= n * p["dry_tenths"]:
            level += p["bonus_permille"]
    return cap * min(1000, level) // 1000


def audit_day(r, cap, priority, flex, expected_rain_ml=None, capture_permille=None):
    """Independent ledger invariants, not a statistical fit or design assertion."""
    values = [v for k, v in r.items() if k not in ("date", "segment_start")]
    require(all(type(x) is int and x >= 0 for x in values), "Negative/noninteger water ledger")
    if expected_rain_ml is not None:
        require(
            r["rain_ml"] == expected_rain_ml
            and r["captured_ml"] == expected_rain_ml * capture_permille // 1000,
            "Rainfall or capture disagrees with source and scenario",
        )
    require(
        r["rain_ml"] == r["captured_ml"] + r["capture_loss_ml"],
        "Rainfall capture mass balance failed",
    )
    require(r["start_ml"] <= cap and r["end_ml"] <= cap, "Tank capacity exceeded")
    require(
        r["overflow_ml"] == max(0, r["start_ml"] + r["captured_ml"] - cap),
        "Overflow does not match bounded storage",
    )
    require(
        r["priority_served_ml"] == min(priority, min(cap, r["start_ml"] + r["captured_ml"])),
        "Current priority was not allocated first",
    )
    require(
        r["start_ml"] + r["captured_ml"]
        == r["overflow_ml"] + r["priority_served_ml"] + r["flex_served_ml"] + r["end_ml"],
        "Tank mass balance failed",
    )
    require(
        r["priority_served_ml"] + r["priority_unmet_ml"] == priority, "Priority demand mismatch"
    )
    require(
        r["queue_start_ml"] + flex
        == r["flex_served_ml"] + r["flex_expired_ml"] + r["queue_end_ml"],
        "Flexible demand conservation failed",
    )
    require(r["reserve_ml"] <= cap, "Reserve exceeds tank capacity")


def simulate(segments, s, p, keep_trace=False):
    require(scenario_valid(s) and policy_valid(p), "Invalid water scenario or policy")
    cap = s["tank_liters"] * 1000
    pri = s["priority_liters"] * 1000
    flex = s["flex_liters"] * 1000
    totals = {
        k: 0
        for k in (
            "days",
            "rain_ml",
            "captured_ml",
            "capture_loss_ml",
            "overflow_ml",
            "priority_served_ml",
            "priority_unmet_ml",
            "flex_served_ml",
            "flex_expired_ml",
            "flex_pending_at_end_ml",
            "ending_storage_ml",
            "max_priority_shortage_run",
        )
    }
    trace = []
    last_segment_end = None
    for seg in segments:
        require(
            bool(seg) and (last_segment_end is None or seg[0][0] - last_segment_end > DAY),
            "Segments must be ordered, separated by a missing day, and nonempty",
        )
        storage = run = 0
        queue = []
        history = []
        previous = None
        for i, (d, rain) in enumerate(seg):
            require(
                type(d) is date
                and exact_int(rain, 0, 100000)
                and (previous is None or d - previous == DAY),
                "Invalid rainfall segment",
            )
            previous = d
            start = storage
            queue_start = sum(q[1] for q in queue)
            gross = rain * s["catchment_m2"] * 100  # 0.1 mm × m² = 100 mL
            captured = gross * s["capture_permille"] // 1000
            loss = gross - captured
            overflow = max(0, storage + captured - cap)
            storage = min(cap, storage + captured)
            ps = min(pri, storage)
            storage -= ps
            unmet = pri - ps
            queue.append([i + s["deadline_days"], flex])
            used = expired = 0
            # The deadline is binding; due nonpotable demand consumes available
            # storage after today's priority service. No negative queue balance.
            while queue and queue[0][0] <= i:
                _, amount = queue.pop(0)
                draw = min(storage, amount)
                storage -= draw
                used += draw
                expired += amount - draw
            reserve = reserve_ml(cap, p, history)
            while queue and storage > reserve:
                draw = min(storage - reserve, queue[0][1])
                storage -= draw
                used += draw
                queue[0][1] -= draw
                if queue[0][1] == 0:
                    queue.pop(0)
            row = {
                "date": d.isoformat(),
                "segment_start": i == 0,
                "start_ml": start,
                "rain_ml": gross,
                "captured_ml": captured,
                "capture_loss_ml": loss,
                "overflow_ml": overflow,
                "priority_served_ml": ps,
                "priority_unmet_ml": unmet,
                "flex_served_ml": used,
                "flex_expired_ml": expired,
                "queue_start_ml": queue_start,
                "queue_end_ml": sum(q[1] for q in queue),
                "end_ml": storage,
                "reserve_ml": reserve,
            }
            audit_day(row, cap, pri, flex, rain * s["catchment_m2"] * 100, s["capture_permille"])
            totals["days"] += 1
            for k in (
                "rain_ml",
                "captured_ml",
                "capture_loss_ml",
                "overflow_ml",
                "priority_served_ml",
                "priority_unmet_ml",
                "flex_served_ml",
                "flex_expired_ml",
            ):
                totals[k] += row[k]
            run = run + 1 if unmet else 0
            totals["max_priority_shortage_run"] = max(totals["max_priority_shortage_run"], run)
            if keep_trace:
                trace.append(row)
            history = (history + [rain])[-30:]
        last_segment_end = previous
        # Never credit water carried into missing periods, or outstanding tasks as served.
        totals["ending_storage_ml"] += storage
        totals["flex_pending_at_end_ml"] += sum(q[1] for q in queue)
    totals["flex_unmet_ml"] = totals["flex_expired_ml"] + totals["flex_pending_at_end_ml"]
    totals["total_unmet_ml"] = totals["priority_unmet_ml"] + totals["flex_unmet_ml"]
    require(
        totals["rain_ml"] == totals["captured_ml"] + totals["capture_loss_ml"],
        "Campaign capture mismatch",
    )
    require(
        totals["captured_ml"]
        == sum(
            totals[k]
            for k in ("overflow_ml", "priority_served_ml", "flex_served_ml", "ending_storage_ml")
        ),
        "Campaign storage conservation failed",
    )
    require(
        totals["days"] * pri == totals["priority_served_ml"] + totals["priority_unmet_ml"]
        and totals["days"] * flex == totals["flex_served_ml"] + totals["flex_unmet_ml"],
        "Campaign demand conservation failed",
    )
    return totals, trace


def rank(m):
    return (
        m["priority_unmet_ml"],
        m["max_priority_shortage_run"],
        m["total_unmet_ml"],
        m["overflow_ml"],
        -m["ending_storage_ml"],
    )


def gates(candidate, best, min_gain):
    base = best["metrics"]
    miss = base["total_unmet_ml"]
    if (
        candidate["priority_unmet_ml"] > base["priority_unmet_ml"]
        or candidate["max_priority_shortage_run"] > base["max_priority_shortage_run"]
    ):
        return "REJECTED", "priority_service"
    if candidate["overflow_ml"] > base["overflow_ml"]:
        return "REJECTED", "overflow"
    if not miss or (miss - candidate["total_unmet_ml"]) * 1000000 < miss * min_gain:
        return "REJECTED", "unmet_demand"
    return "PASS", "conservation_and_service"


def evaluate(vault, plan, part, candidates, keep_trace=False):
    station, days, segments = partition(vault, part, plan["minimum_segment_days"])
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
                "metrics": None,
                "baseline": None,
            }
            for p in candidates
        ], trace
    for label, scenario in variants(plan["scenario"]):
        comparisons = [
            {"policy": p, "metrics": simulate(segments, scenario, p)[0]}
            for p in baseline_policies()
        ]
        best = min(comparisons, key=lambda b: (rank(b["metrics"]), canonical(b["policy"])))
        rows.append(
            {
                "station": station,
                "partition": part,
                "scenario": label,
                "baseline_search": comparisons,
            }
        )
        for ref in candidates:
            p = vault.manifest(ref)["parameters"]["policy"]
            metrics, events = simulate(segments, scenario, p, keep_trace=keep_trace)
            status, reason = gates(metrics, best, plan["minimum_gain_ppm"])
            rows.append(
                {
                    "station": station,
                    "partition": part,
                    "candidate": ref,
                    "scenario": label,
                    "eligible_days": eligible,
                    "possible_days": days,
                    "status": status,
                    "reason": reason,
                    "metrics": metrics,
                    "baseline": best,
                }
            )
            if keep_trace:
                trace.extend(
                    {
                        "station": station,
                        "partition": part,
                        "scenario": label,
                        "candidate": ref,
                        **e,
                    }
                    for e in events
                )
    return rows, trace


def computed_screen(vault, plan_id):
    plan = vault.verify(plan_id)
    require(plan["schema"] == PLAN, "Expected water plan")
    rows, _ = evaluate(vault, plan, plan["training"], plan["candidates"])
    selected = []
    groups = {p: [] for p in plan["candidates"]}
    for r in rows:
        if "candidate" in r:
            groups[r["candidate"]].append(r)
    for p, results in groups.items():
        if len(results) == 3 and all(r["status"] == "PASS" for r in results):
            selected.append((sum(r["metrics"]["total_unmet_ml"] for r in results), p))
    winner = min(selected)[1] if selected else None
    verdict = (
        "SCREENED"
        if winner
        else (
            "INCONCLUSIVE" if any(r.get("status") == "INCONCLUSIVE" for r in rows) else "REJECTED"
        )
    )
    return {
        "schema": SCREEN,
        "algorithm": VALIDATOR,
        "plan": plan_id,
        "rows": descriptor(vault, rows),
        "selected": winner,
        "verdict": verdict,
    }


def screen(vault, plan_id):
    return vault.publish_manifest(computed_screen(vault, plan_id))


def trace_descriptor(vault, trace):
    data = b"".join(canonical(r) for r in trace)
    require(len(data) <= MAX_TRACE_BYTES, "Water event trace exceeds bound")
    return {"sha256": vault.put(data), "count": len(trace)}


def computed_confirm(vault, screen_id):
    s = vault.verify(screen_id)
    require(s["schema"] == SCREEN, "Expected water screen")
    require(computed_screen(vault, s["plan"]) == s, "Water screen failed independent replay")
    plan = vault.manifest(s["plan"])
    role = (
        "selected_candidate"
        if s["selected"]
        else ("negative_control" if s["verdict"] == "REJECTED" else "coverage_diagnostic")
    )
    candidate = s["selected"] or plan["candidates"][0]
    rows = []
    trace = []
    for part in plan["holdouts"]:
        r, t = evaluate(vault, plan, part, [candidate], keep_trace=True)
        rows.extend(r)
        trace.extend(t)
    statuses = [r["status"] for r in rows if "candidate" in r]
    verdict = (
        s["verdict"]
        if not s["selected"]
        else "REJECTED"
        if "REJECTED" in statuses
        else "CONFIRMED_RETROSPECTIVE"
        if statuses and all(x == "PASS" for x in statuses)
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
    }


def confirm(vault, screen_id):
    return vault.publish_manifest(computed_confirm(vault, screen_id))


def replay(vault, address_):
    m = vault.verify(address_)
    require(m["schema"] in (SCREEN, CONFIRM), "Expected computed water assessment")
    actual = (
        computed_screen(vault, m["plan"])
        if m["schema"] == SCREEN
        else computed_confirm(vault, m["screen"])
    )
    require(actual == m, "Independent water research replay differs")
    return address_
