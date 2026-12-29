"""Public GBIF aggregate occurrence-record counts, not population estimates."""

from __future__ import annotations

import json
import re
import time
import uuid
from urllib.parse import urlencode, urlsplit, parse_qsl

from .invention import address, exact_int, keys, require
from . import online_research as online
from .catalog import utc

SCHEMA = "terramind.biodiversity-record-count.v1"
PROVIDER = "GBIF"
ENDPOINT = "https://api.gbif.org/v1/occurrence/search"
MAX_BYTES = 65536
SCOPE = "GBIF indexed occurrence-record count for a selected year; not individual organisms, abundance, species richness, population change or sampling effort."


def request_url(year):
    require(exact_int(year, 1700, 2100), "Year must be an integer in archival range 1700–2100")
    return ENDPOINT + "?" + urlencode({"year": year, "limit": 0})


def request_year(url):
    u = urlsplit(url)
    require(
        u.scheme == "https"
        and u.netloc == "api.gbif.org"
        and u.path == "/v1/occurrence/search"
        and not u.fragment,
        "Not a GBIF aggregate endpoint",
    )
    pairs = parse_qsl(u.query, strict_parsing=True, max_num_fields=2)
    q = dict(pairs)
    require(
        len(pairs) == 2
        and keys(q, "year limit")
        and q["limit"] == "0"
        and re.fullmatch(r"[0-9]{4}", q["year"]),
        "Not an aggregate-only GBIF query",
    )
    year = int(q["year"])
    require(url == request_url(year), "GBIF query does not match canonical request")
    return year


def unique(pairs):
    d = {}
    for k, v in pairs:
        require(k not in d, "Duplicate GBIF response field")
        d[k] = v
    return d


def count(raw):
    require(0 < len(raw) <= MAX_BYTES, "GBIF response exceeds byte budget")
    try:
        data = json.loads(raw, object_pairs_hook=unique)
    except RecursionError as exc:
        raise ValueError("GBIF response nesting limit") from exc
    require(
        isinstance(data, dict)
        and exact_int(data.get("count"), 0, 2**63 - 1)
        and type(data.get("limit")) is int
        and data["limit"] == 0
        and type(data.get("offset")) is int
        and data["offset"] == 0
        and data.get("results") == []
        and data.get("facets", []) == [],
        "Expected GBIF aggregate-only occurrence response",
    )
    return data["count"]


def validate(m):
    require(
        keys(m, "schema source_acquisition year record_count scope")
        and m["schema"] == SCHEMA
        and address(m["source_acquisition"])
        and exact_int(m["year"], 1700, 2100)
        and exact_int(m["record_count"], 0, 2**63 - 1)
        and m["scope"] == SCOPE,
        "Invalid biodiversity aggregate manifest",
    )


def derive(vault, ref):
    require(
        vault.manifest(ref)["schema"] == "terramind.acquisition.v1", "Expected GBIF acquisition"
    )
    a = vault.verify(ref)
    require(
        a["provider"] == PROVIDER
        and a["origin"] == "https"
        and a["format"] == "gbif-aggregate-json"
        and 0 < a["byte_size"] <= MAX_BYTES,
        "Invalid GBIF acquisition provenance",
    )
    year = request_year(a["source_uri"])
    return {
        "schema": SCHEMA,
        "source_acquisition": ref,
        "year": year,
        "record_count": count(vault.get(a["sha256"])),
        "scope": SCOPE,
    }


def verify_links(vault, m):
    require(
        derive(vault, m["source_acquisition"]) == m,
        "GBIF aggregate does not reproduce from original bytes",
    )


def decode(vault, ref):
    return vault.publish_manifest(derive(vault, ref))


def replay(vault, ref):
    require(vault.manifest(ref)["schema"] == SCHEMA, "Expected biodiversity aggregate manifest")
    vault.verify(ref)
    return ref


def acquire(vault, year, timeout=20, fetcher=online.fetch):
    """One aggregate-only public GET, with durable provider throttling."""
    url = request_url(year)
    require(exact_int(timeout, 2, 30), "Invalid GBIF request timeout")
    with online._run_state(vault) as db:
        wait = online._cooldown(db, "gbif")
        if wait > 5:
            raise ValueError("GBIF provider cooldown active; retry later")
        if wait:
            time.sleep(wait)
        online._pace(db, "gbif", 2.0)
        started = utc()
        try:
            raw, headers = fetcher({"provider": "gbif", "url": url}, timeout, MAX_BYTES)
        except online.FetchError as exc:
            if exc.retryable:
                online._pace(
                    db, "gbif", max(2, exc.retry_after or (30 if exc.code == "http-429" else 2))
                )
            raise
        require(
            isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES,
            "GBIF response exceeds byte budget",
        )
        # Do not persist an unexpected individual-record payload.
        count(raw)
        ref = vault.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": uuid.uuid4().hex,
                "started_at": started,
                "acquired_at": utc(),
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "source_uri": url,
                "provider": PROVIDER,
                "dataset_version": "live-index-aggregate",
                "format": "gbif-aggregate-json",
                "rights": "source-terms-review-required",
                "processing_level": "indexed occurrence-record count",
                "content_type": headers.get("content-type", ""),
                "etag": headers.get("etag", ""),
                "last_modified": headers.get("last-modified", ""),
                "expected_sha256": None,
                "byte_size": len(raw),
                "sha256": vault.put(raw),
            }
        )
        return decode(vault, ref)
