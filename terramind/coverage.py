"""Immutable coverage ledger for explicitly selected, reproducible research evidence.

Coverage is a record of work attempted, not an estimate of all possible science.
Evidence lanes stay separate. A model-relative success or metadata hit cannot
establish an empirical discovery. No network requests or executable discovery.
"""

from collections import Counter
from datetime import date
import json

from . import bio_discovery, bio_lab, challenger, eagle_eye, eagle_followup, online_research, worlds
from .invention import address, exact_int, keys, require
from .vault import canonical, digest

PLAN = "terramind.coverage-plan.v1"
REPORT = "terramind.coverage-report.v1"
SCHEMAS = (PLAN, REPORT)
ALGORITHM = "coverage.explicit-evidence.v1"
MAX_ROOTS = 512
MAX_REPORT = 8 * 1024 * 1024
SCOPE = (
    "Selected local artifacts only; not comprehensive scientific, temporal or geographic coverage. "
    "Replay verifies computations and archived bytes, not source truth or independent scientific discovery."
)
OBSERVATIONS = {
    "terramind.ocean-water-level.v1": "OCEAN",
    "terramind.ocean-sst-summary.v1": "OCEAN",
    "terramind.temporal.v1": "METEOROLOGY",
    "terramind.daily-series.v1": "SOLAR_PHYSICS",
    "terramind.kepler.v1": "SPACE",
    "terramind.usgs-earthquakes.v1": "GEOPHYSICS",
    "terramind.biodiversity-record-count.v1": "BIODIVERSITY",
    bio_lab.DATASET: "OBSERVATIONAL_BIOLOGY",
}
TIME_SERIES = frozenset(
    (
        "terramind.ocean-water-level.v1",
        "terramind.ocean-sst-summary.v1",
        "terramind.temporal.v1",
        "terramind.daily-series.v1",
        "terramind.kepler.v1",
    )
)
LIVE = {
    "noaa_coops_water_level": "OCEAN",
    "noaa_ndbc_temperature": "OCEAN",
    "usgs_earthquakes": "GEOPHYSICS",
    "gbif_biodiversity": "BIODIVERSITY",
}
SKY_REPORTS = frozenset(
    (
        "terramind.eagle-eye-sky.v1",
        "terramind.eagle-eye-tess.v1",
        "terramind.eagle-eye-tile.v1",
    )
)
ROOTS = frozenset(
    (
        worlds.REPORT,
        online_research.STEP,
        "terramind.live-empirical-report.v1",
        eagle_eye.REPORT,
        eagle_followup.REPORT,
        *bio_discovery.SCHEMAS,
        *OBSERVATIONS,
        *SKY_REPORTS,
    )
)
# Frozen v1 inventory: additions require a new inventory version. Unknown
# domains found in selected evidence are still reported rather than discarded.
DOMAINS_V1 = tuple(
    sorted(
        (
            "ASTROBIOLOGY",
            "BIOCHEMISTRY",
            "BIODIVERSITY",
            "CELL_BIOLOGY",
            "COMPUTER_SCIENCE",
            "COSMOLOGY",
            "COUNTERFACTUAL_EARTH",
            "DEVELOPMENTAL_BIOLOGY",
            "EVOLUTIONARY_BIOLOGY",
            "GENERAL_RELATIVITY",
            "GENETICS",
            "MARINE_ECOSYSTEMS",
            "MATH_UNIVERSE",
            "MATTER",
            "MICROBIOLOGY",
            "MINERALS_AND_MATERIALS",
            "OCEAN",
            "PHYSICS",
            "QUANTUM_MECHANICS",
            "REGENERATION_INSPIRED_SYSTEMS",
            "SPACE",
            "SPACETIME",
            "SYSTEMS_BIOLOGY",
            "VIRTUAL_PLANT_WORLD",
            "VIRTUAL_PRECLINICAL",
            "METEOROLOGY",
            "SOLAR_PHYSICS",
            "GEOPHYSICS",
            "OBSERVATIONAL_BIOLOGY",
            "CROSS_STREAM",
        )
    )
)
GAP_ACTIONS = {
    "SOURCE_ACQUISITION_FAILED": "Review archived provider failure; retry only within permitted budget.",
    "MISSING_OR_UNASSESSED_TICKS": "Acquire missing or later observations; preserve original gaps.",
    "NO_USABLE_OBSERVATIONS_IN_SELECTED_ARTIFACT": "Inspect quality and sampling; do not substitute unverified measurements.",
    "NO_SELECTED_EVIDENCE": "Identify lawful sources or registered model for this research area.",
    "NO_SELECTED_EMPIRICAL_EVIDENCE": "Locate independently measured observations; keep simulations separate.",
    "NO_SELECTED_EMPIRICAL_CHALLENGE": "Register a falsifiable question and a separate observation holdout.",
    "NO_SELECTED_FORMAL_CHALLENGE": "Register a mathematical claim and independent proof or counterexample check.",
}


def validate(m):
    require(
        isinstance(m, dict)
        and m.get("schema") in SCHEMAS
        and m.get("algorithm") == ALGORITHM
        and m.get("scope") == SCOPE,
        "Invalid coverage ledger",
    )
    if m["schema"] == PLAN:
        require(
            keys(m, "schema algorithm scope domains roots")
            and isinstance(m["roots"], list)
            and len(m["roots"]) <= MAX_ROOTS
            and all(address(r) for r in m["roots"])
            and m["roots"] == sorted(set(m["roots"]))
            and m["domains"] == list(DOMAINS_V1),
            "Invalid frozen coverage selection",
        )
    else:
        require(
            keys(m, "schema algorithm scope plan evidence")
            and address(m["plan"])
            and keys(m["evidence"], "sha256 bytes")
            and address(m["evidence"]["sha256"])
            and exact_int(m["evidence"]["bytes"], 1, MAX_REPORT),
            "Invalid coverage report",
        )


def _manifest(vault, ref, schemas):
    m = vault.manifest(ref)
    require(m["schema"] in schemas, "Unsupported coverage evidence schema")
    return m


def _expand(vault, roots):
    # Expand only the two explicitly supported containers. Deduplicate
    # by content address, including a report supplied both directly and
    # as part of a campaign/checkpoint.
    require(
        len(roots) <= MAX_ROOTS and all(address(r) for r in roots),
        "Coverage selection exceeds root budget",
    )
    result = set()
    for ref in sorted(set(roots)):
        m = _manifest(vault, ref, ROOTS | {worlds.SUMMARY, *online_research.PROGRESS_SCHEMAS})
        if m["schema"] == worlds.SUMMARY:
            vault.verify(ref)
            result.update(m["reports"])
        elif m["schema"] in online_research.PROGRESS_SCHEMAS:
            vault.verify(ref)
            result.update(m["results"])
        else:
            result.add(ref)
        require(len(result) <= MAX_ROOTS, "Expanded coverage selection exceeds root budget")
    return sorted(result)


def freeze(vault, roots=()):
    refs = _expand(vault, list(roots))
    domains = list(DOMAINS_V1)
    plan = {
        "schema": PLAN,
        "algorithm": ALGORITHM,
        "scope": SCOPE,
        "domains": domains,
        "roots": refs,
    }
    validate(plan)
    return vault.publish_manifest(plan)


def _entry(ref, domain, lane, stage, outcome, **details):
    return {
        "ref": ref,
        "domain": domain,
        "lane": lane,
        "milestone": stage,
        "outcome": outcome,
        "details": details,
    }


def _source(vault, ref):
    m = _manifest(vault, ref, OBSERVATIONS)
    schema = m["schema"]
    domain = OBSERVATIONS[schema]
    provenance = {}
    acquisition_ref = m.get("source_acquisition") or m.get("source") or m.get("acquisition")
    if acquisition_ref:
        acq = _manifest(vault, acquisition_ref, {"terramind.acquisition.v1"})
        vault.verify(acquisition_ref)
        provenance = {
            "acquisition": acquisition_ref,
            "provider": acq["provider"],
            "raw_sha256": acq["sha256"],
            "rights": acq["rights"],
            "origin": acq["origin"],
        }
    elif schema == "terramind.temporal.v1":
        provenance = {"snapshot": m["snapshot"]}
    if schema in ("terramind.temporal.v1", "terramind.daily-series.v1"):
        # Preserve first/last reported dates, including unusable edges that
        # the EAGLE EYE scoring adapter deliberately trims to usable support.
        identity, usable = challenger.series(vault, ref)
        dates = [
            date.fromisoformat(json.loads(raw)["date"]).toordinal()
            for raw in vault.get(m["rows"]["sha256"]).splitlines()
        ]
        bounds = [min(dates), max(dates) + 1] if dates else None
        expected = bounds[1] - bounds[0] if bounds else 0
        return _entry(
            ref,
            domain,
            "EMPIRICAL",
            "QUALITY_CHECKED",
            "ARCHIVED" if usable else "NO_USABLE_OBSERVATIONS",
            provenance=provenance,
            identity=identity,
            axis="provider-date",
            unit=m["unit"] if schema == "terramind.temporal.v1" else m["series"]["unit"],
            bounds=bounds,
            expected=expected,
            eligible=len(usable),
            missing=expected - len(usable),
            quality="adapter-specific eligibility",
        )
    if schema in TIME_SERIES:
        s = eagle_eye.load(vault, ref)
        return _entry(
            ref,
            domain,
            "EMPIRICAL",
            "QUALITY_CHECKED",
            "ARCHIVED" if s.values else "NO_USABLE_OBSERVATIONS",
            provenance=provenance,
            identity=s.identity,
            axis=s.axis,
            unit=s.unit,
            bounds=[s.first, s.stop],
            eligible=len(s.values),
            expected=s.stop - s.first,
            missing=s.stop - s.first - len(s.values),
            quality="range-filtered realtime"
            if schema == "terramind.ocean-sst-summary.v1"
            else "adapter-specific eligibility",
        )
    m = vault.verify(ref)
    if schema == "terramind.usgs-earthquakes.v1":
        details = {
            "window": [m["start_date"], m["end_date"]],
            "events": m["event_count"],
            "query_limit": m["limit"],
            "catalog_may_be_truncated": m["event_count"] == m["limit"],
        }
    elif schema == "terramind.biodiversity-record-count.v1":
        details = {"year": m["year"], "indexed_records": m["record_count"], "aggregate_only": True}
    else:
        details = {
            "dataset": m["name"],
            "rows": m["rows"]["count"],
            "origin": m["origin"],
            "quality": m["quality"],
        }
    return _entry(
        ref, domain, "EMPIRICAL", "ACQUIRED", "ARCHIVED", provenance=provenance, **details
    )


def _rows(vault, ref):
    m = _manifest(vault, ref, ROOTS)
    schema = m["schema"]
    if schema in OBSERVATIONS:
        return [_source(vault, ref)]
    if schema == worlds.REPORT:
        worlds.replay(vault, ref)
        backend = worlds.model(m["model"])
        return [
            _entry(
                ref,
                backend.DOMAIN,
                m["lane"],
                "CHALLENGED",
                m["verdict"],
                model=m["model"],
                world=m["world"],
            )
        ]
    if schema == online_research.STEP:
        vault.verify(ref)
        p = _manifest(vault, m["plan"], {online_research.PLAN})
        job = p["jobs"][m["job_index"]]
        if m["outcome"] == "FAILED":
            return [
                _entry(
                    ref,
                    job["domain"],
                    "ACQUISITION",
                    "ATTEMPTED",
                    "FAILED",
                    provider=job["provider"],
                    error=m["error"],
                )
            ]
        if m["observation"]:
            row = _source(vault, m["observation"])
            row["details"]["observation"] = row["ref"]
            row["ref"] = ref
            return [row]
        return [
            _entry(
                ref,
                job["domain"],
                "METADATA",
                "ACQUIRED",
                "CATALOGUE_ONLY",
                provider=job["provider"],
                records=len(m["records"]),
            )
        ]
    if schema == "terramind.live-empirical-report.v1":
        from . import live_empirical

        live_empirical.replay(vault, ref)
        s = m["summary"]
        if m["stream"] == "noaa_coops_water_level" and not s["verified_usable"]:
            stage, outcome = "ACQUIRED", "INSUFFICIENT_VERIFIED_OBSERVATIONS"
        elif m["analysis"]["holdout_points"] > 0:
            stage, outcome = "CHALLENGED", m["outcome"]
        else:
            stage, outcome = "QUALITY_CHECKED", m["outcome"]
        return [
            _entry(
                ref,
                LIVE[m["stream"]],
                "EMPIRICAL",
                stage,
                outcome,
                source=m["dataset"],
                stream=m["stream"],
                summary=s,
            )
        ]
    if schema in bio_discovery.SCHEMAS:
        bio_discovery.replay(vault, ref)
        return [
            _entry(
                ref,
                "OBSERVATIONAL_BIOLOGY",
                "EMPIRICAL",
                "CHALLENGED",
                m["outcome"],
                source=m["dataset"],
                holdout=len(m["holdout_indices"]),
                excluded=len(m["excluded_indices"]),
            )
        ]
    if schema == eagle_eye.REPORT:
        e = eagle_eye.results(vault, ref)
        gaps = eagle_eye.blindspots(vault, ref)
        plan = _manifest(vault, m["plan"], {eagle_eye.PLAN})
        out = []
        # Report per series, not a misleading aggregate of different instruments
        # and units. Association questions are separate cross-domain evidence.
        for source, coverage, blind, weak in zip(
            plan["inputs"], e["coverage"], gaps["streams"], e["weak_signal"]
        ):
            domain = OBSERVATIONS[_manifest(vault, source, OBSERVATIONS)["schema"]]
            stage = "CHALLENGED" if blind["assessed_holdout_ticks"] else "QUALITY_CHECKED"
            out.append(
                _entry(
                    ref,
                    domain,
                    "EMPIRICAL",
                    stage,
                    blind["status"],
                    source=source,
                    identity=coverage["identity"],
                    axis=e["axis"],
                    bounds=e["bounds"],
                    eligible=coverage["eligible"],
                    expected=coverage["expected"],
                    missing=blind["missing_ticks"],
                    unassessed_holdout=blind["unassessed_holdout_ticks"],
                    assessed_holdout=blind["assessed_holdout_ticks"],
                    candidates=sum(bool(row.get("candidate")) for row in weak["holdout"]),
                )
            )
        if e["associations"]:
            out.append(
                _entry(
                    ref,
                    "CROSS_STREAM",
                    "EMPIRICAL",
                    "CHALLENGED"
                    if any(
                        x["status"] == "HOLDOUT_SCREEN_SURVIVOR" or x["holdout"] is not None
                        for x in e["associations"]
                    )
                    else "QUALITY_CHECKED",
                    "EXPLORATORY_ASSOCIATION_SCREEN",
                    pair_count=len(e["associations"]),
                    survivors=sum(
                        x["status"] == "HOLDOUT_SCREEN_SURVIVOR" for x in e["associations"]
                    ),
                )
            )
        return out
    if schema == eagle_followup.REPORT:
        e = eagle_followup.results(vault, ref)
        domains = sorted(
            {OBSERVATIONS[_manifest(vault, src, OBSERVATIONS)["schema"]] for src in m["inputs"]}
        )
        return [
            _entry(
                ref,
                d,
                "EMPIRICAL",
                "QUALITY_CHECKED"
                if e["result"]["status"] == "INSUFFICIENT_FOLLOWUP"
                else "CHALLENGED",
                e["result"]["status"],
                sources=m["inputs"],
                bounds=e["bounds"],
                interpretation="Later observation, not independent instrument replication",
            )
            for d in domains
        ]
    # Astronomy checks remain scoped to their actual archive/sample; no
    # confirmation claim, even for an independent instrument signal test.
    vault.verify(ref)
    return [
        _entry(
            ref, "SPACE", "EMPIRICAL", "CHALLENGED", "ARCHIVE_SCREEN_REPLAYED", report_schema=schema
        )
    ]


def _evidence(vault, plan_ref):
    plan = _manifest(vault, plan_ref, {PLAN})
    entries = []
    for ref in plan["roots"]:
        entries.extend(_rows(vault, ref))
    # Some roots describe multiple instruments; do not count them twice in
    # the unique-artifact totals or treat record abundance as proof strength.
    domains = sorted(set(plan["domains"]) | {"CROSS_STREAM"} | {e["domain"] for e in entries})
    summary = []
    for domain in domains:
        scoped = [e for e in entries if e["domain"] == domain]
        lanes = Counter(e["lane"] for e in scoped)
        stages = Counter(e["milestone"] for e in scoped)
        gaps = []
        if not scoped:
            gaps.append("NO_SELECTED_EVIDENCE")
        if domain in ("MATH_UNIVERSE", "COMPUTER_SCIENCE"):
            if not any(
                e["lane"] == "FIRST_PRINCIPLES" and e["milestone"] == "CHALLENGED" for e in scoped
            ):
                gaps.append("NO_SELECTED_FORMAL_CHALLENGE")
        else:
            if not any(e["lane"] == "EMPIRICAL" for e in scoped):
                gaps.append("NO_SELECTED_EMPIRICAL_EVIDENCE")
            if not any(e["lane"] == "EMPIRICAL" and e["milestone"] == "CHALLENGED" for e in scoped):
                gaps.append("NO_SELECTED_EMPIRICAL_CHALLENGE")
        if any(
            e["details"].get("eligible") == 0
            or e["outcome"]
            in (
                "INSUFFICIENT_VERIFIED_OBSERVATIONS",
                "NO_USABLE_OBSERVATIONS",
                "INSUFFICIENT_OBSERVATIONS",
            )
            for e in scoped
        ):
            gaps.append("NO_USABLE_OBSERVATIONS_IN_SELECTED_ARTIFACT")
        if any(e["outcome"] == "FAILED" for e in scoped):
            gaps.append("SOURCE_ACQUISITION_FAILED")
        if any(
            e["details"].get("missing", 0) or e["details"].get("unassessed_holdout", 0)
            for e in scoped
        ):
            gaps.append("MISSING_OR_UNASSESSED_TICKS")
        summary.append(
            {
                "domain": domain,
                "artifacts": len({e["ref"] for e in scoped}),
                "lanes": dict(sorted(lanes.items())),
                "milestones": dict(sorted(stages.items())),
                "gaps": gaps,
            }
        )
    raw = canonical(
        {
            "scope": SCOPE,
            "selected_artifacts": len(plan["roots"]),
            "domains": summary,
            "entries": entries,
            "investigation_queue": [
                {"domain": row["domain"], "gap": gap, "action": action}
                for gap, action in GAP_ACTIONS.items()
                for row in summary
                if gap in row["gaps"]
            ],
            "independent_scientific_replication": "NOT_ESTABLISHED_BY_THIS_LEDGER",
        }
    )
    require(len(raw) <= MAX_REPORT, "Coverage report exceeds evidence budget")
    return raw


def run(vault, plan):
    raw = _evidence(vault, plan)
    return vault.publish_manifest(
        {
            "schema": REPORT,
            "algorithm": ALGORITHM,
            "scope": SCOPE,
            "plan": plan,
            "evidence": {"sha256": vault.put(raw), "bytes": len(raw)},
        }
    )


def blob_refs(m):
    if m["schema"] == REPORT:
        yield m["evidence"]["sha256"]


def verify_links(vault, m):
    if m["schema"] == PLAN:
        for ref in m["roots"]:
            _manifest(vault, ref, ROOTS)
    else:
        raw = _evidence(vault, m["plan"])
        require(
            len(raw) == m["evidence"]["bytes"] and digest(raw) == m["evidence"]["sha256"],
            "Coverage evidence does not reproduce",
        )


def results(vault, report):
    m = _manifest(vault, report, {REPORT})
    vault.verify(report)
    return json.loads(vault.get(m["evidence"]["sha256"]))


def latest_roots(vault):
    """Select durable archived receipts from the latest autonomous service cycle."""
    from . import research_cycle, service

    status = service.status(vault)
    roots = []
    if status["run"]:
        cs = research_cycle.status(vault, status["run"]["checkpoint"] or status["run"]["plan"])
        roots.extend(j["summary"] for j in cs["portfolio"]["jobs"] if j["summary"])
        roots.extend(j["result"] for j in cs["online"]["jobs"] if j["result"])
    for job in status["biology"] + status["empirical"]:
        if job["report"] or job["dataset"]:
            roots.append(job["report"] or job["dataset"])
        if job.get("eagle_eye"):
            roots.append(job["eagle_eye"])
    roots.extend(j["result"] for j in status["eagle_followups"] if j["result"])
    return roots
