"""NDBC public realtime surface-temperature observations; never a biology model."""

from datetime import datetime, timezone
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
import re

from .invention import require, keys, address
from .vault import canonical

SCHEMA = "terramind.ocean-sst-summary.v1"
ALGORITHM = "barsack.ndbc-realtime-temperature.v1"
SOURCE = re.compile(r"/data/realtime2/([A-Za-z0-9]{4,6})\.txt")
MAX_BYTES = 5_000_000
MAX_ROWS = 50_000


def _measurements(data):
    require(len(data) <= MAX_BYTES, "NDBC data exceeds source budget")
    lines = data.decode("ascii").splitlines()
    require(2 < len(lines) <= MAX_ROWS + 2, "Invalid NDBC row count")
    fields = lines[0].split()
    units = lines[1].split()
    require(
        fields[:5] == ["#YY", "MM", "DD", "hh", "mm"]
        and units[:5] == ["#yr", "mo", "dy", "hr", "mn"]
        and len(fields) == len(units)
        and len(set(fields[5:])) == len(fields[5:])
        and fields.count("WTMP") == 1
        and units[fields.index("WTMP")] == "degC",
        "Unknown NDBC temperature header or units",
    )
    index = fields.index("WTMP")
    rows = []
    counts = {"rows": 0, "eligible": 0, "missing": 0, "flagged": 0}
    seen = set()
    for line in lines[2:]:
        parts = line.split()
        require(len(parts) == len(fields), "Malformed NDBC row")
        t = datetime(*map(int, parts[:5]), tzinfo=timezone.utc).isoformat()
        require(t not in seen, "Duplicate NDBC timestamp")
        seen.add(t)
        counts["rows"] += 1
        raw = parts[index]
        if raw == "MM":
            counts["missing"] += 1
            continue
        try:
            v = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError("Invalid NDBC decimal temperature") from exc
        require(v.is_finite(), "Nonfinite NDBC temperature")
        # Broad local range flag, not provider quality certification.
        if v < Decimal(-5) or v > Decimal(50):
            counts["flagged"] += 1
            continue
        counts["eligible"] += 1
        rows.append((t, v))
    rows.sort()
    return counts, seen, rows


def parse(data):
    counts, seen, rows = _measurements(data)
    vals = [v for _, v in rows]
    result = {
        "counts": counts,
        "first_timestamp": min(seen),
        "last_timestamp": max(seen),
        "temperature_degC": None,
    }
    if vals:
        result["temperature_degC"] = {
            "minimum": str(min(vals)),
            "maximum": str(max(vals)),
            "mean": str((sum(vals) / len(vals)).quantize(Decimal("0.001"))),
        }
    return result


def validate(m):
    require(
        keys(m, "schema algorithm source station result evidence_kind")
        and m["schema"] == SCHEMA
        and m["algorithm"] == ALGORITHM
        and address(m["source"])
        and isinstance(m["station"], str)
        and re.fullmatch(r"[A-Za-z0-9]{4,6}", m["station"])
        and isinstance(m["result"], dict)
        and len(canonical(m["result"])) <= 8192
        and m["evidence_kind"] == "REALTIME_ENVIRONMENTAL_OBSERVATIONS_NOT_BIOLOGY",
        "Invalid NDBC summary",
    )


def compute(vault, acquisition):
    source = vault.verify(acquisition)
    require(
        source["schema"] == "terramind.acquisition.v1"
        and source["provider"] == "NOAA-NDBC"
        and source["origin"] == "https"
        and source["byte_size"] <= MAX_BYTES,
        "Expected native NOAA-NDBC acquisition",
    )
    url = urlsplit(source["source_uri"])
    match = SOURCE.fullmatch(url.path)
    require(
        url.scheme == "https"
        and url.netloc == "www.ndbc.noaa.gov"
        and not url.query
        and not url.fragment
        and match,
        "Unsupported NOAA-NDBC source URL",
    )
    out = {
        "schema": SCHEMA,
        "algorithm": ALGORITHM,
        "source": acquisition,
        "station": match.group(1),
        "result": parse(vault.get(source["sha256"])),
        "evidence_kind": "REALTIME_ENVIRONMENTAL_OBSERVATIONS_NOT_BIOLOGY",
    }
    validate(out)
    return out


def summarize(vault, source):
    return vault.publish_manifest(compute(vault, source))


def verify_links(vault, m):
    # Check acquisition schema before resolving a referenced manifest.
    require(
        vault.manifest(m["source"])["schema"] == "terramind.acquisition.v1",
        "Wrong NDBC evidence source",
    )
    require(compute(vault, m["source"]) == m, "NDBC evidence does not reproduce")


def replay(vault, a):
    m = vault.verify(a)
    require(m["schema"] == SCHEMA, "Expected NDBC summary")
    return a


def hourly_series(vault, ref):
    """Observed hourly medians, not interpolated or provider-certified means."""
    summary = vault.verify(ref)
    require(summary["schema"] == SCHEMA, "Expected NDBC summary")
    acquisition = vault.verify(summary["source"])
    _, seen, rows = _measurements(vault.get(acquisition["sha256"]))

    def tick(stamp):
        t = datetime.fromisoformat(stamp)
        return t.toordinal() * 24 + t.hour

    groups = defaultdict(list)
    for stamp, value in rows:
        groups[tick(stamp)].append(value)
    values = {}
    for hour, samples in groups.items():
        samples.sort()
        n = len(samples)
        values[hour] = (samples[(n - 1) // 2] + samples[n // 2]) / 2
    return min(map(tick, seen)), max(map(tick, seen)) + 1, values


def source_url(station):
    require(
        isinstance(station, str) and re.fullmatch(r"[A-Za-z0-9]{4,6}", station),
        "Invalid NDBC station identifier",
    )
    return f"https://www.ndbc.noaa.gov/data/realtime2/{station.lower()}.txt"


def acquire(vault, station, timeout=20, fetcher=None):
    """Bounded, rate-limited retrieval of the NDBC realtime standard product."""
    import time
    import uuid
    from . import online_research as online
    from .catalog import utc

    url = source_url(station)
    require(type(timeout) is int and 2 <= timeout <= 30, "Invalid NDBC timeout")
    fetcher = fetcher or online.fetch
    with online._run_state(vault) as db:
        wait = online._cooldown(db, "ndbc")
        if wait > 5:
            raise online.FetchError("provider-cooldown", True, int(wait) + 1)
        if wait:
            time.sleep(wait)
        online._pace(db, "ndbc", 2.0)
        started = utc()
        try:
            raw, headers = fetcher({"provider": "ndbc", "url": url}, timeout, MAX_BYTES)
        except online.FetchError as exc:
            if exc.retryable:
                online._pace(db, "ndbc", max(2, exc.retry_after or 2))
            raise
        require(
            isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES,
            "NDBC response exceeds source budget",
        )
        acquisition = vault.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": uuid.uuid4().hex,
                "started_at": started,
                "acquired_at": utc(),
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "source_uri": url,
                "provider": "NOAA-NDBC",
                "dataset_version": "realtime2-standard-meteorological",
                "format": "text",
                "rights": "Review NOAA NDBC data terms before redistribution",
                "processing_level": "realtime buoy observations",
                "content_type": headers.get("content-type", ""),
                "etag": headers.get("etag", ""),
                "last_modified": headers.get("last-modified", ""),
                "expected_sha256": None,
                "byte_size": len(raw),
                "sha256": vault.put(raw),
            }
        )
        return summarize(vault, acquisition)
