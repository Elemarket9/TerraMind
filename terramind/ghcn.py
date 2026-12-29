"""NOAA GHCN-Daily fixed-width observations; worldwide station identifiers."""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal
import re
from urllib.request import Request, urlopen
from pathlib import Path
from urllib.parse import urlsplit

from .vault import Vault, canonical

BASE = "https://www.ncei.noaa.gov/pub/data/ghcn/daily/"
FORMAT = BASE + "readme.txt"
DATASET = "NOAA/NCEI GHCN-Daily"
SOURCE_INFO = "https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily"
DOI = "https://doi.org/10.7289/V5D21VHZ"
TRANSFORM = "ghcn-dly-v1"
STATION = re.compile(r"[A-Z0-9]{11}")
ELEMENT = re.compile(r"[A-Z0-9]{4}")
# Only conversions explicitly documented in GHCN's format. Others retain
# their original integer representation; unit and scale stay unknown.
UNITS = {
    "PRCP": ("mm", 10),
    "SNOW": ("mm", 1),
    "SNWD": ("mm", 1),
    "TMAX": ("degC", 10),
    "TMIN": ("degC", 10),
}
MAX_INPUT = 32 * 1024 * 1024
MAX_OUTPUT = 128 * 1024 * 1024


def validate_station(station: str) -> str:
    if not STATION.fullmatch(station):
        raise ValueError("Expected an 11-character uppercase GHCN station ID")
    return station


def read_limited(path: Path) -> bytes:
    with Path(path).open("rb") as file:
        result = file.read(MAX_INPUT + 1)
    if not result or len(result) > MAX_INPUT:
        raise ValueError("Input empty or exceeds the configured 32 MiB limit")
    return result


def download(name: str) -> bytes:
    """Fetch only known official NOAA dataset paths, with finite size/time."""
    if name not in ("ghcnd-stations.txt", "ghcnd-version.txt") and not re.fullmatch(
        r"all/[A-Z0-9]{11}\.dly", name
    ):
        raise ValueError("Unsupported source path")
    request = Request(
        BASE + name, headers={"User-Agent": "TerraMind/0.1 public scientific observations"}
    )
    with urlopen(request, timeout=30) as response:
        if urlsplit(response.geturl()).hostname != "www.ncei.noaa.gov":
            raise ValueError("Unexpected NOAA download host")
        payload = response.read(MAX_INPUT + 1)
    if not payload or len(payload) > MAX_INPUT:
        raise ValueError("Empty or excessively large NOAA response")
    return payload


def station_metadata(raw: bytes, station: str) -> dict:
    validate_station(station)
    matches = [line for line in raw.decode("utf-8").splitlines() if line[:11] == station]
    if len(matches) != 1:
        raise ValueError("Station must resolve uniquely in the supplied metadata")
    line = matches[0]
    if len(line) < 71:
        raise ValueError("Incomplete station metadata record")
    lat, lon, elev = (Decimal(line[a:b].strip()) for a, b in ((12, 20), (21, 30), (31, 37)))
    if not all(x.is_finite() for x in (lat, lon, elev)) or not (
        -90 <= lat <= 90 and -180 <= lon <= 180
    ):
        raise ValueError("Invalid station coordinates")
    return {
        "station_id": station,
        "latitude": str(lat),
        "longitude": str(lon),
        "elevation_m": None if elev == Decimal("-999.9") else str(elev),
        "name": line[41:71].strip(),
        "metadata_kind": "station catalog snapshot",
        "historical_location_uncertainty": None,
    }


def parse_daily(raw: bytes, station: str):
    """Yield all actual calendar days, including explicit missing observations."""
    seen = set()
    text = raw.decode("ascii")
    lines = text.splitlines()
    if not lines:
        raise ValueError("Empty daily data")
    for lineno, line in enumerate(lines, 1):
        if len(line) != 269 or line[:11] != station:
            raise ValueError(f"Invalid record length or station at line {lineno}")
        year, month, element = int(line[11:15]), int(line[15:17]), line[17:21]
        if not ELEMENT.fullmatch(element):
            raise ValueError(f"Invalid element at line {lineno}")
        date(year, month, 1)
        key = (year, month, element)
        if key in seen:
            raise ValueError(f"Duplicate month/element at line {lineno}; raw input retained")
        seen.add(key)
        days = calendar.monthrange(year, month)[1]
        for day in range(1, 32):
            offset = 21 + (day - 1) * 8
            value = int(line[offset : offset + 5])
            measurement, quality, source = (line[offset + i].strip() or None for i in (5, 6, 7))
            if day > days:
                if value != -9999 or any((measurement, quality, source)):
                    raise ValueError(f"Unexpected observation outside calendar at line {lineno}")
                continue
            missing = value == -9999
            unit, scale = UNITS.get(element, (None, None))
            yield {
                "station_id": station,
                "observation_date": date(year, month, day).isoformat(),
                "time_precision": "source_daily",
                "timezone": None,
                "element": element,
                "raw_value": value,
                "normalized_value": None
                if missing or scale is None
                else str(Decimal(value) / scale),
                "unit": unit,
                "scale_divisor": scale,
                "missing": missing,
                "measurement_flag": measurement,
                "quality_flag": quality,
                "source_flag": source,
                "uncertainty": None,
                "calibration": None,
                "local_quality_flags": (
                    ["negative_nonnegative_quantity"]
                    if not missing and element in {"PRCP", "SNOW", "SNWD"} and value < 0
                    else []
                ),
                "source_line": lineno,
                "source_day_slot": day,
            }


def ingest(
    vault: Vault,
    station: str,
    stations: bytes,
    daily: bytes,
    version: bytes,
    origin: str = "local_input",
    acquisitions: dict[str, str] | None = None,
) -> str:
    validate_station(station)
    if origin not in ("local_input", "noaa_download", "noaa_harvester"):
        raise ValueError("Invalid provenance origin")
    if (origin == "noaa_harvester") != (acquisitions is not None):
        raise ValueError("Native NOAA provenance requires acquisition references")
    if acquisitions is not None:
        verified = native_inputs(vault, station, acquisitions)
        if verified != (stations, daily, version):
            raise ValueError("Native acquisition bytes do not match the requested snapshot")
    sources = {}
    for name, data, url in (
        ("stations", stations, BASE + "ghcnd-stations.txt"),
        ("daily", daily, BASE + "all/" + station + ".dly"),
        ("version", version, BASE + "ghcnd-version.txt"),
    ):
        if not data or len(data) > MAX_INPUT:
            raise ValueError("Empty or excessively large input")
        sources[name] = {"sha256": vault.put(data), "size_bytes": len(data), "reference_url": url}
    meta = station_metadata(stations, station)
    version_text = version.decode("utf-8").strip()
    if not version_text:
        raise ValueError("Dataset version is required")
    rows = bytearray()
    total = missing = flagged = unknown_units = locally_flagged = 0
    earliest = latest = None
    for row in parse_daily(daily, station):
        total += 1
        missing += row["missing"]
        flagged += row["quality_flag"] is not None
        unknown_units += row["unit"] is None
        locally_flagged += bool(row["local_quality_flags"])
        when = row["observation_date"]
        earliest = when if earliest is None else min(earliest, when)
        latest = when if latest is None else max(latest, when)
        rows.extend(canonical(row))
        if len(rows) > MAX_OUTPUT:
            raise ValueError(
                "Derived output exceeds 128 MiB; partition the source before ingesting"
            )
    if total == 0:
        raise ValueError("No observations")
    result = {
        "schema": "terramind.snapshot.v1",
        "dataset": DATASET,
        "source_version": version_text,
        "dataset_reference": SOURCE_INFO,
        "doi": DOI,
        "format_reference": FORMAT,
        "data_rights": "See source terms and source flags; do not redistribute without checking relevant rights.",
        "source_kind": "daily station summaries (not unprocessed instrument signals)",
        "transform": TRANSFORM,
        "origin": origin,
        "station": meta,
        "inputs": sources,
        "observations": {
            "sha256": vault.put(bytes(rows)),
            "format": "canonical-jsonl",
            "count": total,
            "missing_count": missing,
            "provider_flagged_count": flagged,
            "unknown_unit_count": unknown_units,
            "local_flagged_count": locally_flagged,
            "first_date": earliest,
            "last_date": latest,
        },
    }
    if acquisitions is not None:
        result["acquisitions"] = acquisitions
    return vault.publish_manifest(result)


def fetch(vault: Vault, station: str) -> str:
    validate_station(station)
    version = download("ghcnd-version.txt")
    stations = download("ghcnd-stations.txt")
    daily = download("all/" + station + ".dly")
    if download("ghcnd-version.txt") != version:
        raise ValueError("Provider updated during download; retry to capture one version")
    return ingest(vault, station, stations, daily, version, origin="noaa_download")


def native_inputs(
    vault: Vault, station: str, acquisitions: dict[str, str]
) -> tuple[bytes, bytes, bytes]:
    """Resolve native acquisition records without asserting more than their evidence."""
    validate_station(station)
    expected = {
        "stations": BASE + "ghcnd-stations.txt",
        "daily": BASE + "all/" + station + ".dly",
        "version": BASE + "ghcnd-version.txt",
        "version_after": BASE + "ghcnd-version.txt",
    }
    if not isinstance(acquisitions, dict) or acquisitions.keys() != expected.keys():
        raise ValueError(
            "Expected station catalog, daily file and before/after version acquisitions"
        )
    records = {}
    for name, url in expected.items():
        record = vault.verify(acquisitions[name])
        if (
            record.get("schema") != "terramind.acquisition.v1"
            or record["origin"] != "https"
            or record["source_uri"] != url
        ):
            raise ValueError(f"Wrong native source for {name}")
        if record["byte_size"] > MAX_INPUT:
            raise ValueError("Native GHCN input exceeds the parser limit")
        records[name] = record
    # Version evidence must bracket the files, not just be copied from an unrelated run.
    before, after = records["version"], records["version_after"]
    if acquisitions["version"] == acquisitions["version_after"]:
        raise ValueError("Independent before/after version acquisitions required")
    for name in ("stations", "daily"):
        if (
            not before["acquired_at"]
            <= records[name]["started_at"]
            <= records[name]["acquired_at"]
            <= after["started_at"]
        ):
            raise ValueError("Native version observations do not bracket input acquisitions")
    if before["sha256"] != after["sha256"]:
        raise ValueError("Provider version changed during native acquisition; retry")
    return tuple(vault.get(records[key]["sha256"]) for key in ("stations", "daily", "version"))


def ingest_native(vault: Vault, station: str, acquisitions: dict[str, str]) -> str:
    return ingest(
        vault,
        station,
        *native_inputs(vault, station, acquisitions),
        origin="noaa_harvester",
        acquisitions=acquisitions,
    )


def replay(vault: Vault, address: str) -> str:
    """Independently re-derive from immutable inputs, not mutable live URLs."""
    from .vault import IntegrityError

    manifest = vault.verify(address)
    if manifest.get("transform") != TRANSFORM or manifest.get("dataset") != DATASET:
        raise ValueError("Unsupported snapshot transform")
    refs = manifest["inputs"]
    reproduced = ingest(
        vault,
        manifest["station"]["station_id"],
        *(vault.get(refs[name]["sha256"]) for name in ("stations", "daily", "version")),
        origin=manifest["origin"],
        acquisitions=manifest.get("acquisitions"),
    )
    if reproduced != address:
        raise IntegrityError("Replayed snapshot does not match the original manifest")
    return reproduced
