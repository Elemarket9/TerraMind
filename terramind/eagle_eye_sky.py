"""EAGLE EYE astronomical shortlist: independently challenged training-only peaks.

The same telescope and catalog do not constitute independent confirmation.
No result is promoted to a planetary discovery.
"""

import json

from . import astronomy, planet_catalog
from .invention import address, keys, require
from .vault import canonical, digest

SCHEMA = "terramind.eagle-eye-sky.v1"
MAX_BYTES = 8 * 1024 * 1024
SCOPE = (
    "Retrospective multi-peak same-instrument candidate screening; "
    "catalog absence is not novelty. Independent instruments and astrophysical "
    "false-positive tests are required before discovery."
)


def validate(m):
    require(
        keys(m, "schema hypothesis holdouts catalog evidence scope")
        and m["schema"] == SCHEMA
        and address(m["hypothesis"])
        and address(m["catalog"])
        and isinstance(m["holdouts"], list)
        and 2 <= len(m["holdouts"]) <= 4
        and all(address(r) for r in m["holdouts"])
        and m["holdouts"] == sorted(set(m["holdouts"]))
        and keys(m["evidence"], "sha256 bytes")
        and address(m["evidence"]["sha256"])
        and type(m["evidence"]["bytes"]) is int
        and 0 < m["evidence"]["bytes"] <= MAX_BYTES
        and m["scope"] == SCOPE,
        "Invalid EAGLE EYE sky report",
    )


def _matches(period, records):
    # Conservative alias veto: ordinary 1:2 through 1:4 harmonic folds
    # must not be described as unmatched. Keep the full list of matches.
    matches = []
    for row in records:
        known = row["koi_period"]
        if known is None:
            continue
        ratio = period / known
        for harmonic in (0.25, 1 / 3, 0.5, 1.0, 2.0, 3.0, 4.0):
            if abs(ratio - harmonic) / harmonic <= 0.01:
                matches.append({"koi": row["kepoi_name"], "ratio": harmonic})
    return matches


def _outcome(challenge, records, period):
    matches = _matches(period, records)
    if challenge != "survives_registered_checks":
        state = "CHALLENGED_OR_INSUFFICIENT"
    elif matches:
        state = "KNOWN_PERIOD_OR_HARMONIC"
    elif any(row["koi_period"] is None for row in records):
        state = "CATALOG_INCOMPLETE"
    else:
        state = "UNMATCHED_REQUIRES_INDEPENDENT_OBSERVATIONS"
    return state, matches


def _evidence(vault, hypothesis, holdouts, catalog):
    h = vault.verify(hypothesis)
    k = vault.verify(catalog)
    require(h["schema"] == "terramind.dimming-hypothesis.v1", "Expected frozen BLS shortlist")
    require(
        k["schema"] == planet_catalog.CATALOG and h["target"] == k["target"],
        "Catalog must describe the same target",
    )
    require(1 <= len(h["candidates"]) <= 5, "Invalid frozen candidate count")
    reports = []
    # Assess every training-selected peak, including lower-ranked peaks. Do
    # not re-rank by holdouts, change the ephemeris, or discard negative results.
    for index, candidate in enumerate(h["candidates"]):
        check, rows = astronomy._evaluate_dimming(
            vault,
            hypothesis,
            holdouts,
            candidate_index=index,
        )
        state, matches = _outcome(check["verdict"], k["records"], candidate["period_days"])
        reports.append(
            {
                "training_rank": index + 1,
                "frozen_candidate": candidate,
                "checks": check["checks"],
                "verdict": check["verdict"],
                "event_rows": {"sha256": digest(rows), "count": len(rows.splitlines())},
                "catalog_matches": matches,
                "outcome": state,
            }
        )
    result = {
        "target": h["target"],
        "hypothesis": hypothesis,
        "holdouts": holdouts,
        "catalog": catalog,
        "candidates_tested": len(reports),
        "candidates": reports,
        "independent_instrument_verified": False,
        "scope": SCOPE,
    }
    raw = canonical(result)
    require(len(raw) <= MAX_BYTES, "Sky evidence exceeds byte budget")
    return raw


def run(vault, hypothesis, holdouts, catalog):
    holdouts = sorted(holdouts)
    require(
        address(hypothesis)
        and address(catalog)
        and 2 <= len(holdouts) <= 4
        and all(address(r) for r in holdouts)
        and len(holdouts) == len(set(holdouts)),
        "Require two to four distinct later observation archives",
    )
    raw = _evidence(vault, hypothesis, holdouts, catalog)
    return vault.publish_manifest(
        {
            "schema": SCHEMA,
            "hypothesis": hypothesis,
            "holdouts": holdouts,
            "catalog": catalog,
            "evidence": {"sha256": vault.put(raw), "bytes": len(raw)},
            "scope": SCOPE,
        }
    )


def blob_refs(m):
    yield m["evidence"]["sha256"]


def verify_links(vault, m):
    raw = _evidence(vault, m["hypothesis"], m["holdouts"], m["catalog"])
    require(
        len(raw) == m["evidence"]["bytes"] and digest(raw) == m["evidence"]["sha256"],
        "EAGLE EYE sky evidence does not reproduce",
    )


def results(vault, ref):
    m = vault.verify(ref)
    require(m["schema"] == SCHEMA, "Expected EAGLE EYE sky report")
    return json.loads(vault.get(m["evidence"]["sha256"]))
