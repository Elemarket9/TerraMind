"""Two actual solar observation products; no inferred labels or forecast data."""

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from .vault import canonical, IntegrityError

SOURCES = {
    "WDC-SILSO": {
        "url": "https://www.sidc.be/SILSO/DATA/SN_d_tot_V2.0.csv",
        "series_id": "silso-daily-sunspot-v2",
        "unit": "index",
        "instrument": "WDC-SILSO optical observer-network daily summary",
        "credit": "WDC-SILSO, Royal Observatory of Belgium, Brussels, DOI 10.24414/qnza-ac80",
        "rights": "CC-BY-NC-4.0; noncommercial research only; attribution required",
        "time_basis": "provider Gregorian day, aggregate observation summary",
    },
    "NRCan-DRAO": {
        "url": "https://www.spaceweather.gc.ca/solar_flux_data/daily_flux_values/fluxtable.txt",
        "series_id": "penticton-adjusted-f107-2000utc",
        "unit": "sfu",
        "instrument": "Dominion Radio Astrophysical Observatory 10.7 cm solar radio flux",
        "credit": "Natural Resources Canada / Dominion Radio Astrophysical Observatory",
        "rights": "Review provider data terms before redistribution",
        "time_basis": "20:00 UTC daily adjusted radio flux (Earth-Sun distance corrected)",
    },
}
MAX_INPUT = 10_000_000
MAX_ROWS = 100_000
MAX_OUTPUT = 64 * 1024 * 1024


def number(s):
    v = Decimal(s.strip())
    if not v.is_finite():
        raise ValueError("Non-finite solar observation field")
    return v


def silso_rows(raw):
    seen = set()
    for lineno, line in enumerate(raw.decode("ascii").splitlines(), 1):
        fields = line.split(";")
        if len(fields) != 8:
            raise ValueError("Unexpected SILSO daily column count")
        y, m, d, decimal_year, sn, sd, n, marker = map(str.strip, fields)
        day = date(int(y), int(m), int(d))
        decimal = number(decimal_year)
        value, spread, count = int(sn), number(sd), int(n)
        if day in seen or int(decimal) != day.year or marker not in ("0", "1"):
            raise IntegrityError("Invalid or duplicate sunspot date record")
        seen.add(day)
        reasons = []
        if value < 0 or spread < 0 or count <= 0:
            reasons.append("missing_or_invalid")
        if marker != "1":
            reasons.append("provisional")
        yield {
            "date": day.isoformat(),
            "value": str(value) if value >= 0 else None,
            "source_line": lineno,
            "stddev": str(spread) if spread >= 0 else None,
            "observation_count": count,
            "definitive": marker == "1",
            "decimal_year": str(decimal),
            "usable": not reasons,
            "quality_reasons": reasons,
        }


def flux_rows(raw):
    lines = raw.decode("ascii").splitlines()
    if (
        len(lines) < 3
        or lines[0].split()
        != [
            "fluxdate",
            "fluxtime",
            "fluxjulian",
            "fluxcarrington",
            "fluxobsflux",
            "fluxadjflux",
            "fluxursi",
        ]
        or len(lines[1].split()) != 7
        or any(set(s) != {"-"} for s in lines[1].split())
    ):
        raise ValueError("Unexpected radio flux archive header")
    groups = defaultdict(list)
    for lineno, line in enumerate(lines[2:], 3):
        fields = line.split()
        if len(fields) != 7:
            raise ValueError("Unexpected radio flux field count")
        ds, ts, jd, carr, observed, adjusted, ursi = fields
        day = datetime.strptime(ds, "%Y%m%d").date()
        time = datetime.strptime(ts, "%H%M%S").time()
        if time.hour != 20 or time.minute or time.second:
            continue
        nums = list(map(number, (jd, carr, observed, adjusted, ursi)))
        groups[day].append(
            {
                "source_line": lineno,
                "utc_time": "20:00:00Z",
                "julian_day": str(nums[0]),
                "carrington_rotation": str(nums[1]),
                "observed_sfu": str(nums[2]),
                "adjusted_sfu": str(nums[3]),
                "ursi_sfu": str(nums[4]),
            }
        )
    for day, rows in sorted(groups.items()):
        reasons = []
        if len(rows) != 1:
            reasons.append("duplicate_timestamp_ambiguous")
        if any(number(row["adjusted_sfu"]) <= 0 for row in rows):
            reasons.append("invalid_flux")
        yield {
            "date": day.isoformat(),
            "value": rows[0]["adjusted_sfu"] if len(rows) == 1 else None,
            "observations": rows,
            "usable": not reasons,
            "quality_reasons": reasons,
        }


def decode_solar(vault, address):
    record = vault.verify(address)
    source = SOURCES.get(record.get("provider"))
    if (
        record["schema"] != "terramind.acquisition.v1"
        or source is None
        or record["origin"] != "https"
        or record["source_uri"] != source["url"]
        or record["byte_size"] > MAX_INPUT
    ):
        raise ValueError("Expected verified public solar source acquisition")
    raw = vault.get(record["sha256"])
    decode = silso_rows if record["provider"] == "WDC-SILSO" else flux_rows
    counts = {"total": 0, "usable": 0, "unusable": 0}
    output = bytearray()
    for row in decode(raw):
        counts["total"] += 1
        counts["usable" if row["usable"] else "unusable"] += 1
        output.extend(canonical(row))
        if counts["total"] > MAX_ROWS or len(output) > MAX_OUTPUT:
            raise ValueError("Solar decoded artifact exceeds bound")
    if not counts["total"]:
        raise ValueError("No solar observations")
    return vault.publish_manifest(
        {
            "schema": "terramind.daily-series.v1",
            "algorithm": "barsack.solar-daily.v1",
            "source_acquisition": address,
            "provider": record["provider"],
            "series": source,
            "counts": counts,
            "rows": {"sha256": vault.put(bytes(output)), "count": counts["total"]},
        }
    )


def replay_solar(vault, address):
    m = vault.verify(address)
    if m["schema"] != "terramind.daily-series.v1":
        raise ValueError("Not a solar daily manifest")
    if decode_solar(vault, m["source_acquisition"]) != address:
        raise IntegrityError("Solar replay changed its address")
    return address
