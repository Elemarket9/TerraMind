"""Immutable counterfactual research worlds and scope-aware Challenger results.

Only audited local model registries can execute. No generated code execution,
synthetic data acquisition or empirical verdict is available from this module.
"""

from __future__ import annotations

from datetime import datetime, timezone
import math
import json

from .vault import canonical, digest
from .invention import require, keys, refs, address, exact_int, timestamp, text

WORLD = "terramind.world.v1"
CAMPAIGN = "terramind.world-campaign.v1"
REPORT = "terramind.world-report.v1"
SUMMARY = "terramind.world-summary.v1"
SCHEMAS = {WORLD, CAMPAIGN, REPORT, SUMMARY}
VERDICTS = (
    "UNTESTED",
    "INCONCLUSIVE",
    "CONTRADICTED_IN_SCOPE",
    "CONSISTENCY_CHECKED",
    "FORMALLY_ESTABLISHED",
    "SIMULATION_SUPPORTED",
)
TRACE_LIMIT = 16 * 1024 * 1024


def registry():
    from . import (
        physics_world,
        earth_world,
        math_world,
        cs_two_sat,
        plant_world,
        orbit_world,
        mineral_world,
        ocean_world,
        spacetime_world,
        matter_world,
        regeneration_world,
        relativity_world,
        quantum_world,
        cosmology_world,
        marine_ecosystem_world,
        biology_worlds,
        preclinical_world,
    )

    return {
        m.MODEL: m
        for m in (
            physics_world,
            earth_world,
            math_world,
            cs_two_sat,
            plant_world,
            orbit_world,
            mineral_world,
            ocean_world,
            spacetime_world,
            matter_world,
            regeneration_world,
            relativity_world,
            quantum_world,
            cosmology_world,
            marine_ecosystem_world,
            *biology_worlds.ENGINES,
            preclinical_world,
        )
    }


def model(name):
    require(isinstance(name, str) and name in registry(), "Unregistered world model")
    return registry()[name]


def number(x, low, high):
    return type(x) in (int, float) and low <= x <= high and math.isfinite(x)


def definition(name, parameters, protocol, claim, created_at, seed=0, parent=None):
    m = model(name)
    out = {
        "schema": WORLD,
        "model": name,
        "domain": m.DOMAIN,
        "lane": m.LANE,
        "evidence_kind": m.EVIDENCE_KIND,
        "created_at": created_at,
        "seed": seed,
        "parent": parent,
        "parameters": parameters,
        "protocol": protocol,
        "claim": claim,
    }
    validate(out)
    return out


def validate(m):
    kind = m.get("schema")
    from . import research_portfolio

    if kind in research_portfolio.SCHEMAS:
        research_portfolio.validate(m)
        return
    if isinstance(kind, str) and (
        kind.startswith("terramind.world-evolution-")
        or kind in ("terramind.world-prediction.v1", "terramind.world-repair-audit.v1")
    ):
        from .world_evolution import validate as evolution_validate

        evolution_validate(m)
        return
    require(isinstance(kind, str) and kind in SCHEMAS, "Unknown world manifest")
    if kind == WORLD:
        require(
            keys(
                m,
                "schema model domain lane evidence_kind created_at seed parent parameters protocol claim",
            ),
            "Invalid world definition fields",
        )
        backend = model(m["model"])
        require(
            m["domain"] == backend.DOMAIN
            and m["lane"] == backend.LANE
            and m["evidence_kind"] == backend.EVIDENCE_KIND
            and timestamp(m["created_at"])
            and exact_int(m["seed"], 0, 2**63 - 1)
            and (m["parent"] is None or address(m["parent"])),
            "World evidence scope mismatch",
        )
        backend.validate(m)
    elif kind == CAMPAIGN:
        require(
            keys(m, "schema model generator created_at seed worlds")
            and timestamp(m["created_at"])
            and exact_int(m["seed"], 0, 2**63 - 1)
            and refs(m["worlds"], 256)
            and m["worlds"],
            "Invalid world campaign",
        )
        require(m["generator"] == model(m["model"]).GENERATOR, "Unknown world generator version")
    elif kind == REPORT:
        require(
            keys(
                m,
                "schema model validator world lane evidence_kind verdict checks metrics trace scope",
            )
            and address(m["world"])
            and m["verdict"] in VERDICTS
            and isinstance(m["checks"], list)
            and 1 <= len(m["checks"]) <= 32
            and all(
                keys(c, "name status detail")
                and text(c["name"], 128)
                and c["status"] in ("PASS", "FAIL", "INCONCLUSIVE")
                and text(c["detail"], 500)
                for c in m["checks"]
            )
            and isinstance(m["metrics"], dict)
            and len(canonical(m["metrics"])) <= 65536
            and keys(m["trace"], "sha256 count")
            and address(m["trace"]["sha256"])
            and exact_int(m["trace"]["count"], 0, 100000)
            and text(m["scope"], 1000),
            "Invalid world result",
        )
        b = model(m["model"])
        require(
            m["validator"] == b.VALIDATOR
            and m["lane"] == b.LANE
            and m["evidence_kind"] == b.EVIDENCE_KIND,
            "Result lane or validator mismatch",
        )
        allowed = (
            ("UNTESTED", "INCONCLUSIVE", "CONTRADICTED_IN_SCOPE", "SIMULATION_SUPPORTED")
            if b.LANE == "SIMULATION"
            else (
                "UNTESTED",
                "INCONCLUSIVE",
                "CONTRADICTED_IN_SCOPE",
                "CONSISTENCY_CHECKED",
                "FORMALLY_ESTABLISHED",
            )
        )
        require(m["verdict"] in allowed, "Verdict exceeds evidence lane")
        if hasattr(b, "validate_report"):
            b.validate_report(m)
    else:
        require(
            keys(m, "schema campaign reports counts")
            and address(m["campaign"])
            and refs(m["reports"], 256)
            and m["reports"]
            and isinstance(m["counts"], dict)
            and all(k in VERDICTS and exact_int(v, 1, 256) for k, v in m["counts"].items())
            and sum(m["counts"].values()) == len(m["reports"]),
            "Invalid campaign outcome",
        )


def manifest_refs(m):
    k = m["schema"]
    from . import research_portfolio

    if k in research_portfolio.SCHEMAS:
        return research_portfolio.manifest_refs(m)
    if k.startswith("terramind.world-evolution-") or k in (
        "terramind.world-prediction.v1",
        "terramind.world-repair-audit.v1",
    ):
        from .world_evolution import manifest_refs as evolution_refs

        return evolution_refs(m)
    if k == WORLD:
        return [m["parent"]] if m["parent"] else []
    if k == CAMPAIGN:
        return m["worlds"]
    if k == REPORT:
        return [m["world"]]
    return [m["campaign"], *m["reports"]]


def blob_refs(m):
    return [m["trace"]["sha256"]] if m["schema"] == REPORT else []


def verify_links(vault, m):
    k = m["schema"]
    from . import research_portfolio

    if k in research_portfolio.SCHEMAS:
        return research_portfolio.verify_links(vault, m)
    if k.startswith("terramind.world-evolution-") or k in (
        "terramind.world-prediction.v1",
        "terramind.world-repair-audit.v1",
    ):
        from .world_evolution import verify_links as evolution_links

        evolution_links(vault, m)
        return
    if k == WORLD:
        root = m
        seen = set()
        while root["parent"]:
            p = root["parent"]
            require(p not in seen and len(seen) < 128, "World ancestry too deep or cyclic")
            seen.add(p)
            root = vault.manifest(p)
            require(
                root["schema"] == WORLD and root["model"] == m["model"],
                "World reference model mismatch",
            )
    elif k == CAMPAIGN:
        expected = [
            digest(canonical(w)) for w in model(m["model"]).generate(m["seed"], m["created_at"])
        ]
        require(expected == m["worlds"], "Campaign denominator or definition changed")
        for w in m["worlds"]:
            require(vault.verify(w)["schema"] == WORLD, "Campaign source mismatch")
    elif k == REPORT:
        w = vault.verify(m["world"])
        require(
            w["schema"] == WORLD and w["model"] == m["model"] and w["lane"] == m["lane"],
            "World assessment source mismatch",
        )
        backend = model(m["model"])
        if hasattr(backend, "validate_report"):
            backend.validate_report(m, w)
        desc = m["trace"]
        require(vault.verify_blob(desc["sha256"]) <= TRACE_LIMIT, "World trace exceeds bound")
        require(
            len(vault.get(desc["sha256"]).splitlines()) == desc["count"],
            "World trace count mismatch",
        )
    else:
        c = vault.verify(m["campaign"])
        require(
            c["schema"] == CAMPAIGN and len(c["worlds"]) == len(m["reports"]),
            "Summary source mismatch",
        )
        counts = {}
        for w, r in zip(c["worlds"], m["reports"]):
            report = vault.verify(r)
            require(report["schema"] == REPORT and report["world"] == w, "Summary report mismatch")
            k = report["verdict"]
            counts[k] = counts.get(k, 0) + 1
        require(counts == m["counts"], "Summary verdict counts mismatch")


def create(vault, m):
    require(isinstance(m, dict) and m.get("schema") == WORLD, "Expected inert world definition")
    validate(m)
    verify_links(vault, m)
    return vault.publish_manifest(m)


def generate(vault, name, seed=0, created_at=None):
    ts = created_at or datetime.now(timezone.utc).isoformat()
    require(exact_int(seed, 0, 2**63 - 1) and timestamp(ts), "Invalid generation seed/time")
    backend = model(name)
    worlds = [create(vault, w) for w in backend.generate(seed, ts)]
    c = {
        "schema": CAMPAIGN,
        "model": name,
        "generator": backend.GENERATOR,
        "created_at": ts,
        "seed": seed,
        "worlds": worlds,
    }
    validate(c)
    verify_links(vault, c)
    return vault.publish_manifest(c)


def trace_descriptor(vault, rows):
    data = b"".join(canonical(row) for row in rows)
    require(len(data) <= TRACE_LIMIT and len(rows) <= 100000, "World trace exceeds selected bound")
    return {"sha256": vault.put(data), "count": len(rows)}


def compute_report(vault, world):
    w = vault.verify(world)
    require(w["schema"] == WORLD, "Expected world")
    backend = model(w["model"])
    verdict, checks, metrics, rows = backend.challenge(w)
    if w["parent"] and hasattr(backend, "compare_reference"):
        backend.compare_reference(w, vault.manifest(w["parent"]), metrics, rows)
    out = {
        "schema": REPORT,
        "model": w["model"],
        "validator": backend.VALIDATOR,
        "world": world,
        "lane": w["lane"],
        "evidence_kind": w["evidence_kind"],
        "verdict": verdict,
        "checks": checks,
        "metrics": metrics,
        "trace": trace_descriptor(vault, rows),
        "scope": backend.SCOPE,
    }
    validate(out)
    return out


def challenge(vault, root):
    m = vault.verify(root)
    if m["schema"] == WORLD:
        return vault.publish_manifest(compute_report(vault, root))
    require(m["schema"] == CAMPAIGN, "Expected world or campaign")
    reports = []
    counts = {}
    for w in m["worlds"]:
        r = compute_report(vault, w)
        reports.append(vault.publish_manifest(r))
        k = r["verdict"]
        counts[k] = counts.get(k, 0) + 1
    out = {"schema": SUMMARY, "campaign": root, "reports": reports, "counts": counts}
    validate(out)
    verify_links(vault, out)
    return vault.publish_manifest(out)


def replay(vault, address_):
    m = vault.verify(address_)
    from . import research_portfolio

    if m["schema"] == research_portfolio.PROGRESS:
        return research_portfolio.replay(vault, address_)
    if (
        m["schema"].startswith("terramind.world-evolution-")
        or m["schema"] == "terramind.world-repair-audit.v1"
    ):
        from .world_evolution import replay as evolution_replay

        return evolution_replay(vault, address_)
    if m["schema"] == REPORT:
        require(compute_report(vault, m["world"]) == m, "World report does not reproduce")
    elif m["schema"] == SUMMARY:
        require(challenge(vault, m["campaign"]) == address_, "Campaign results do not reproduce")
    else:
        raise ValueError("Only assessed world evidence can be independently replayed")
    return address_


def capabilities():
    return {
        "models": [
            {"name": n, "domain": m.DOMAIN, "lane": m.LANE, "scope": m.SCOPE}
            for n, m in registry().items()
        ],
        "scope": "Model-relative or formally checked claims only; no empirical verdict or generated code execution.",
    }
