"""NDBC public realtime surface-temperature observations; never a biology model."""

from datetime import datetime, timezone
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


def parse(data):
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
