"""Evidence coverage profile for a public-health research topic.

The initial malaria adapter combines public consumer/reference material, historical
bibliography and WHO/World Bank aggregate estimates. It is not a pathogen model,
clinical efficacy study, or permission to invent or deploy treatment.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import uuid
from collections import Counter
from contextlib import closing
from fractions import Fraction
from pathlib import Path
from statistics import median
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from . import catalog, health_question, public_health
from .vault import IntegrityError, Vault, canonical, digest

SCHEMA = "terramind.disease-profile.v1"
SCOPE = "Source-grounded educational references and population-level estimates; no patient-level, causal, molecular mechanism, therapeutic efficacy, or cure discovery claims."
INDICATOR = "SH.MLR.INCD.P3"
SOURCES = {
    "who_overview": (
        "https://www.who.int/news-room/fact-sheets/detail/malaria",
        "text/html",
        "WHO",
    ),
    "history": ("https://wwwnc.cdc.gov/eid/article/12/7/ET-1207_article", "text/html", "CDC"),
    "origin_bibliography": (
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID%3A20864995%20OR%20EXT_ID%3A32905751&format=json&resultType=lite&pageSize=5",
        "application/json",
        "Europe-PMC",
    ),
    "incidence": (
        "https://api.worldbank.org/v2/country/all/indicator/SH.MLR.INCD.P3?date=2000:2025&format=json&per_page=10000",
        "application/json",
        "World-Bank-WHO",
    ),
    "economies": (
        "https://api.worldbank.org/v2/country?format=json&per_page=400",
        "application/json",
        "World-Bank-WHO",
    ),
}
MAX = 4 * 1024**2
FIELDS = (
    "origin",
    "historical_discovery",
    "transmission",
    "severity",
    "population_burden",
    "diagnosis",
    "existing_treatment",
    "prevention",
    "treatment_resistance_surveillance",
    "validated_disease_mechanism",
    "new_therapy_evidence",
)


def fetch(key, timeout=20):
    url, mime, _ = SOURCES[key]
    req = Request(
        url,
        headers={
            "User-Agent": "TerraMind scientific reference",
            "Accept": mime,
            "Accept-Encoding": "identity",
        },
    )
    with build_opener(catalog.NoRedirect()).open(req, timeout=timeout) as r:
        if (
            r.status != 200
            or r.geturl() != url
            or r.headers.get_content_type() != mime
            or r.headers.get("Content-Encoding", "identity") != "identity"
        ):
            raise IntegrityError("Unapproved source response")
        body = r.read(MAX + 1)
    if not 0 < len(body) <= MAX:
        raise IntegrityError("Disease source byte budget exceeded")
    return body


def capture(vault, key, body):
    url, mime, provider = SOURCES[key]
    if not isinstance(body, bytes) or not 0 < len(body) <= MAX:
        raise IntegrityError("Invalid source bytes")
    stamp = catalog.utc()
    m = {
        "schema": "terramind.acquisition.v1",
        "acquisition_id": uuid.uuid4().hex,
        "started_at": stamp,
        "acquired_at": stamp,
        "origin": "https",
        "metadata_origin": "operator_supplied",
        "source_uri": url,
        "provider": provider,
        "dataset_version": "unknown",
        "format": "disease-reference-html" if mime == "text/html" else "disease-reference-json",
        "rights": "source-terms-review-required",
        "processing_level": "public-health-aggregate-estimates"
        if key in ("incidence", "economies")
        else "reference-discovery-only",
        "content_type": mime,
        "etag": "",
        "last_modified": "",
        "expected_sha256": None,
        "byte_size": len(body),
        "sha256": digest(body),
    }
    return vault.publish_bounded_acquisition(body, m, 128 * 1024**2)


def source_body(vault, key, ref):
    m = vault.verify(ref)
    url, mime, provider = SOURCES[key]
    expected = (
        "public-health-aggregate-estimates"
        if key in ("incidence", "economies")
        else "reference-discovery-only"
    )
    if (
        m.get("schema"),
        m.get("origin"),
        m.get("source_uri"),
        m.get("provider"),
        m.get("content_type"),
        m.get("processing_level"),
    ) != ("terramind.acquisition.v1", "https", url, provider, mime, expected):
        raise IntegrityError("Disease source identity mismatch")
    return vault.get(m["sha256"])


def who_details(raw):
    text = health_question.plain(raw.decode("utf-8", errors="strict"), 500000)
    # Extract only a compatible published aggregate statement, never fill gaps.
    m = re.search(
        r"Globally in (20\d\d), there were an estimated ([\d.]+) million malaria cases and ([\d ]+) malaria deaths in (\d+) countries",
        text,
        re.IGNORECASE,
    )
    global_burden = None
    if m:
        global_burden = {
            "year": int(m[1]),
            "estimated_cases": int(Fraction(m[2]) * 1000000),
            "estimated_deaths": int(m[3].replace(" ", "")),
            "countries": int(m[4]),
            "source": "WHO fact sheet estimates",
        }

    def has(pattern):
        return bool(re.search(pattern, text, re.IGNORECASE))

    # These are reference-section coverage flags, not new disease conclusions.
    return {
        "global_estimates": global_burden,
        "reference_sections": {
            "transmission": has(r"disease spread to humans by some types of mosquitoes"),
            "severity": has(r"severe illness and death|life-threatening disease"),
            "diagnosis": has(r"rapid diagnostic test|microscopy"),
            "existing_treatment": has(r"artemisinin-based combination therapy"),
            "prevention": has(r"insecticide-treated nets|vaccines"),
            "treatment_resistance_surveillance": has(r"drug efficacy|artemisinin resistance"),
        },
    }


def history_details(raw):
    text = health_question.plain(raw.decode("utf-8", errors="strict"), 500000)
    return {
        "historical_discovery_reference": bool(
            re.search(
                r"Laveran discovered the protozoan cause of malaria in 1880", text, re.IGNORECASE
            )
        ),
        "discovery_year": 1880
        if re.search(
            r"Laveran discovered the protozoan cause of malaria in 1880", text, re.IGNORECASE
        )
        else None,
        "note": "Discovery date is not the evolutionary emergence date.",
    }


def bibliography(raw):
    obj = json.loads(raw, object_pairs_hook=public_health.unique_object)
    block = obj.get("resultList", {}) if isinstance(obj, dict) else {}
    rows = block.get("result") if isinstance(block, dict) else None
    if not isinstance(rows, list) or len(rows) > 5:
        raise IntegrityError("Malformed origin bibliography")
    found = []
    seen = set()
    for r in rows:
        if (
            not isinstance(r, dict)
            or r.get("source") != "MED"
            or r.get("id") not in {"20864995", "32905751"}
            or r["id"] in seen
            or not isinstance(r.get("title"), str)
        ):
            raise IntegrityError("Unexpected origin bibliography identity")
        seen.add(r["id"])
        found.append(
            {
                "pmid": r["id"],
                "title": r["title"][:300],
                "year": r.get("pubYear"),
                "status": "PUBLICATION_METADATA_ONLY",
            }
        )
    return sorted(found, key=lambda x: x["pmid"])


def incidence(raw, countries_raw):
    _, countries = public_health.records(countries_raw, 400)
    meta, rows = public_health.records(raw, 10000)
    seen = set()
    nations = {}
    aggregate_ids = set()
    for row in countries:
        code = row.get("id")
        region = row.get("region", {}).get("value")
        if (
            not isinstance(code, str)
            or not re.fullmatch(r"[A-Z0-9]{3}", code)
            or code in seen
            or not isinstance(region, str)
            or not region.strip()
        ):
            raise IntegrityError("Invalid economy metadata")
        seen.add(code)
        if region.strip() == "Aggregates":
            aggregate_ids.add(row["iso2Code"])
        else:
            nations[code] = region.strip()
    values = {}
    keys = set()
    for row in rows:
        if row.get("indicator", {}).get("id") != INDICATOR:
            raise IntegrityError("Incorrect disease indicator")
        code = row.get("countryiso3code")
        date = row.get("date")
        if (
            not isinstance(date, str)
            or not re.fullmatch(r"20\d\d", date)
            or not 2000 <= int(date) <= 2025
        ):
            raise IntegrityError("Invalid incidence date")
        year = int(date)
        if code == "" and row.get("country", {}).get("id") in aggregate_ids:
            code = "aggregate:" + row["country"]["id"]
        elif code not in seen:
            raise IntegrityError("Unknown incidence economy")
        if (code, year) in keys:
            raise IntegrityError("Duplicate incidence estimate")
        keys.add((code, year))
        x = row.get("value")
        if x is None:
            continue
        if type(x) not in (int, float) or not math.isfinite(x) or x < 0:
            raise IntegrityError("Invalid incidence estimate")
        if code in nations:
            values[code, year] = Fraction(str(x))
    if not values:
        raise IntegrityError("No usable incidence estimates")
    year = max(y for c, y in values)
    arr = sorted((c, v) for (c, y), v in values.items() if y == year)
    # Independent exact and floating-point reconstructions of descriptive statistics.
    med = median([v for c, v in arr])
    if abs(float(med) - median([float(v) for c, v in arr])) > 1e-8:
        raise IntegrityError("Incidence summary mismatch")
    return {
        "indicator": INDICATOR,
        "unit": "reported/estimated cases per 1,000 population at risk",
        "source": "WHO estimates via World Bank, CC BY 4.0",
        "latest_year": year,
        "first_year": min(y for c, y in values),
        "usable_economy_year_estimates": len(values),
        "economies": len(nations),
        "latest_economies_reported": len(arr),
        "latest_economies_missing": len(nations) - len(arr),
        "latest_median_unweighted": round(float(med), 8),
        "latest_positive_estimates": sum(v > 0 for c, v in arr),
        "latest_estimates": {c: round(float(v), 8) for c, v in arr},
        "region_counts": dict(sorted(Counter(nations[c] for c, v in arr).items())),
        "source_updated": meta.get("lastupdated"),
        "scope": "Aggregate surveillance estimates, not individual probability or disease mechanism; countries equally weighted, missing not imputed.",
    }


def assess(vault, source_refs, health_ref):
    if not isinstance(source_refs, dict) or not set(source_refs) <= SOURCES.keys():
        raise IntegrityError("Unregistered disease source")
    bodies = {key: source_body(vault, key, address) for key, address in source_refs.items()}
    query = health_question.replay(vault, health_ref) if health_ref else None
    if query and query["spec"]["term"] != "malaria":
        raise IntegrityError("Unrelated health question reference")
    statuses = {k: "UNRESOLVED_NO_VALIDATED_EVIDENCE" for k in FIELDS}
    who = {}
    hist = {}
    origin = []
    data = {}
    if "who_overview" in source_refs:
        who = who_details(bodies["who_overview"])
        for k, v in who["reference_sections"].items():
            if v:
                statuses[k] = "OFFICIAL_REFERENCE_LOCATED"
    if "history" in source_refs:
        hist = history_details(bodies["history"])
        if hist.get("historical_discovery_reference"):
            statuses["historical_discovery"] = "HISTORICAL_REFERENCE_LOCATED"
    if "origin_bibliography" in source_refs:
        origin = bibliography(bodies["origin_bibliography"])
        if origin:
            statuses["origin"] = "PUBLISHED_BIBLIOGRAPHY_LOCATED_NOT_REANALYZED"
    if {"incidence", "economies"} <= source_refs.keys():
        data = incidence(
            bodies["incidence"],
            bodies["economies"],
        )
        statuses["population_burden"] = "REPLAYED_AGGREGATE_ESTIMATES"
    return {
        "schema": SCHEMA,
        "topic": "malaria",
        "sources": source_refs,
        "health_reference_receipt": health_ref,
        "coverage": statuses,
        "who": who,
        "history": hist,
        "origin_references": origin,
        "incidence": data,
        "source_gaps": sorted(set(SOURCES) - set(source_refs)),
        "scope": SCOPE,
    }


def replay(vault, ref):
    data = json.loads(vault.get(ref))
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise IntegrityError("Unknown disease profile receipt")
    rebuilt = assess(vault, data["sources"], data["health_reference_receipt"])
    if digest(canonical(rebuilt)) != ref:
        raise IntegrityError("Disease profile replay mismatch")
    return rebuilt


def record_profile(vault, ref):
    report = replay(vault, ref)
    with closing(sqlite3.connect(vault.root / "disease-profiles.sqlite3", timeout=5)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS profiles(topic TEXT NOT NULL, receipt TEXT NOT NULL UNIQUE)"
        )
        db.execute("INSERT OR IGNORE INTO profiles VALUES(?,?)", (report["topic"], ref))


def latest(vault, topic):
    term = health_question.keywords(topic)
    path = vault.root / "disease-profiles.sqlite3"
    if not path.is_file():
        return {"topic": term, "status": "NO_RECORDED_PROFILE", "scope": SCOPE}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute(
            "SELECT receipt FROM profiles WHERE topic=? ORDER BY rowid DESC LIMIT 1", (term,)
        ).fetchone()
    if not row:
        return {"topic": term, "status": "NO_RECORDED_PROFILE", "scope": SCOPE}
    report = replay(vault, row[0])
    if report["topic"] != term:
        raise IntegrityError("Disease profile index mismatch")
    return {"receipt": row[0], "profile": report}


def run(vault, topic, fetcher=fetch):
    if health_question.keywords(topic) != "malaria":
        # No invented source coverage for unsupported disease adapters.
        return {
            "topic": health_question.keywords(topic),
            "status": "PROFILE_ADAPTER_NOT_REGISTERED",
            "reference": health_question.ask(vault.root, topic),
            "scope": SCOPE,
        }
    h = health_question.ask(vault.root, topic)
    refs = {}
    failed = {}
    for name in SOURCES:
        try:
            body = fetcher(name)
            # Isolate bad provider schema before it can enter the coverage receipt.
            if name == "who_overview":
                who_details(body)
            elif name == "history":
                history_details(body)
            elif name == "origin_bibliography":
                bibliography(body)
            else:
                public_health.records(body, 10000)
            refs[name] = capture(vault, name, body)
        except (
            ValueError,
            HTTPError,
            URLError,
            TimeoutError,
            OSError,
            KeyError,
            TypeError,
            AttributeError,
        ) as exc:
            failed[name] = type(exc).__name__
    if {"incidence", "economies"} <= refs.keys():
        try:
            incidence(
                source_body(vault, "incidence", refs["incidence"]),
                source_body(vault, "economies", refs["economies"]),
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            failed["incidence"] = "INVALID_SOURCE_PAIR"
            refs.pop("incidence")
    result = assess(vault, refs, h.get("reference_receipt"))
    ref = vault.put(canonical(result))
    if replay(vault, ref) != result:
        raise IntegrityError("Disease profile did not replay")
    record_profile(vault, ref)
    return {"receipt": ref, "profile": result, "failed_sources": failed}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vault", type=Path, required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--topic")
    g.add_argument("--replay")
    g.add_argument("--latest")
    a = p.parse_args(argv)
    os.umask(0o077)
    v = Vault(a.vault)
    print(
        json.dumps(
            replay(v, a.replay)
            if a.replay
            else latest(v, a.latest)
            if a.latest
            else run(v, a.topic),
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
