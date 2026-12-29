"""Bounded NASA Exoplanet Archive KOI comparison; not a planet confirmation."""

import json
import math
import re
import time
import uuid
from urllib.parse import urlencode

from . import online_research as online
from .catalog import utc
from .invention import address, exact_int, keys, require

CATALOG = "terramind.planet-catalog.v1"
SCREEN = "terramind.planet-screen.v1"
ENDPOINT = "https://exoplanetarchive.ipac.caltech.edu/TAP/sync"
PROVIDER = "NASA-EXOPLANET-ARCHIVE-KOI"
MAX_ROWS = 100
SCOPE = "Period and harmonic comparison with an archived cumulative KOI snapshot only; absence of a match is not novelty or planetary confirmation."
FIELDS = "kepid kepoi_name kepler_name koi_disposition koi_period"


def url(target):
    require(exact_int(target, 1, 999999999), "Invalid Kepler target identifier")
    query = f"select top {MAX_ROWS + 1} kepid,kepoi_name,kepler_name,koi_disposition,koi_period from cumulative where kepid={target} order by kepoi_name"
    return ENDPOINT + "?" + urlencode({"query": query, "format": "json"})


def parse(raw, target):
    require(0 < len(raw) <= online.MAX_BYTES, "KOI response exceeds byte budget")

    def unique(pairs):
        d = {}
        for k, v in pairs:
            require(k not in d, "Duplicate KOI JSON field")
            d[k] = v
        return d

    try:
        rows = json.loads(raw, object_pairs_hook=unique)
    except RecursionError as exc:
        raise ValueError("KOI JSON nesting limit") from exc
    require(
        isinstance(rows, list) and len(rows) <= MAX_ROWS,
        "Incomplete or oversized KOI catalogue response",
    )
    names = set()
    for row in rows:
        require(
            keys(row, FIELDS)
            and type(row["kepid"]) is int
            and row["kepid"] == target
            and isinstance(row["kepoi_name"], str)
            and re.fullmatch(r"K[0-9]{5}\.[0-9]{2}", row["kepoi_name"])
            and row["kepoi_name"] not in names
            and (
                row["kepler_name"] is None
                or isinstance(row["kepler_name"], str)
                and len(row["kepler_name"]) <= 80
            )
            and row["koi_disposition"]
            in ("CONFIRMED", "CANDIDATE", "FALSE POSITIVE", "NOT DISPOSITIONED")
            and (
                row["koi_period"] is None
                or type(row["koi_period"]) in (int, float)
                and math.isfinite(row["koi_period"])
                and 0 < row["koi_period"] <= 100000
            ),
            "Invalid KOI record",
        )
        names.add(row["kepoi_name"])
    return sorted(rows, key=lambda r: r["kepoi_name"])


def derive(vault, target, acquisition):
    require(
        vault.manifest(acquisition)["schema"] == "terramind.acquisition.v1",
        "Expected KOI acquisition",
    )
    a = vault.verify(acquisition)
    require(
        a["provider"] == PROVIDER
        and a["source_uri"] == url(target)
        and a["origin"] == "https"
        and a["format"] == "koi-json"
        and 0 < a["byte_size"] <= online.MAX_BYTES,
        "KOI provenance mismatch",
    )
    return {
        "schema": CATALOG,
        "target": target,
        "acquisition": acquisition,
        "records": parse(vault.get(a["sha256"]), target),
        "scope": SCOPE,
    }


def acquire(vault, target, timeout=20, fetcher=online.fetch):
    uri = url(target)
    require(exact_int(timeout, 2, 30), "Invalid KOI timeout")
    with online._run_state(vault) as db:
        delay = online._cooldown(db, "koi")
        if delay > 5:
            raise ValueError("KOI provider cooldown active")
        if delay:
            time.sleep(delay)
        online._pace(db, "koi", 2)
        started = utc()
        try:
            raw, headers = fetcher({"provider": "koi", "url": uri}, timeout, online.MAX_BYTES)
        except online.FetchError as exc:
            if exc.retryable:
                online._pace(
                    db, "koi", max(2, exc.retry_after or (30 if exc.code == "http-429" else 2))
                )
            raise
        parse(raw, target)
        a = vault.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": uuid.uuid4().hex,
                "started_at": started,
                "acquired_at": utc(),
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "source_uri": uri,
                "provider": PROVIDER,
                "dataset_version": "live-cumulative-koi",
                "format": "koi-json",
                "rights": "source-terms-review-required",
                "processing_level": "KOI catalogue metadata",
                "content_type": headers.get("content-type", ""),
                "etag": headers.get("etag", ""),
                "last_modified": headers.get("last-modified", ""),
                "expected_sha256": None,
                "byte_size": len(raw),
                "sha256": vault.put(raw),
            }
        )
        return vault.publish_manifest(derive(vault, target, a))


def compare(period, records):
    matches = []
    for r in records:
        p = r["koi_period"]
        if p is None:
            continue
        ratio = period / p
        for harmonic in (0.5, 1.0, 2.0):
            delta = abs(ratio - harmonic) / harmonic
            if delta <= 0.01:
                matches.append(
                    {
                        "koi": r["kepoi_name"],
                        "disposition": r["koi_disposition"],
                        "period_ratio": harmonic,
                        "relative_difference": delta,
                    }
                )
    return matches


def screen_value(vault, challenge, catalog):
    from .astronomy import replay_dimming_challenge

    require(
        vault.manifest(challenge)["schema"] == "terramind.dimming-challenge.v1",
        "Expected challenged transit hypothesis",
    )
    replay_dimming_challenge(vault, challenge)
    c = vault.manifest(challenge)
    h = vault.manifest(c["hypothesis"])
    require(vault.manifest(catalog)["schema"] == CATALOG, "Expected KOI catalog")
    k = vault.verify(catalog)
    require(h["target"] == k["target"], "KOI target differs from transit hypothesis")
    period = h["candidates"][0]["period_days"]
    matches = compare(period, k["records"])
    outcome = (
        "CHALLENGE_NOT_SURVIVED"
        if c["verdict"] != "survives_registered_checks"
        else "CATALOG_PERIOD_OR_HARMONIC_MATCH"
        if matches
        else "CATALOG_PERIOD_MISSING"
        if any(r["koi_period"] is None for r in k["records"])
        else "UNMATCHED_IN_SNAPSHOT_REQUIRES_FOLLOWUP"
    )
    return {
        "schema": SCREEN,
        "challenge": challenge,
        "catalog": catalog,
        "target": h["target"],
        "period_days": period,
        "matches": matches,
        "outcome": outcome,
        "scope": SCOPE,
    }


def screen(vault, challenge, catalog):
    return vault.publish_manifest(screen_value(vault, challenge, catalog))


def validate(m):
    if m["schema"] == CATALOG:
        require(
            keys(m, "schema target acquisition records scope")
            and address(m["acquisition"])
            and exact_int(m["target"], 1, 999999999)
            and m["scope"] == SCOPE,
            "Invalid KOI catalog",
        )
    else:
        require(
            m["schema"] == SCREEN
            and keys(m, "schema challenge catalog target period_days matches outcome scope")
            and address(m["challenge"])
            and address(m["catalog"])
            and m["scope"] == SCOPE,
            "Invalid planet screen",
        )


def verify_links(vault, m):
    expected = (
        derive(vault, m["target"], m["acquisition"])
        if m["schema"] == CATALOG
        else screen_value(vault, m["challenge"], m["catalog"])
    )
    require(expected == m, "Planet catalogue or screen does not reproduce")


def replay(vault, ref):
    require(
        vault.manifest(ref)["schema"] in (CATALOG, SCREEN), "Expected planet catalogue or screen"
    )
    vault.verify(ref)
    return ref
