"""BARSACK: NOAA CO-OPS six-minute coastal water levels, preserving QC."""

from __future__ import annotations
from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit

from .invention import address, exact_int, keys, require, text
from .queue import Request
from .vault import canonical, IntegrityError

SCHEMA = "terramind.ocean-water-level.v1"
ALGORITHM = "barsack.noaa-coops-water-level.v1"
PROVIDER = "NOAA-COOPS"
ENDPOINT = "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
MAX_INPUT = 2 * 1024 * 1024
MAX_ROWS = 7 * 240
MAX_OUTPUT = 2 * 1024 * 1024
FIXED = {
    "product": "water_level",
    "datum": "MLLW",
    "time_zone": "gmt",
    "units": "metric",
    "format": "json",
    "application": "TerraMind",
}


def selection(station, start, end):
    require(
        isinstance(station, str) and re.fullmatch(r"[0-9]{7}", station),
        "CO-OPS station requires seven digits",
    )
    require(
        all(isinstance(s, str) and re.fullmatch(r"[0-9]{8}", s) for s in (start, end)),
        "CO-OPS dates require YYYYMMDD",
    )
    low, high = [datetime.strptime(s, "%Y%m%d").date() for s in (start, end)]
    require(0 <= (high - low).days < 7, "CO-OPS request requires one to seven inclusive days")
    return {"station": station, "begin_date": start, "end_date": end}


def request(station, start, end):
    query = {**selection(station, start, end), **FIXED}
    return Request(
        ENDPOINT + "?" + urlencode(query),
        PROVIDER,
        "datagetter-water-level",
        "json",
        "Review NOAA CO-OPS data terms before redistribution",
        "six-minute water level observation product",
        MAX_INPUT,
    )


def acquisition_selection(vault, ref):
    require(vault.manifest(ref)["schema"] == "terramind.acquisition.v1", "Expected acquisition")
    record = vault.verify(ref)
    url = urlsplit(record["source_uri"])
    require(
        record["provider"] == PROVIDER
        and record["origin"] == "https"
        and record["format"] == "json"
        and url.scheme == "https"
        and url.netloc == "api.tidesandcurrents.noaa.gov"
        and url.path == "/api/prod/datagetter"
        and not url.fragment
        and record["byte_size"] <= MAX_INPUT,
        "Expected bounded NOAA CO-OPS observation acquisition",
    )
    pairs = parse_qsl(url.query, keep_blank_values=True, strict_parsing=True, max_num_fields=12)
    query = dict(pairs)
    require(
        len(pairs) == len(query)
        and set(query) == set(FIXED) | {"station", "begin_date", "end_date"}
        and all(query[k] == v for k, v in FIXED.items()),
        "Unsupported water level request context",
    )
    return record, selection(query["station"], query["begin_date"], query["end_date"])


def numeric(value, *, missing=False):
    require(isinstance(value, str) and len(value) <= 32, "Invalid water level numeric field")
    if missing and value == "":
        return None
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise IntegrityError("Invalid water level number") from exc
    require(
        parsed.is_finite() and abs(parsed) <= Decimal("1000000"),
        "Invalid water level numeric magnitude",
    )
    return parsed


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate NOAA response field")
        result[key] = value
    return result


def rows(raw, query):
    try:
        data = json.loads(raw, object_pairs_hook=unique_object)
    except RecursionError as exc:
        raise IntegrityError("Water level response nesting exceeds parser capacity") from exc
    require(
        keys(data, "metadata data")
        and isinstance(data["metadata"], dict)
        and isinstance(data["data"], list)
        and 1 <= len(data["data"]) <= MAX_ROWS,
        "Expected nonempty NOAA observation response",
    )
    meta = data["metadata"]
    require(
        keys(meta, "id name lat lon")
        and meta["id"] == query["station"]
        and text(meta["name"], 200)
        and abs(numeric(meta["lat"])) <= 90
        and abs(numeric(meta["lon"])) <= 180,
        "NOAA station metadata mismatch",
    )
    low, high = [datetime.strptime(query[k], "%Y%m%d").date() for k in ("begin_date", "end_date")]
    expected = ((high - low).days + 1) * 240
    seen = set()
    result = []
    for item in data["data"]:
        require(
            keys(item, "t v s f q") and isinstance(item["t"], str) and len(item["t"]) == 16,
            "Invalid water level row",
        )
        t = datetime.strptime(item["t"], "%Y-%m-%d %H:%M")
        require(
            t.strftime("%Y-%m-%d %H:%M") == item["t"]
            and low <= t.date() <= high
            and t.minute % 6 == 0
            and t not in seen,
            "Invalid, duplicate or out-of-window water level time",
        )
        seen.add(t)
        value, sigma = numeric(item["v"], missing=True), numeric(item["s"], missing=True)
        require(
            item["q"] in ("p", "v")
            and isinstance(item["f"], str)
            and re.fullmatch(r"[0-9]{1,3}(?:,[01]){3}", item["f"]),
            "Invalid water level QC fields",
        )
        flags = item["f"].split(",")
        require(item["q"] != "v" or flags[0] in ("0", "1"), "Invalid verified quality flag")
        reasons = []
        if item["q"] != "v":
            reasons.append("preliminary")
        if any(f != "0" for f in flags):
            reasons.append("provider_flagged")
        if value is None:
            reasons.append("missing_level")
        if sigma is None or sigma < 0:
            reasons.append("missing_or_invalid_sigma")
        result.append(
            {
                "time_utc": t.strftime("%Y-%m-%dT%H:%M:00Z"),
                "level_m": item["v"] if value is not None else None,
                "sigma_m": item["s"] if sigma is not None else None,
                "provider_flags": item["f"],
                "quality": item["q"],
                "usable": not reasons,
                "quality_reasons": reasons,
            }
        )
    result.sort(key=lambda row: row["time_utc"])
    usable = sum(row["usable"] for row in result)
    return (
        meta,
        result,
        {
            "expected": expected,
            "present": len(result),
            "usable": usable,
            "unusable": len(result) - usable,
            "missing_timestamps": expected - len(result),
        },
    )


def validate(m):
    require(
        keys(m, "schema algorithm source_acquisition selection station counts rows")
        and m["schema"] == SCHEMA
        and m["algorithm"] == ALGORITHM
        and address(m["source_acquisition"])
        and keys(m["selection"], "station begin_date end_date"),
        "Invalid water level manifest",
    )
    require(
        selection(
            m["selection"]["station"], m["selection"]["begin_date"], m["selection"]["end_date"]
        )
        == m["selection"],
        "Invalid water level selection",
    )
    station, counts, desc = m["station"], m["counts"], m["rows"]
    require(
        keys(station, "id name lat lon")
        and station["id"] == m["selection"]["station"]
        and text(station["name"], 200)
        and abs(numeric(station["lat"])) <= 90
        and abs(numeric(station["lon"])) <= 180,
        "Invalid station metadata",
    )
    expected = (
        (
            datetime.strptime(m["selection"]["end_date"], "%Y%m%d")
            - datetime.strptime(m["selection"]["begin_date"], "%Y%m%d")
        ).days
        + 1
    ) * 240
    require(
        keys(counts, "expected present usable unusable missing_timestamps")
        and all(exact_int(v, 0, MAX_ROWS) for v in counts.values())
        and counts["expected"] == expected
        and counts["present"] >= 1
        and counts["usable"] + counts["unusable"] == counts["present"]
        and counts["present"] + counts["missing_timestamps"] == counts["expected"]
        and keys(desc, "sha256 count")
        and address(desc["sha256"])
        and exact_int(desc["count"], 1, MAX_ROWS)
        and desc["count"] == counts["present"],
        "Invalid water level row counts",
    )


def decode(vault, ref):
    record, query = acquisition_selection(vault, ref)
    station, decoded, counts = rows(vault.get(record["sha256"]), query)
    data = b"".join(canonical(row) for row in decoded)
    require(len(data) <= MAX_OUTPUT, "Decoded ocean observation output exceeds bound")
    return vault.publish_manifest(
        {
            "schema": SCHEMA,
            "algorithm": ALGORITHM,
            "source_acquisition": ref,
            "selection": query,
            "station": station,
            "counts": counts,
            "rows": {"sha256": vault.put(data), "count": len(decoded)},
        }
    )


def verify_links(vault, m):
    _, query = acquisition_selection(vault, m["source_acquisition"])
    require(query == m["selection"], "Water level provenance mismatch")
    desc = m["rows"]
    require(
        vault.verify_blob(desc["sha256"]) <= MAX_OUTPUT
        and len(vault.get(desc["sha256"]).splitlines()) == desc["count"],
        "Water level artifact bound/count mismatch",
    )


def replay(vault, ref):
    require(vault.manifest(ref)["schema"] == SCHEMA, "Expected ocean observation manifest")
    m = vault.verify(ref)
    require(
        decode(vault, m["source_acquisition"]) == ref,
        "Ocean observation replay changed its address",
    )
    return ref
