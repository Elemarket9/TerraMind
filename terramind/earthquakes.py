"""BARSACK: USGS Earthquake Catalog GeoJSON adapter with deterministic replay.

Preserves raw USGS event provenance, magnitudes, depths, coordinates and status.
Archived earthquake records are observational inputs, never seismic forecasts or alerts.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
import json
import re
import time
import uuid
from urllib.parse import parse_qsl, urlencode, urlsplit

from . import online_research as online
from .catalog import utc
from .invention import address, exact_int, keys, require, text

SCHEMA = "terramind.usgs-earthquakes.v1"
PROVIDER = "USGS-NEIC"
ENDPOINT = "https://earthquake.usgs.gov/fdsnws/event/1/query"
MAX_BYTES = 2 * 1024 * 1024
MAX_EVENTS = 500
MAX_WINDOW_DAYS = 31
SCOPE = (
    "USGS ComCat GeoJSON earthquake catalog snapshot for an operator-selected UTC "
    "date window and minimum magnitude; observational record only, never a seismic "
    "prediction, hazard forecast, or operational alert."
)
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
MAG_RE = re.compile(r"[0-9](?:\.[0-9])?")


def _parse_date(value: str) -> date:
    require(
        isinstance(value, str) and DATE_RE.fullmatch(value) is not None,
        "Invalid USGS ISO date (YYYY-MM-DD)",
    )
    return date.fromisoformat(value)


def _parse_decimal(value) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("Invalid numeric field in USGS response") from exc
    require(dec.is_finite(), "Non-finite numeric field in USGS response")
    return format(dec.normalize(), "f")


def request_url(
    start_date: str, end_date: str, min_magnitude: str = "4.0", limit: int = 200
) -> str:
    start, end = _parse_date(start_date), _parse_date(end_date)
    require(
        start <= end and (end - start).days <= MAX_WINDOW_DAYS,
        f"USGS date window must be 0..{MAX_WINDOW_DAYS} days",
    )
    require(
        isinstance(min_magnitude, str) and MAG_RE.fullmatch(min_magnitude) is not None,
        "Invalid USGS minimum magnitude",
    )
    require(exact_int(limit, 1, MAX_EVENTS), f"USGS limit must be 1..{MAX_EVENTS}")
    return (
        ENDPOINT
        + "?"
        + urlencode(
            {
                "format": "geojson",
                "starttime": start_date,
                "endtime": end_date,
                "minmagnitude": min_magnitude,
                "orderby": "time-asc",
                "limit": limit,
            }
        )
    )


def request_params(url: str) -> tuple[str, str, str, int]:
    u = urlsplit(url)
    require(
        u.scheme == "https"
        and u.netloc == "earthquake.usgs.gov"
        and u.path == "/fdsnws/event/1/query"
        and not u.fragment,
        "Not an approved USGS earthquake endpoint",
    )
    pairs = parse_qsl(u.query, strict_parsing=True, max_num_fields=6)
    q = dict(pairs)
    require(
        len(pairs) == 6
        and keys(q, "format starttime endtime minmagnitude orderby limit")
        and q["format"] == "geojson"
        and q["orderby"] == "time-asc"
        and q["limit"].isdecimal(),
        "Not a canonical USGS earthquake query",
    )
    limit = int(q["limit"])
    canonical_url = request_url(q["starttime"], q["endtime"], q["minmagnitude"], limit)
    require(url == canonical_url, "USGS query does not match canonical request")
    return q["starttime"], q["endtime"], q["minmagnitude"], limit


def parse_events(raw: bytes, limit: int = MAX_EVENTS) -> list[dict]:
    require(0 < len(raw) <= MAX_BYTES, "USGS response exceeds byte budget")
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Malformed USGS GeoJSON payload") from exc
    require(
        isinstance(payload, dict)
        and payload.get("type") == "FeatureCollection"
        and isinstance(payload.get("features"), list),
        "Expected USGS GeoJSON FeatureCollection",
    )
    features = payload["features"]
    require(len(features) <= limit, "USGS feature count exceeds query limit")
    events: list[dict] = []
    for item in features:
        if not isinstance(item, dict) or item.get("type") != "Feature":
            raise ValueError("Invalid USGS GeoJSON feature")
        props = item.get("properties")
        geom = item.get("geometry")
        if not isinstance(props, dict) or not isinstance(geom, dict):
            raise ValueError("Missing USGS feature properties or geometry")
        coords = geom.get("coordinates")
        if not isinstance(coords, list) or len(coords) < 3:
            raise ValueError("Invalid USGS coordinates")
        event_id = item.get("id")
        when_ms = props.get("time")
        require(isinstance(event_id, str) and 1 <= len(event_id) <= 64, "Invalid USGS event id")
        require(exact_int(when_ms, -(2**62), 2**62), "Invalid USGS event timestamp")
        mag = _parse_decimal(props.get("mag"))
        depth_km = _parse_decimal(coords[2])
        lon = _parse_decimal(coords[0])
        lat = _parse_decimal(coords[1])
        events.append(
            {
                "id": event_id,
                "time_ms": when_ms,
                "mag": mag,
                "mag_type": str(props.get("magType") or "")[:32],
                "depth_km": depth_km,
                "lat": lat,
                "lon": lon,
                "place": str(props.get("place") or "")[:200],
                "status": str(props.get("status") or "")[:32],
                "tsunami": int(bool(props.get("tsunami"))),
            }
        )
    events.sort(key=lambda e: (e["time_ms"], e["id"]))
    return events


def validate(m: dict) -> None:
    require(
        keys(
            m,
            "schema source_acquisition start_date end_date min_magnitude limit "
            "event_count max_magnitude events scope",
        )
        and m["schema"] == SCHEMA
        and address(m["source_acquisition"])
        and DATE_RE.fullmatch(str(m["start_date"])) is not None
        and DATE_RE.fullmatch(str(m["end_date"])) is not None
        and MAG_RE.fullmatch(str(m["min_magnitude"])) is not None
        and exact_int(m["limit"], 1, MAX_EVENTS)
        and exact_int(m["event_count"], 0, MAX_EVENTS)
        and isinstance(m["events"], list)
        and len(m["events"]) == m["event_count"]
        and (m["max_magnitude"] is None or isinstance(m["max_magnitude"], str))
        and m["scope"] == SCOPE,
        "Invalid USGS earthquakes manifest",
    )


def derive(vault, ref: str) -> dict:
    require(
        vault.manifest(ref)["schema"] == "terramind.acquisition.v1",
        "Expected USGS acquisition manifest",
    )
    acq = vault.verify(ref)
    require(
        acq["provider"] == PROVIDER
        and acq["origin"] == "https"
        and acq["format"] == "usgs-comcat-geojson"
        and 0 < acq["byte_size"] <= MAX_BYTES,
        "Invalid USGS acquisition provenance",
    )
    start_date, end_date, min_mag, limit = request_params(acq["source_uri"])
    events = parse_events(vault.get(acq["sha256"]), limit)
    mags = [Decimal(e["mag"]) for e in events if e["mag"] is not None]
    max_mag = format(max(mags).normalize(), "f") if mags else None
    return {
        "schema": SCHEMA,
        "source_acquisition": ref,
        "start_date": start_date,
        "end_date": end_date,
        "min_magnitude": min_mag,
        "limit": limit,
        "event_count": len(events),
        "max_magnitude": max_mag,
        "events": events,
        "scope": SCOPE,
    }


def verify_links(vault, m: dict) -> None:
    require(
        derive(vault, m["source_acquisition"]) == m,
        "USGS earthquake catalog does not reproduce from archived bytes",
    )


def decode(vault, ref: str) -> str:
    return vault.publish_manifest(derive(vault, ref))


def replay(vault, ref: str) -> str:
    require(vault.manifest(ref)["schema"] == SCHEMA, "Expected USGS earthquakes manifest")
    vault.verify(ref)
    return ref


def acquire(
    vault,
    start_date: str,
    end_date: str,
    min_magnitude: str = "4.0",
    limit: int = 200,
    timeout: int = 20,
    fetcher=online.fetch,
) -> str:
    """Fetch one bounded USGS ComCat GeoJSON window with durable provider throttling."""
    url = request_url(start_date, end_date, min_magnitude, limit)
    require(exact_int(timeout, 2, 30), "Invalid USGS request timeout")
    with online._run_state(vault) as db:
        wait = online._cooldown(db, "usgs")
        if wait > 5:
            raise online.FetchError("provider-cooldown", True, int(wait) + 1)
        if wait:
            time.sleep(wait)
        online._pace(db, "usgs", 2.0)
        started = utc()
        try:
            raw, headers = fetcher({"provider": "usgs", "url": url}, timeout, MAX_BYTES)
        except online.FetchError as exc:
            if exc.retryable:
                online._pace(
                    db, "usgs", max(2, exc.retry_after or (30 if exc.code == "http-429" else 2))
                )
            raise
        require(
            isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES,
            "USGS response exceeds byte budget",
        )
        parse_events(raw, limit)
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
                "dataset_version": "fdsnws-event-1",
                "format": "usgs-comcat-geojson",
                "rights": "Public Domain (USGS)",
                "processing_level": "catalog-events",
                "content_type": headers.get("content-type", ""),
                "etag": headers.get("etag", ""),
                "last_modified": headers.get("last-modified", ""),
                "expected_sha256": None,
                "byte_size": len(raw),
                "sha256": vault.put(raw),
            }
        )
        return decode(vault, ref)
