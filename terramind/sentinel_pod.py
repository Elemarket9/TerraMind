"""Validate historical civilian Copernicus Earth Explorer orbit-file metadata.

Format: Copernicus POD Service File Format Specification (GMV-CPOD3-FFS-0001),
sections 4.2.8, 4.4.8 and the POE appendix:
https://sentinels.copernicus.eu/documents/d/sentinel/copernicus-pod-service-file-format-specification

This is a bounded source-integrity and calibration-input audit, not an orbital
propagator or a geolocation solution. It does not emit individual state vectors,
future positions, ground tracks, or observation schedules. Original source bytes
remain in the authorized local Vault. No frame transformations, interpolation,
predicted orbit products, attitude estimates or image corrections are made.
A narrow SP3-d profile audits historical Sentinel-6A (L40) calibration metadata.
"""

from __future__ import annotations

import gzip
import re
import stat
import zlib
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from .invention import address, exact_int, keys, require
from .vault import IntegrityError, digest

SCHEMA = "terramind.sentinel-pod.v1"
ALGORITHM = "barsack.sentinel-pod-eof-summary.v1"
ALGORITHM_SP3 = "barsack.sentinel-pod-sp3d-summary.v1"
SP3_FORMATS = frozenset({"sentinel-pod-sp3", "sentinel-pod-sp3-gzip"})
PROVIDER = "Copernicus-CDSE"
SCOPE = "historical orbit-file metadata and provider quality; not geolocation accuracy"
MAX_INPUT = 16 * 1024 * 1024
MAX_XML = 16 * 1024 * 1024
MAX_MEMBERS = 32
MAX_ROWS = 20000
MAX_NODES = MAX_ROWS * 12 + 100
MAX_SPAN_US = 7 * 86400 * 1_000_000
MAX_GAP_US = MAX_SPAN_US
OFFICIAL_HOSTS = {"download.dataspace.copernicus.eu", "zipper.dataspace.copernicus.eu"}
PRODUCTS = {
    "1": frozenset({"AUX_POEORB", "AUX_RESORB", "AUX_MOEORB"}),
    "2": frozenset({"AUX_POEORB"}),
    "3": frozenset({"AUX_POEORB", "AUX_MOEORB"}),
}
QUALITIES = frozenset(
    {
        "NOMINAL",
        "DEGRADED-OBSPERCENTAGE",
        "DEGRADED-OBSNUMBER",
        "DEGRADED-OBSRESIDUALS",
        "DEGRADED-MANOEUVRE",
        "DEGRADED-NAVSOL",
        "DEGRADED-GAP",
        "DEGRADED-OVERLAP",
    }
)
VECTOR_UNITS = {"X": "m", "Y": "m", "Z": "m", "VX": "m/s", "VY": "m/s", "VZ": "m/s"}
STAMP = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?"


def _epoch(value, scale="UTC"):
    require(
        isinstance(value, str) and re.fullmatch(scale + "=" + STAMP, value),
        "Invalid Earth Explorer timestamp or time scale",
    )
    try:
        return datetime.fromisoformat(value[len(scale) + 1 :])
    except ValueError as exc:
        raise IntegrityError("Unsupported or invalid Earth Explorer timestamp") from exc


def _utc(value):
    return value.isoformat(timespec="microseconds") + "Z"


def _canonical_utc(value):
    require(isinstance(value, str) and value.endswith("Z"), "Expected UTC metadata")
    parsed = _epoch("UTC=" + value[:-1])
    require(_utc(parsed) == value, "Expected canonical UTC timestamp")
    return parsed


def _micros(delta):
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


def _mission(mission, filename, product):
    match = re.fullmatch(r"Sentinel-([123])([A-D])", mission) if isinstance(mission, str) else None
    require(match is not None, "Unsupported civilian Sentinel Earth Explorer mission")
    require(
        isinstance(product, str) and product in PRODUCTS[match[1]],
        "Unsupported historical Sentinel orbit product",
    )
    prefix = f"S{match[1]}{match[2]}_OPER_{product}_"
    require(
        isinstance(filename, str)
        and len(filename) <= 180
        and re.fullmatch(r"[A-Z0-9_]+", filename)
        and filename.startswith(prefix)
        and len(filename) > len(prefix),
        "Orbit filename, mission or product mismatch",
    )


def _member_path(name):
    require(
        isinstance(name, str)
        and 0 < len(name) <= 300
        and "\\" not in name
        and all(32 <= ord(x) < 127 for x in name),
        "Invalid POD ZIP member name",
    )
    p = PurePosixPath(name)
    require(
        not p.is_absolute()
        and p.as_posix() == name
        and not any(part in {".", ".."} or ":" in part for part in p.parts)
        and bool(p.parts),
        "Unsafe POD ZIP member path",
    )
    return p


def _payload(data, format_, member):
    if format_ == "sentinel-pod-xml" or format_ in SP3_FORMATS:
        require(member is None, "Direct POD payload requires no ZIP member")
        return data
    require(format_ == "sentinel-product-zip" and member is not None, "Select one EOF ZIP member")
    _member_path(member)
    require(member.lower().endswith((".eof", ".sp3", ".sp3.gz")), "Select an EOF or SP3 member")
    try:
        with ZipFile(BytesIO(data)) as z:
            entries = z.infolist()
            require(1 <= len(entries) <= MAX_MEMBERS, "POD ZIP member cap exceeded")
            names = set()
            expanded = 0
            for entry in entries:
                require(entry.orig_filename == entry.filename, "POD ZIP member name truncated")
                require(entry.filename not in names, "Duplicate POD ZIP member name")
                names.add(entry.filename)
                path = entry.filename[:-1] if entry.is_dir() else entry.filename
                _member_path(path)
                mode = stat.S_IFMT(entry.external_attr >> 16)
                require(
                    mode in (0, stat.S_IFDIR if entry.is_dir() else stat.S_IFREG)
                    and entry.compress_type in (ZIP_STORED, ZIP_DEFLATED)
                    and not entry.flag_bits & 1,
                    "Unsupported POD ZIP entry type or encryption",
                )
                expanded += entry.file_size
                require(expanded <= MAX_XML, "POD ZIP expanded size exceeds bound")
            require(member in names, "Selected EOF member is absent")
            entry = z.getinfo(member)
            require(not entry.is_dir() and 0 < entry.file_size <= MAX_XML, "Invalid EOF member")
            with z.open(entry) as stream:
                raw = stream.read(MAX_XML + 1)
                require(len(raw) == entry.file_size <= MAX_XML, "POD EOF size mismatch")
            return raw
    except (BadZipFile, OSError, RuntimeError, NotImplementedError) as exc:
        raise IntegrityError("Invalid bounded POD ZIP") from exc


class _BoundedTree(ET.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.depth = 0
        self.nodes = 0

    def start(self, tag, attrs):
        self.depth += 1
        self.nodes += 1
        require(self.depth <= 8 and self.nodes <= MAX_NODES, "POD XML depth or node cap exceeded")
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def _parse(raw):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_XML, "POD XML byte cap exceeded")
    try:
        # Restrict encoding before checking prohibited DTD/entity declarations;
        # UTF-16/32 and NUL-based bypasses are not accepted.
        decoded = raw.decode("utf-8-sig", errors="strict")
        require("\x00" not in decoded, "POD XML must be UTF-8 without NUL")
        require(
            not re.search(r"<!\s*(?:DOCTYPE|ENTITY)", decoded, flags=re.IGNORECASE),
            "DTD and entity declarations are prohibited in POD XML",
        )
        declaration = re.match(r"\s*<\?xml\s+([^?]*)\?>", decoded, flags=re.IGNORECASE)
        if declaration:
            encoding = re.search(
                r"""encoding\s*=\s*['"]([^'"]+)['"]""", declaration[1], re.IGNORECASE
            )
            require(
                encoding is None or encoding[1].lower() in ("utf-8", "ascii", "us-ascii"),
                "Unsupported POD XML encoding",
            )
        return ET.fromstring(decoded, parser=ET.XMLParser(target=_BoundedTree()))
    except (ET.ParseError, UnicodeError, RecursionError) as exc:
        raise IntegrityError("Malformed bounded POD XML") from exc


def _child(node, tag):
    elements = node.findall(tag)
    require(len(elements) == 1, f"Expected exactly one {tag}")
    return elements[0]


def _leaf(node, tag, attrs=None):
    element = _child(node, tag)
    require(
        not len(element) and element.attrib == (attrs or {}) and element.text is not None,
        f"Malformed POD field {tag}",
    )
    value = element.text.strip()
    require(0 < len(value) <= 200, f"Invalid POD field {tag}")
    return value


def _decimal(value, limit):
    require(
        re.fullmatch(r"[+-]?[0-9]{1,12}(?:\.[0-9]{1,15})?", value),
        "Invalid POD state-vector numeric representation",
    )
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise IntegrityError("Invalid POD state-vector number") from exc
    require(number.is_finite() and abs(number) <= limit, "POD state-vector value outside bound")
    return number


def _summary(raw, member=None):
    root = _parse(raw)
    require(root.tag == "Earth_Explorer_File", "Expected Earth Explorer EOF XML")
    header = _child(root, "Earth_Explorer_Header")
    fixed, variable = _child(header, "Fixed_Header"), _child(header, "Variable_Header")
    mission, name, product = (_leaf(fixed, tag) for tag in ("Mission", "File_Name", "File_Type"))
    _mission(mission, name, product)
    require(_leaf(fixed, "File_Class") == "OPER", "Only operational historical products supported")
    if member is not None:
        require(
            _member_path(member).name.removesuffix(".EOF") == name,
            "EOF member does not match declared file name",
        )
    frame, scale = _leaf(variable, "Ref_Frame"), _leaf(variable, "Time_Reference")
    require(frame == "EARTH_FIXED" and scale == "UTC", "Unsupported POD frame or time reference")
    version = _leaf(fixed, "File_Version")
    require(re.fullmatch(r"[0-9]{4}", version), "Unsupported POD file version field")
    validity = _child(fixed, "Validity_Period")
    start, stop = (_epoch(_leaf(validity, tag)) for tag in ("Validity_Start", "Validity_Stop"))
    creation = _epoch(_leaf(_child(fixed, "Source"), "Creation_Date"))
    span = _micros(stop - start)
    require(0 < span <= MAX_SPAN_US and stop <= creation, "Invalid or nonhistorical POD validity")
    block = _child(root, "Data_Block")
    require(block.attrib == {"type": "xml"}, "Expected Earth Explorer XML data block")
    vectors = _child(block, "List_of_OSVs")
    count_text = vectors.get("count")
    require(
        set(vectors.attrib) == {"count"}
        and isinstance(count_text, str)
        and re.fullmatch(r"[0-9]{1,5}", count_text)
        and 2 <= int(count_text) <= MAX_ROWS
        and len(vectors) == int(count_text)
        and all(row.tag == "OSV" for row in vectors),
        "POD state-vector count mismatch or bound exceeded",
    )
    first = previous = None
    gaps = []
    qualities = Counter()
    expected_fields = set(VECTOR_UNITS) | {"UTC", "UT1", "TAI", "Absolute_Orbit", "Quality"}
    for row in vectors:
        require(
            not row.attrib
            and len(row) == len(expected_fields)
            and {element.tag for element in row} == expected_fields,
            "Unsupported or duplicate POD state-vector fields",
        )
        epoch = _epoch(_leaf(row, "UTC"))
        tai, ut1 = (_epoch(_leaf(row, reference), reference) for reference in ("TAI", "UT1"))
        # Only coarse consistency bounds, not a realization of either time scale.
        require(
            30_000_000 <= _micros(tai - epoch) <= 60_000_000
            and _micros(tai - epoch) % 1_000_000 == 0
            and abs(_micros(ut1 - epoch)) <= 1_000_000,
            "Inconsistent POD time-scale fields",
        )
        require(start <= epoch <= stop, "POD sample outside declared validity")
        if previous is None:
            first = epoch
        else:
            gap = _micros(epoch - previous)
            require(0 < gap <= MAX_GAP_US, "Duplicate or nonchronological POD samples")
            gaps.append(gap)
        previous = epoch
        require(
            re.fullmatch(r"[+-]?[0-9]{1,9}", _leaf(row, "Absolute_Orbit")),
            "Invalid absolute orbit metadata",
        )
        values = [
            _decimal(_leaf(row, tag, {"unit": unit}), 100_000_000 if unit == "m" else 100_000)
            for tag, unit in VECTOR_UNITS.items()
        ]
        require(
            any(values[:3]) and any(values[3:]),
            "Empty POD position or velocity vector",
        )
        quality = _leaf(row, "Quality")
        require(quality in QUALITIES, "Unrecognized provider POD quality flag")
        qualities[quality] += 1
    minimum, maximum = min(gaps), max(gaps)
    # Report coverage only: same-cadence window ends within one nominal sample
    # interval of the declared bounds. Do not infer scientific accuracy.
    count = len(vectors)
    leading, trailing = _micros(first - start), _micros(stop - previous)
    return {
        "mission": mission,
        "filename": name,
        "product": product,
        "file_version": version,
        "frame": frame,
        "time_reference": scale,
        "position_unit": "m",
        "velocity_unit": "m/s",
        "validity_start_utc": _utc(start),
        "validity_stop_utc": _utc(stop),
        "creation_utc": _utc(creation),
        "sample_count": count,
        "nominal_count": qualities.get("NOMINAL", 0),
        "quality_counts": dict(sorted(qualities.items())),
        "min_interval_us": minimum,
        "max_interval_us": maximum,
        "leading_gap_us": leading,
        "trailing_gap_us": trailing,
        "regular_complete_coverage": minimum == maximum and max(leading, trailing) < minimum,
    }


def _acquisition(vault, ref):
    m = vault.manifest(ref)
    require(
        m["schema"] == "terramind.acquisition.v1"
        and m["provider"] == PROVIDER
        and m["format"] in (*SP3_FORMATS, "sentinel-pod-xml", "sentinel-product-zip")
        and 0 < m["byte_size"] <= MAX_INPUT,
        "Expected a bounded Copernicus EOF source acquisition",
    )
    if m["origin"] == "https":
        url = urlsplit(m["source_uri"])
        require(
            url.scheme == "https"
            and url.netloc in OFFICIAL_HOSTS
            and not url.query
            and not url.fragment
            and re.fullmatch(
                r"/odata/v1/Products\([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\)/\$value",
                url.path,
            ),
            "Expected authorized official CDSE product URL",
        )
    else:
        require(m["origin"] == "local_file", "Invalid POD acquisition origin")
    return vault.verify(ref)


# SP3-d, International GNSS Service standard: https://files.igs.org/pub/data/format/sp3d.pdf
# Sentinel-6A L40, NASA CDDIS spacecraft ID table:
# https://cddis.nasa.gov/sp3c_satlist.html
# CPOD combines historical Sentinel-6A orbits in SP3-d:
# https://sentinels.copernicus.eu/-/availability-of-the-combined-orbit-solution-comb-in-the-copernicus-data-space-ecosystem
def _gunzip(data):
    try:
        with gzip.GzipFile(fileobj=BytesIO(data), mode="rb") as f:
            raw = f.read(MAX_XML + 1)
        require(0 < len(raw) <= MAX_XML, "SP3 gzip expanded size exceeds cap")
        return raw
    except (OSError, EOFError, zlib.error) as exc:
        raise IntegrityError("Invalid bounded SP3 gzip") from exc


def _sp3_epoch(text):
    parts = text.split()
    require(
        len(parts) == 6
        and all(re.fullmatch(r"[0-9]{1,4}", x) for x in parts[:5])
        and re.fullmatch(r"[0-9]{1,2}\.[0-9]{8}", parts[5]),
        "Malformed SP3 epoch",
    )
    sec_us = Decimal(parts[5]) * 1_000_000
    require(
        0 <= sec_us < 60_000_000 and sec_us == sec_us.to_integral_value(),
        "Unsupported leap second or sub-microsecond SP3 epoch",
    )
    try:
        return datetime(*map(int, parts[:5])) + timedelta(microseconds=int(sec_us))
    except ValueError as exc:
        raise IntegrityError("Invalid SP3 epoch") from exc


def _sp3_summary(raw):
    require(0 < len(raw) <= MAX_XML, "SP3 payload exceeds size limit")
    require(all(c in (10, 13) or 32 <= c < 127 for c in raw), "Invalid SP3 ASCII control byte")
    try:
        lines = raw.decode("ascii").splitlines()
    except UnicodeError as exc:
        raise IntegrityError("SP3 format requires ASCII") from exc
    require(
        10 <= len(lines) <= MAX_ROWS * 5 + 500
        and all(0 < len(line) <= 80 and all(32 <= ord(c) < 127 for c in line) for line in lines),
        "Invalid SP3 record bounds",
    )
    head, second = lines[0], lines[1]
    require(
        len(head) >= 60
        and head[:3] in ("#dP", "#dV")
        and len(second) >= 60
        and second.startswith("##"),
        "Expected SP3-d position/velocity header",
    )
    mode = head[2]
    start = _sp3_epoch(head[3:31])
    num = head[32:39].strip()
    require(
        re.fullmatch(r"[0-9]{1,7}", num) and 2 <= int(num) <= MAX_ROWS, "Invalid SP3 epoch count"
    )
    count = int(num)
    frame, orbit_type = head[46:51].strip(), head[52:55].strip()
    require(
        re.fullmatch(r"(?:IGS|ITR|IGb)[0-9]{2}|WGS84", frame) and orbit_type in ("FIT", "HLM"),
        "Unsupported SP3 frame or non-precise orbit type",
    )
    period_us = _decimal(second[24:38].strip(), 86400) * 1_000_000
    require(
        period_us == period_us.to_integral_value() and period_us > 0,
        "Unsupported SP3 epoch interval",
    )
    interval = int(period_us)
    require(
        (count - 1) * interval <= 86400 * 1_000_000,
        "SP3 profile limited to a historical one-day window",
    )
    satellite_lines, accuracy_lines, scales = [], [], []
    file_types = []
    header_index = 2
    for i in range(2, min(500, len(lines))):
        line = lines[i]
        if line.startswith("* "):
            header_index = i
            break
        if line.startswith("+ "):
            satellite_lines.append(line)
        elif line.startswith("++"):
            accuracy_lines.append(line)
        elif line.startswith("%c"):
            if line[9:12] in ("GPS", "UTC", "TAI"):
                scales.append(line[9:12])
                file_types.append(line[3:5].strip())
        else:
            require(line.startswith(("%f", "%i", "/*")), "Unsupported SP3 header record")
    require(
        header_index > 2
        and len(satellite_lines) >= 5
        and len(accuracy_lines) >= 5
        and len(scales) == 1
        and file_types == ["L"],
        "Incomplete SP3 header or time reference",
    )
    week, mjd = second[3:7].strip(), second[39:44].strip()
    require(
        re.fullmatch(r"[0-9]{1,4}", week) and re.fullmatch(r"[0-9]{1,5}", mjd),
        "Invalid SP3 redundant date fields",
    )
    sow = _decimal(second[8:23].strip(), 604800)
    fraction = _decimal(second[45:60].strip(), 1)
    require(0 <= sow < 604800 and 0 <= fraction < 1, "Out-of-range SP3 date fields")
    day_fraction_us = _micros(start - start.replace(hour=0, minute=0, second=0, microsecond=0))
    require(
        (start.date() - datetime(1858, 11, 17).date()).days == int(mjd)
        and abs(fraction * 86400 * 1_000_000 - day_fraction_us) <= 2,
        "SP3 modified-Julian date disagrees with epoch",
    )
    if scales[0] == "GPS":
        gps_us = _micros(start - datetime(1980, 1, 6))
        expected_week, expected_sow_us = divmod(gps_us, 604800 * 1_000_000)
        require(
            int(week) == expected_week and sow * 1_000_000 == expected_sow_us,
            "SP3 GPS week/second does not match epoch",
        )
    # Do not convert non-GPS time scales; preserve their labels as declared.
    require(satellite_lines[0][3:6].strip() == "1", "SP3 profile requires exactly one spacecraft")
    ids = []
    for line in satellite_lines:
        fields = line[9:]
        require(len(fields) % 3 == 0, "Malformed SP3 satellite list")
        for j in range(0, len(fields), 3):
            field = fields[j : j + 3].strip()
            if field not in ("", "0"):
                ids.append(field)
    require(ids == ["L40"], "SP3 profile restricted to documented civilian Sentinel-6A")
    exponent = accuracy_lines[0][9:12].strip()
    require(re.fullmatch(r"[0-9]{1,3}", exponent), "Invalid SP3 accuracy indicator")
    n = missing_p = missing_v = missing_clock = manoeuvre = 0
    previous = None
    expect_p = expect_v = False
    prior_record = None
    for i, line in enumerate(lines[header_index:], header_index):
        if line.startswith("* "):
            require(not expect_p and not expect_v, "Incomplete SP3 epoch records")
            stamp = _sp3_epoch(line[3:31])
            require(
                (previous is None and stamp == start)
                or (previous is not None and _micros(stamp - previous) == interval),
                "SP3 epoch count, sequence or cadence mismatch",
            )
            previous = stamp
            n += 1
            require(n <= count, "SP3 epoch count exceeded")
            expect_p, expect_v = True, mode == "V"
            prior_record = None
        elif line.startswith(("PL40", "VL40")):
            require(previous is not None and len(line) >= 60, "Incomplete SP3 vector record")
            is_p = line[0] == "P"
            require(
                expect_p if is_p else (not expect_p and expect_v), "Unexpected SP3 vector order"
            )
            padded = line.ljust(80)
            require(
                padded[74] in " E"
                and padded[75] == " "
                and padded[78] in " M"
                and padded[79] == " ",
                "Predicted or invalid SP3 record flags",
            )
            numbers = [_decimal(line[j : j + 14].strip(), 999_999_999) for j in (4, 18, 32)]
            clock = _decimal(line[46:60].strip(), 999_999_999)
            if is_p:
                expect_p = False
                missing_p += int(not any(numbers))
                missing_clock += int(abs(clock) >= Decimal(999999))
                manoeuvre += int(padded[78] == "M")
            else:
                expect_v = False
                missing_v += int(not any(numbers))
            prior_record = line[0]
        elif line.startswith(("EP", "EV")):
            require(prior_record == line[1], "Orphaned SP3 correlation record")
            prior_record = None
        elif line == "EOF":
            require(
                i == len(lines) - 1 and n == count and not expect_p and not expect_v,
                "Incomplete SP3 final epoch or count",
            )
        else:
            raise IntegrityError("Unsupported SP3 body record")
    require(lines[-1] == "EOF" and n == count, "Missing SP3 EOF or epoch count mismatch")
    return {
        "mission": "Sentinel-6A",
        "product": "historical-sp3d-profile",
        "format_version": "d",
        "frame": frame,
        "time_reference": scales[0],
        "first_epoch": start.isoformat(timespec="microseconds"),
        "last_epoch": previous.isoformat(timespec="microseconds"),
        "position_unit": "km",
        "velocity_unit": "dm/s" if mode == "V" else None,
        "sample_count": n,
        "interval_us": interval,
        "missing_position_count": missing_p,
        "missing_velocity_count": missing_v if mode == "V" else None,
        "missing_clock_count": missing_clock,
        "maneuver_flag_count": manoeuvre,
        "accuracy_exponent": int(exponent) or None,
        "orbit_type": orbit_type,
    }


def _validate_sp3(value):
    require(
        keys(value, "schema algorithm scope source_acquisition member sp3_sha256 metadata")
        and value["schema"] == SCHEMA
        and value["algorithm"] == ALGORITHM_SP3
        and value["scope"] == SCOPE
        and address(value["source_acquisition"])
        and address(value["sp3_sha256"]),
        "Invalid SP3 summary identity",
    )
    if value["member"] is not None:
        _member_path(value["member"])
        require(value["member"].lower().endswith((".sp3", ".sp3.gz")), "Invalid SP3 member")
    m = value["metadata"]
    require(
        keys(
            m,
            "mission product format_version frame time_reference first_epoch last_epoch "
            "position_unit velocity_unit sample_count interval_us missing_position_count "
            "missing_velocity_count missing_clock_count maneuver_flag_count accuracy_exponent orbit_type",
        )
        and m["mission"] == "Sentinel-6A"
        and m["product"] == "historical-sp3d-profile"
        and m["format_version"] == "d"
        and isinstance(m["frame"], str)
        and re.fullmatch(r"(?:IGS|ITR|IGb)[0-9]{2}|WGS84", m["frame"])
        and m["time_reference"] in ("GPS", "UTC", "TAI")
        and m["orbit_type"] in ("FIT", "HLM")
        and m["position_unit"] == "km"
        and m["velocity_unit"] in (None, "dm/s"),
        "Invalid SP3 summary metadata",
    )
    n = m["sample_count"]
    require(
        exact_int(n, 2, MAX_ROWS)
        and exact_int(m["interval_us"], 1, 86400 * 1_000_000)
        and (n - 1) * m["interval_us"] <= 86400 * 1_000_000
        and all(
            exact_int(m[k], 0, n)
            for k in ("missing_position_count", "missing_clock_count", "maneuver_flag_count")
        )
        and (
            (m["velocity_unit"] is None and m["missing_velocity_count"] is None)
            or (m["velocity_unit"] == "dm/s" and exact_int(m["missing_velocity_count"], 0, n))
        )
        and (m["accuracy_exponent"] is None or exact_int(m["accuracy_exponent"], 1, 999)),
        "Invalid SP3 summary counts",
    )
    require(
        all(isinstance(m[k], str) for k in ("first_epoch", "last_epoch")),
        "Invalid SP3 epoch fields",
    )
    first, last = (_epoch("UTC=" + m[k]) for k in ("first_epoch", "last_epoch"))
    # The epoch text has no UTC claim: the separate time_reference is authoritative.
    require(
        first.isoformat(timespec="microseconds") == m["first_epoch"]
        and last.isoformat(timespec="microseconds") == m["last_epoch"]
        and _micros(last - first) == (n - 1) * m["interval_us"],
        "Invalid SP3 summary coverage",
    )


def _derive(vault, source, member):
    m = _acquisition(vault, source)
    raw = _payload(vault.get(m["sha256"]), m["format"], member)
    acquired = datetime.strptime(m["acquired_at"], "%Y-%m-%dT%H:%M:%SZ")
    sp3 = m["format"] in SP3_FORMATS or (
        member is not None and member.lower().endswith((".sp3", ".sp3.gz"))
    )
    if sp3:
        if m["format"] == "sentinel-pod-sp3-gzip" or (
            member and member.lower().endswith(".sp3.gz")
        ):
            raw = _gunzip(raw)
        report = _sp3_summary(raw)
        # Compare dates only with a full day of separation; never treat GPS/TAI
        # timestamps as UTC or provide real-time trajectory information.
        require(
            datetime.fromisoformat(report["last_epoch"]).date() < acquired.date(),
            "SP3 file is not a historical epoch window",
        )
        return {
            "schema": SCHEMA,
            "algorithm": ALGORITHM_SP3,
            "scope": SCOPE,
            "source_acquisition": source,
            "member": member,
            "sp3_sha256": digest(raw),
            "metadata": report,
        }
    report = _summary(raw, member)
    require(
        _canonical_utc(report["creation_utc"]) <= acquired, "POD file created after acquisition"
    )
    return {
        "schema": SCHEMA,
        "algorithm": ALGORITHM,
        "scope": SCOPE,
        "source_acquisition": source,
        "member": member,
        "xml_sha256": digest(raw),
        "metadata": report,
    }


def validate(value):
    if isinstance(value, dict) and value.get("algorithm") == ALGORITHM_SP3:
        _validate_sp3(value)
        return
    require(
        keys(value, "schema algorithm scope source_acquisition member xml_sha256 metadata")
        and value["schema"] == SCHEMA
        and value["algorithm"] == ALGORITHM
        and value["scope"] == SCOPE
        and address(value["source_acquisition"])
        and address(value["xml_sha256"]),
        "Invalid POD summary identity",
    )
    if value["member"] is not None:
        _member_path(value["member"])
        require(value["member"].upper().endswith(".EOF"), "Invalid POD member")
    m = value["metadata"]
    require(
        keys(
            m,
            "mission filename product file_version frame time_reference position_unit "
            "velocity_unit validity_start_utc validity_stop_utc creation_utc sample_count "
            "nominal_count quality_counts min_interval_us max_interval_us leading_gap_us "
            "trailing_gap_us regular_complete_coverage",
        ),
        "Invalid POD summary fields",
    )
    _mission(m["mission"], m["filename"], m["product"])
    require(
        isinstance(m["file_version"], str)
        and re.fullmatch(r"[0-9]{4}", m["file_version"])
        and m["frame"] == "EARTH_FIXED"
        and m["time_reference"] == "UTC"
        and m["position_unit"] == "m"
        and m["velocity_unit"] == "m/s",
        "Invalid POD summary metadata",
    )
    start, stop, creation = (
        _canonical_utc(m[key])
        for key in ("validity_start_utc", "validity_stop_utc", "creation_utc")
    )
    span = _micros(stop - start)
    n, counts = m["sample_count"], m["quality_counts"]
    require(
        0 < span <= MAX_SPAN_US
        and stop <= creation
        and exact_int(n, 2, MAX_ROWS)
        and isinstance(counts, dict)
        and set(counts) <= QUALITIES
        and all(exact_int(k, 1, n) for k in counts.values())
        and sum(counts.values()) == n
        and exact_int(m["nominal_count"], 0, n)
        and m["nominal_count"] == counts.get("NOMINAL", 0),
        "Invalid POD summary timing or quality totals",
    )
    low, high = m["min_interval_us"], m["max_interval_us"]
    lead, trail = m["leading_gap_us"], m["trailing_gap_us"]
    require(
        exact_int(low, 1, MAX_GAP_US)
        and exact_int(high, low, MAX_GAP_US)
        and exact_int(lead, 0, span)
        and exact_int(trail, 0, span)
        and low * (n - 1) <= span - lead - trail <= high * (n - 1)
        and type(m["regular_complete_coverage"]) is bool
        and m["regular_complete_coverage"] == (low == high and max(lead, trail) < low),
        "Invalid POD aggregate cadence and validity coverage",
    )


def decode(vault, source, *, member=None):
    """Audit a raw POD or explicitly selected EOF/SP3 member, never extract it."""
    record = _derive(vault, source, member)
    return vault.publish_manifest(record)


def verify_links(vault, value):
    # Full content derivation detects forged summaries, not merely broken links.
    require(
        _derive(vault, value["source_acquisition"], value["member"]) == value,
        "POD summary does not reproduce from source bytes",
    )


def replay(vault, ref):
    m = vault.verify(ref)
    require(m["schema"] == SCHEMA, "Expected Sentinel POD summary")
    require(
        decode(vault, m["source_acquisition"], member=m["member"]) == ref,
        "POD summary replay changed its address",
    )
    return ref
