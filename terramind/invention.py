"""Typed invention records and deterministic, evidence-gated research campaigns.

The first executable research domain is nonhazardous environmental telemetry.
Design descriptions are inert data; an unknown validator never passes.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from itertools import product
import json
import re
from statistics import median_low

from .vault import IntegrityError, SHA256, canonical, digest
from .temporal import read_series

PROPOSAL = "terramind.invention-proposal.v1"
PLAN = "terramind.invention-plan.v1"
SCREEN = "terramind.invention-screen.v1"
CONFIRM = "terramind.invention-confirmation.v1"
ASSESS = "terramind.invention-assessment.v1"
ADAPTER = "terramind.invention-research-adapter.v1"
KINDS = frozenset({"MATERIAL", "DEVICE", "THEORY", "SYSTEM", "FORMULA", "ALGORITHM"})
SCHEMAS = frozenset({PROPOSAL, PLAN, SCREEN, CONFIRM, ASSESS, ADAPTER})
GENERATOR = "dream.telemetry-policy-grid.v1"
VALIDATOR = "challenger.telemetry-replay.v1"
ID = re.compile(r"[a-z][a-z0-9_-]{0,47}")
MAX_ROWS = 1000
DAY = timedelta(days=1)


def require(ok, reason):
    if not ok:
        raise IntegrityError(reason)


def address(x):
    return isinstance(x, str) and SHA256.fullmatch(x) is not None


def text(x, n=1000):
    return isinstance(x, str) and 0 < len(x) <= n and x.strip() == x


def keys(value, expected):
    return isinstance(value, dict) and set(value) == set(expected.split())


def exact_int(x, low, high):
    return type(x) is int and low <= x <= high


def refs(value, cap=16):
    return (
        isinstance(value, list)
        and len(value) <= cap
        and all(address(x) for x in value)
        and len(set(value)) == len(value)
    )


def parse_timestamp(x):
    if not text(x, 40) or "Z" in x[:-1]:
        raise ValueError("Invalid timestamp")
    # Python 3.10 does not accept the ISO 8601 UTC Z suffix natively.
    value = datetime.fromisoformat(x[:-1] + "+00:00" if x.endswith("Z") else x)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Expected timezone-aware timestamp")
    return value


def timestamp(x):
    try:
        parse_timestamp(x)
        return True
    except (TypeError, ValueError):
        return False


def dates(value):
    try:
        return (
            keys(value, "source start end")
            and address(value["source"])
            and date.fromisoformat(value["start"]).isoformat() == value["start"]
            and date.fromisoformat(value["end"]).isoformat() == value["end"]
            and 30
            <= (date.fromisoformat(value["end"]) - date.fromisoformat(value["start"])).days
            <= 3660
        )
    except (TypeError, ValueError):
        return False


def policy_valid(p):
    if not keys(p, "mode heartbeat floor multiplier_half"):
        return False
    return (
        p["mode"] in ("periodic", "delta", "adaptive")
        and exact_int(p["heartbeat"], 1, 14)
        and exact_int(p["floor"], 0, 100)
        and exact_int(p["multiplier_half"], 0, 8)
        and (
            (p["mode"] == "periodic" and p["floor"] == p["multiplier_half"] == 0)
            or (p["mode"] == "delta" and p["floor"] > 0 and p["multiplier_half"] == 0)
            or (p["mode"] == "adaptive" and p["floor"] > 0 and p["multiplier_half"] > 0)
        )
    )


def telemetry_graph():
    return {
        "nodes": [
            {"id": "sensor", "kind": "daily_temperature_observation"},
            {"id": "controller", "kind": "local_causal_relay_policy"},
            {"id": "receiver", "kind": "last_confirmed_reading_display"},
        ],
        "edges": [
            {"from": "sensor", "to": "controller", "relation": "observed_value"},
            {"from": "controller", "to": "receiver", "relation": "selected_reading"},
        ],
    }


def graph_valid(g):
    if (
        not keys(g, "nodes edges")
        or not isinstance(g["nodes"], list)
        or not isinstance(g["edges"], list)
    ):
        return False
    if not 1 <= len(g["nodes"]) <= 64 or len(g["edges"]) > 256:
        return False
    if not all(
        keys(n, "id kind")
        and isinstance(n["id"], str)
        and ID.fullmatch(n["id"])
        and text(n["kind"], 160)
        for n in g["nodes"]
    ):
        return False
    ids = {n["id"] for n in g["nodes"]}
    if len(ids) != len(g["nodes"]):
        return False
    return all(
        keys(e, "from to relation")
        and isinstance(e["from"], str)
        and isinstance(e["to"], str)
        and e["from"] in ids
        and e["to"] in ids
        and text(e["relation"], 160)
        for e in g["edges"]
    )


def validate_manifest(m):
    schema = m.get("schema")
    if isinstance(schema, str) and schema.startswith("terramind.invention-plant-"):
        from .plant import validate

        validate(m)
        return
    if isinstance(schema, str) and schema.startswith("terramind.invention-water-"):
        from .water import validate

        validate(m)
        return
    require(isinstance(schema, str) and schema in SCHEMAS, "Unknown invention schema")
    if schema == PROPOSAL:
        require(
            keys(
                m,
                "schema type domains generator created_at seed question claim graph assumptions "
                "prediction falsification evidence parents parameters",
            ),
            "Invalid proposal fields",
        )
        require(
            isinstance(m["type"], str)
            and m["type"] in KINDS
            and isinstance(m["domains"], list)
            and 1 <= len(m["domains"]) <= 12
            and all(text(x, 100) for x in m["domains"])
            and len(set(m["domains"])) == len(m["domains"])
            and m["generator"] in ("manual.v1", GENERATOR, "dream.rainwater-reserve-grid.v1")
            and timestamp(m["created_at"])
            and exact_int(m["seed"], 0, 2**63 - 1)
            and all(text(m[k], 4000) for k in ("question", "claim", "prediction", "falsification"))
            and graph_valid(m["graph"])
            and isinstance(m["assumptions"], list)
            and len(m["assumptions"]) <= 16
            and all(text(x, 1000) for x in m["assumptions"])
            and refs(m["evidence"], 8)
            and refs(m["parents"], 4),
            "Invalid typed proposal",
        )
        if m["generator"] == GENERATOR:
            require(
                m["type"] in ("SYSTEM", "ALGORITHM")
                and m["graph"] == telemetry_graph()
                and policy_valid(m["parameters"])
                and m["parameters"]["mode"] == "adaptive"
                and m["evidence"] == []
                and m["parents"] == [],
                "Invalid executable telemetry candidate",
            )
        elif m["generator"] == "dream.rainwater-reserve-grid.v1":
            from .water import valid_proposal

            require(valid_proposal(m), "Invalid water design")
        else:
            # Manual designs are inert descriptions, not dynamically loaded code.
            require(m["parameters"] == {}, "Manual proposal parameters require a registered schema")
    elif schema == PLAN:
        require(
            keys(
                m,
                "schema algorithm created_at seed training holdouts candidates "
                "minimum_coverage_ppm minimum_savings_ppm minimum_gain_ppm",
            ),
            "Invalid invention plan fields",
        )
        require(
            m["algorithm"] == GENERATOR
            and timestamp(m["created_at"])
            and exact_int(m["seed"], 0, 2**63 - 1)
            and dates(m["training"])
            and isinstance(m["holdouts"], list)
            and 1 <= len(m["holdouts"]) <= 8
            and all(dates(x) for x in m["holdouts"])
            and refs(m["candidates"], 256)
            and m["candidates"]
            and all(
                exact_int(m[k], 0, 1000000)
                for k in ("minimum_coverage_ppm", "minimum_savings_ppm", "minimum_gain_ppm")
            )
            and m["minimum_coverage_ppm"] >= 500000
            and m["minimum_gain_ppm"] > 0
            and m["minimum_savings_ppm"] > 0,
            "Invalid invention plan",
        )
        parts = [m["training"], *m["holdouts"]]
        for i, a in enumerate(parts):
            for b in parts[i + 1 :]:
                require(
                    a["end"] <= b["start"] or b["end"] <= a["start"] or a["source"] != b["source"],
                    "Observation windows overlap",
                )
    elif schema == ADAPTER:
        require(
            keys(m, "schema algorithm type source original_verdict verdict")
            and m["algorithm"] == "challenger.legacy-research-adapter.v1"
            and m["type"] in ("FORMULA", "THEORY")
            and address(m["source"])
            and text(m["original_verdict"], 100)
            and m["verdict"] in ("INCONCLUSIVE", "REJECTED", "CONFIRMED_RETROSPECTIVE"),
            "Invalid research adapter",
        )
    elif schema == ASSESS:
        require(
            keys(m, "schema algorithm proposal verdict reason")
            and m["algorithm"] == "challenger.unsupported.v1"
            and address(m["proposal"])
            and m["verdict"] == "INCONCLUSIVE"
            and text(m["reason"], 300),
            "Invalid unsupported assessment",
        )
    else:
        expected = (
            "schema algorithm plan rows selected verdict"
            if schema == SCREEN
            else "schema algorithm screen rows verdict evaluation_role"
        )
        require(
            keys(m, expected)
            and m["algorithm"] == VALIDATOR
            and address(m["plan"] if schema == SCREEN else m["screen"])
            and keys(m["rows"], "sha256 count")
            and address(m["rows"]["sha256"])
            and exact_int(m["rows"]["count"], 0, MAX_ROWS)
            and m["verdict"]
            in (
                ("SCREENED", "REJECTED", "INCONCLUSIVE")
                if schema == SCREEN
                else ("CONFIRMED_RETROSPECTIVE", "REJECTED", "INCONCLUSIVE")
            ),
            "Invalid invention assessment",
        )
        if schema == CONFIRM:
            require(
                m["evaluation_role"]
                in ("selected_candidate", "negative_control", "coverage_diagnostic"),
                "Unknown confirmation evaluation role",
            )
        if schema == SCREEN:
            require(
                (m["selected"] is None and m["verdict"] != "SCREENED")
                or (address(m["selected"]) and m["verdict"] == "SCREENED"),
                "Selected candidate/verdict mismatch",
            )


def manifest_refs(m):
    kind = m["schema"]
    if kind.startswith("terramind.invention-plant-"):
        from .plant import manifest_refs as plant_refs

        return plant_refs(m)
    if kind.startswith("terramind.invention-water-"):
        from .water import manifest_refs as water_refs

        return water_refs(m)
    if kind == PROPOSAL:
        return [*m["evidence"], *m["parents"]]
    if kind == PLAN:
        return sorted(
            set([m["training"]["source"], *[h["source"] for h in m["holdouts"]], *m["candidates"]])
        )
    if kind == SCREEN:
        return [m["plan"]]
    if kind == CONFIRM:
        return [m["screen"]]
    return [m["source"]] if kind == ADAPTER else [m["proposal"]]


def blob_refs(m):
    if m["schema"].startswith("terramind.invention-plant-"):
        from .plant import blob_refs as plant_refs

        return plant_refs(m)
    if m["schema"].startswith("terramind.invention-water-"):
        from .water import blob_refs as water_refs

        return water_refs(m)
    return [m["rows"]["sha256"]] if m["schema"] in (SCREEN, CONFIRM) else []


def verify_links(vault, m):
    """Integrity only; replay is required to establish a computed result."""
    kind = m["schema"]
    if kind.startswith("terramind.invention-plant-"):
        from .plant import verify_links as plant_links

        plant_links(vault, m)
        return
    if kind.startswith("terramind.invention-water-"):
        from .water import verify_links as water_links

        water_links(vault, m)
        return
    if kind == PROPOSAL:
        for p in m["parents"]:
            require(vault.manifest(p)["schema"] == PROPOSAL, "Parent is not an invention")
        for e in m["evidence"]:
            require(
                vault.manifest(e)["schema"] not in SCHEMAS,
                "Use observations or research artifacts as evidence",
            )
            vault.verify(e)
        # Check parent graph iteratively, bounded and without exponential recursion.
        seen = set()
        queue = list(m["parents"])
        while queue:
            p = queue.pop()
            if p in seen:
                continue
            require(len(seen) < 256, "Invention ancestry exceeds verification bound")
            seen.add(p)
            node = vault.manifest(p)
            require(node["schema"] == PROPOSAL, "Invalid ancestor")
            queue.extend(node["parents"])
            for e in node["evidence"]:
                require(vault.manifest(e)["schema"] not in SCHEMAS, "Invalid ancestor evidence")
                vault.verify(e)
        return
    if kind == PLAN:
        stations = {}
        for part in [m["training"], *m["holdouts"]]:
            ref = part["source"]
            if ref not in stations:
                source = vault.verify(ref)
                require(
                    source["schema"] == "terramind.snapshot.v1",
                    "Telemetry requires station observations",
                )
                stations[ref] = source["station"]["station_id"]
        parts = [m["training"], *m["holdouts"]]
        for i, a in enumerate(parts):
            for b in parts[i + 1 :]:
                if stations[a["source"]] == stations[b["source"]]:
                    require(
                        a["end"] <= b["start"],
                        "Same-station windows must be ordered and nonoverlapping",
                    )
        require(
            m["candidates"]
            == [digest(canonical(p)) for p in generated_candidates(m["seed"], m["created_at"])],
            "Frozen proposal identity or campaign denominator mismatch",
        )
        policies = set()
        for p in m["candidates"]:
            candidate = vault.manifest(p)
            require(
                candidate["schema"] == PROPOSAL
                and candidate["generator"] == GENERATOR
                and candidate["created_at"] == m["created_at"]
                and candidate["seed"] == m["seed"],
                "Candidate is not part of frozen generator run",
            )
            encoded = canonical(candidate["parameters"])
            require(encoded not in policies, "Duplicate invention policy")
            policies.add(encoded)
        require(
            policies == {canonical(p) for p in candidate_policies()},
            "Incomplete or altered campaign denominator",
        )
        return
    if kind == ADAPTER:
        src = vault.verify(m["source"])
        require(
            src["schema"]
            in (
                "terramind.symbolic-challenge.v1",
                "terramind.dream-challenge.v1",
                "terramind.wild-confirmation.v1",
            ),
            "Unknown scientific result source",
        )
        require(
            adapter_record(m["source"], src) == m, "Adapter result does not match original evidence"
        )
        return
    if kind == ASSESS:
        require(vault.manifest(m["proposal"])["schema"] == PROPOSAL, "Assessment needs a proposal")
        vault.verify(m["proposal"])
        return
    parent = m["plan"] if kind == SCREEN else m["screen"]
    expected = PLAN if kind == SCREEN else SCREEN
    root = vault.verify(parent)
    require(root["schema"] == expected, "Assessment source mismatch")
    if kind == SCREEN:
        require(
            m["selected"] is None or m["selected"] in root["candidates"],
            "Selection not in frozen campaign",
        )
    desc = m["rows"]
    require(
        vault.verify_blob(desc["sha256"]) <= 8 * 1024 * 1024, "Assessment artifact exceeds bound"
    )
    require(
        len(vault.get(desc["sha256"]).splitlines()) == desc["count"],
        "Assessment row count mismatch",
    )


def publish(vault, m):
    validate_manifest(m)
    verify_links(vault, m)
    return vault.publish_manifest(m)


def manual(vault, value):
    require(
        isinstance(value, dict)
        and value.get("schema") == PROPOSAL
        and value.get("generator") == "manual.v1",
        "Expected inert manual invention",
    )
    return publish(vault, value)


def assess_unregistered(vault, proposal):
    p = vault.verify(proposal)
    require(
        p["schema"] == PROPOSAL and p["generator"] == "manual.v1",
        "Registered telemetry proposals must be challenged through their campaign",
    )
    return publish(
        vault,
        {
            "schema": ASSESS,
            "algorithm": "challenger.unsupported.v1",
            "proposal": proposal,
            "verdict": "INCONCLUSIVE",
            "reason": "No independently executable domain validator registered for this claim.",
        },
    )


def candidate_policies():
    for heartbeat, floor, mult in product((2, 3, 5, 7), (5, 10, 15, 20, 30), (1, 2, 3, 4)):
        yield {"mode": "adaptive", "heartbeat": heartbeat, "floor": floor, "multiplier_half": mult}


def generated_candidates(seed, ts):
    """Canonical, seeded enumeration. No observations or outcomes are consulted."""
    drafts = []
    require(exact_int(seed, 0, 2**63 - 1), "Invalid seed")
    policies = sorted(candidate_policies(), key=lambda p: digest(canonical([seed, p])))
    for policy in policies:
        p = {
            "schema": PROPOSAL,
            "type": "SYSTEM",
            "domains": ["environmental monitoring", "communications"],
            "generator": GENERATOR,
            "created_at": ts,
            "seed": seed,
            "question": "Can a causal adaptive relay reduce daily weather telemetry without losing fidelity?",
            "claim": "Adaptive relay might outperform fixed schedules and fixed-delta relays within the same packet budget.",
            "graph": telemetry_graph(),
            "assumptions": [
                "Local daily observations available; ideal reliable delivery; daily temperature summaries, not live sensors.",
                "Untold readings are represented by the last transmitted value; no future observations used.",
                "Each transmission has equal cost; no physical hardware or battery model.",
            ],
            "prediction": "Lower reconstruction error than the best baseline using no more packets than the candidate.",
            "falsification": "Reject if the frozen candidate misses the packet saving or accuracy/tail criteria in any holdout.",
            "parameters": policy,
            "evidence": [],
            "parents": [],
        }
        validate_manifest(p)
        drafts.append(p)
    return drafts


def generate(
    vault,
    training,
    holdouts,
    seed=0,
    created_at=None,
    minimum_coverage_ppm=800000,
    minimum_savings_ppm=200000,
    minimum_gain_ppm=50000,
):
    """Pre-register inputs and generate typed policy graphs without reading outcomes."""
    ts = created_at or datetime.now(timezone.utc).isoformat()
    drafts = generated_candidates(seed, ts)
    predicted_ids = [digest(canonical(p)) for p in drafts]
    plan = {
        "schema": PLAN,
        "algorithm": GENERATOR,
        "created_at": ts,
        "seed": seed,
        "training": training,
        "holdouts": holdouts,
        "candidates": predicted_ids,
        "minimum_coverage_ppm": minimum_coverage_ppm,
        "minimum_savings_ppm": minimum_savings_ppm,
        "minimum_gain_ppm": minimum_gain_ppm,
    }
    validate_manifest(plan)
    # Check provenance and ranges before any writes; generator never fits on full input.
    for part in [training, *holdouts]:
        require(
            vault.manifest(part["source"])["schema"] == "terramind.snapshot.v1",
            "Expected NOAA station snapshot",
        )
    for p, expected in zip(drafts, predicted_ids):
        require(publish(vault, p) == expected, "Candidate identity mismatch")
    return publish(vault, plan)


def policy_metrics(samples, policy):
    """Evaluate a relay using only current local reading and prior readings.
    Integer tenths of degrees Celsius. Missing days are excluded, not imputed.
    """
    require(policy_valid(policy), "Invalid telemetry policy")
    require(bool(samples), "No eligible observations")
    last_sent = last_day = previous = previous_day = None
    history = []
    errors = []
    packets = max_age = 0
    for when, value in samples:
        require(
            type(when) is date
            and type(value) is int
            and (previous_day is None or previous_day < when),
            "Telemetry samples must be unique ordered days and exact integer values",
        )
        # Missing days reset local change history, and a long gap forces refresh.
        if previous_day is not None and when - previous_day != DAY:
            history = []
        age = (when - last_day).days if last_day is not None else 9999
        threshold = policy["floor"]
        if policy["mode"] == "adaptive" and history:
            threshold = max(threshold, (median_low(history) * policy["multiplier_half"] + 1) // 2)
        if (
            last_day is None
            or age >= policy["heartbeat"]
            or (policy["mode"] != "periodic" and abs(value - last_sent) >= threshold)
        ):
            last_sent, last_day = value, when
            packets += 1
        max_age = max(max_age, (when - last_day).days)
        errors.append(abs(value - last_sent))
        if previous_day is not None and when - previous_day == DAY:
            history = (history + [abs(value - previous)])[-7:]
        previous, previous_day = value, when
    return {
        "observations": len(samples),
        "packets": packets,
        "abs_error_sum_tenths": sum(errors),
        "p95_error_tenths": sorted(errors)[(95 * len(errors) + 99) // 100 - 1],
        "max_age_days": max_age,
    }


def baselines():
    for cadence in range(1, 15):
        yield {"mode": "periodic", "heartbeat": cadence, "floor": 0, "multiplier_half": 0}
    for h, f in product(range(2, 8), range(1, 51)):
        yield {"mode": "delta", "heartbeat": h, "floor": f, "multiplier_half": 0}


def sample_partition(vault, part):
    from .ghcn import replay as replay_observations

    replay_observations(vault, part["source"])
    start, end = date.fromisoformat(part["start"]), date.fromisoformat(part["end"])
    try:
        station, unit, obs, _ = read_series(vault, part["source"], "TMAX")
    except ValueError as error:
        if str(error) != "No eligible observations for requested element":
            raise
        station = vault.manifest(part["source"])["station"]
        return station["station_id"], (end - start).days, []
    require(unit == "degC", "Unexpected temperature unit")
    samples = []
    for when, item in sorted(obs.items()):
        if start <= when < end:
            scaled = item.value * 10
            require(scaled == int(scaled), "Unexpected temperature precision")
            samples.append((when, int(scaled)))
    return station["station_id"], (end - start).days, samples


def evaluate_candidate(metrics, baseline_metrics, plan, possible_days):
    n, packets = metrics["observations"], metrics["packets"]
    if n * 1000000 < possible_days * plan["minimum_coverage_ppm"]:
        return "INCONCLUSIVE", None, "coverage"
    if (n - packets) * 1000000 < n * plan["minimum_savings_ppm"]:
        return "REJECTED", None, "packet_savings"
    eligible = [b for b in baseline_metrics if b["metrics"]["packets"] <= packets]
    if not eligible:
        return "INCONCLUSIVE", None, "no_comparable_baseline"
    best = min(
        eligible,
        key=lambda b: (
            b["metrics"]["abs_error_sum_tenths"],
            b["metrics"]["p95_error_tenths"],
            b["metrics"]["packets"],
            canonical(b["policy"]),
        ),
    )
    base = best["metrics"]
    error = metrics["abs_error_sum_tenths"]
    baseline_error = base["abs_error_sum_tenths"]
    gain_ok = (
        baseline_error > 0
        and (baseline_error - error) * 1000000 >= baseline_error * plan["minimum_gain_ppm"]
    )
    if not gain_ok or metrics["p95_error_tenths"] > base["p95_error_tenths"]:
        return "REJECTED", best, "accuracy_or_tail"
    if metrics["max_age_days"] > base["max_age_days"]:
        return "REJECTED", best, "freshness"
    return "PASS", best, "within_packet_budget_baseline"


def rows_for(vault, plan, part, candidates):
    station, days, samples = sample_partition(vault, part)
    rows = []
    if not samples or len(samples) * 1000000 < days * plan["minimum_coverage_ppm"]:
        return [
            {
                "station": station,
                "partition": part,
                "candidate": p,
                "status": "INCONCLUSIVE",
                "reason": "coverage",
                "metrics": None,
                "eligible_days": len(samples),
                "possible_days": days,
                "baseline": None,
            }
            for p in candidates
        ]
    baseline_metrics = [{"policy": p, "metrics": policy_metrics(samples, p)} for p in baselines()]
    rows.append({"station": station, "partition": part, "baseline_search": baseline_metrics})
    for p in candidates:
        candidate = vault.manifest(p)
        metrics = policy_metrics(samples, candidate["parameters"])
        status, baseline, reason = evaluate_candidate(metrics, baseline_metrics, plan, days)
        rows.append(
            {
                "station": station,
                "partition": part,
                "candidate": p,
                "status": status,
                "reason": reason,
                "metrics": metrics,
                "eligible_days": len(samples),
                "possible_days": days,
                "baseline": baseline,
            }
        )
    return rows


def descriptor(vault, rows):
    require(len(rows) <= MAX_ROWS, "Too many assessment rows")
    data = b"".join(canonical(r) for r in rows)
    require(len(data) <= 8 * 1024 * 1024, "Assessment artifact too large")
    return {"sha256": vault.put(data), "count": len(rows)}


def computed_screen(vault, plan_id):
    plan = vault.verify(plan_id)
    require(plan["schema"] == PLAN, "Expected frozen invention campaign")
    rows = rows_for(vault, plan, plan["training"], plan["candidates"])
    passed = [r for r in rows if r.get("status") == "PASS"]
    best = (
        min(
            passed,
            key=lambda r: (
                r["metrics"]["abs_error_sum_tenths"],
                r["metrics"]["packets"],
                r["candidate"],
            ),
        )
        if passed
        else None
    )
    verdict = (
        "SCREENED"
        if best
        else (
            "INCONCLUSIVE" if any(r.get("status") == "INCONCLUSIVE" for r in rows) else "REJECTED"
        )
    )
    return {
        "schema": SCREEN,
        "algorithm": VALIDATOR,
        "plan": plan_id,
        "rows": descriptor(vault, rows),
        "selected": best["candidate"] if best else None,
        "verdict": verdict,
    }


def screen(vault, plan_id):
    return publish(vault, computed_screen(vault, plan_id))


def computed_confirm(vault, screen_id):
    s = vault.verify(screen_id)
    require(s["schema"] == SCREEN, "Expected invention screen")
    require(computed_screen(vault, s["plan"]) == s, "Screen fails independent replay")
    plan = vault.manifest(s["plan"])
    rows = []
    if s["selected"]:
        role = "selected_candidate"
        candidate = s["selected"]
    else:
        # Fixed negative control from the preregistered ordering; never promote
        # a rejected/inconclusive screen using later observations.
        role = "negative_control" if s["verdict"] == "REJECTED" else "coverage_diagnostic"
        candidate = plan["candidates"][0]
    for partition in plan["holdouts"]:
        rows.extend(rows_for(vault, plan, partition, [candidate]))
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
        "verdict": verdict,
        "evaluation_role": role,
    }


def confirm(vault, screen_id):
    return publish(vault, computed_confirm(vault, screen_id))


def capabilities():
    return {
        "proposal_types": sorted(KINDS),
        "executable_generators": {
            GENERATOR: ["SYSTEM"],
            "dream.rainwater-reserve-grid.v1": ["SYSTEM"],
            "dream.plant-root-water-grid.v1": ["SYSTEM"],
        },
        "validators": {
            VALIDATOR: ["SYSTEM"],
            "challenger.rainwater-conservation.v1": ["SYSTEM"],
            "challenger.plant-water-balance.v1": ["SYSTEM"],
            "challenger.legacy-research-adapter.v1": ["FORMULA", "THEORY"],
        },
        "unregistered_claims": "INCONCLUSIVE",
        "scope": "Retrospective environmental telemetry, nonpotable water allocation, plant-water model and existing scientific evidence replay; no physical validation.",
    }


def adapter_record(source, m):
    kind = m["schema"]
    require(
        kind
        in (
            "terramind.symbolic-challenge.v1",
            "terramind.dream-challenge.v1",
            "terramind.wild-confirmation.v1",
        ),
        "Unsupported scientific result",
    )
    original = m["verdict"]
    if original in ("survives_registered_checks", "candidate_survives_checks"):
        verdict = "CONFIRMED_RETROSPECTIVE"
    elif original in ("criteria_not_met", "nonperiodic_selection_challenged"):
        verdict = "REJECTED"
    elif original == "no_confirmed_candidate" and any(
        r.get("status") in ("challenges", "outside_domain") for r in m.get("results", [])
    ):
        verdict = "REJECTED"
    else:
        verdict = "INCONCLUSIVE"
    # DREAM theory records are phenomenological hypotheses, never physical mechanisms
    # proven by this wrapper.
    return {
        "schema": ADAPTER,
        "algorithm": "challenger.legacy-research-adapter.v1",
        "type": "THEORY" if kind == "terramind.dream-challenge.v1" else "FORMULA",
        "source": source,
        "original_verdict": original,
        "verdict": verdict,
    }


def adapt(vault, source):
    m = vault.verify(source)
    result = adapter_record(source, m)
    if m["schema"] == "terramind.symbolic-challenge.v1":
        from .symbolic import replay_challenge as independent
    elif m["schema"] == "terramind.dream-challenge.v1":
        from .dream import replay_challenge as independent
    else:
        from .wild_dream import replay_confirm as independent
    require(independent(vault, source) == source, "Scientific evidence replay mismatch")
    return publish(vault, result)


def replay(vault, address_):
    m = vault.verify(address_)
    if m["schema"].startswith("terramind.invention-plant-"):
        from .plant import replay as plant_replay

        return plant_replay(vault, address_)
    if m["schema"].startswith("terramind.invention-water-"):
        from .water import replay as water_replay

        return water_replay(vault, address_)
    if m["schema"] == SCREEN:
        reproduced = computed_screen(vault, m["plan"])
    elif m["schema"] == CONFIRM:
        reproduced = computed_confirm(vault, m["screen"])
    elif m["schema"] == ADAPTER:
        require(adapt(vault, m["source"]) == address_, "Adapted scientific result replay mismatch")
        return address_
    elif m["schema"] == ASSESS:
        require(
            assess_unregistered(vault, m["proposal"]) == address_,
            "Unsupported assessment replay mismatch",
        )
        return address_
    else:
        raise ValueError("Only computed invention assessments can be replayed")
    require(reproduced == m, "Independent invention replay mismatch")
    return address_
