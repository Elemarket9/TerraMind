"""Native GLM flash summaries and conservative ABI scene-context matching.

Different instruments, but the same GOES platform/provider. Centroids are not
flash footprints, and ABI scan bounds are not per-pixel observation times.
"""

from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from math import sin, cos, sqrt, atan2, radians, isfinite
import json
import re
from urllib.parse import urlsplit

from .goes import scientific_dependencies, attributes, parse_time, load_array
from .vault import canonical, IntegrityError

DECODER = "goes-glm-l2-flash.v1"
JOIN = "barsack.glm-abi-scene-context.v1"
MAX_FILE = 32 * 1024 * 1024
MAX_FLASHES = 100_000
MAX_ROWS_BYTES = 64 * 1024 * 1024
FIELDS = (
    "flash_id",
    "flash_lat",
    "flash_lon",
    "flash_time_offset_of_first_event",
    "flash_time_offset_of_last_event",
    "flash_area",
    "flash_energy",
    "flash_quality_flag",
)


def time_origin(units):
    match = re.fullmatch(
        r"seconds since (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d{1,6})?)", units
    )
    if match is None:
        raise ValueError("Unknown native flash time units")
    return datetime.fromisoformat(match[1]).replace(tzinfo=timezone.utc)


def encode_time(t):
    return t.isoformat(timespec="microseconds").replace("+00:00", "Z")


def decode_glm(vault, acquisition):
    np, nc = scientific_dependencies()
    record = vault.verify(acquisition)
    if (
        record["schema"] != "terramind.acquisition.v1"
        or record["provider"] != "NOAA-GOES"
        or record["origin"] != "https"
        or record["byte_size"] > MAX_FILE
    ):
        raise ValueError("Expected bounded NOAA GOES GLM acquisition")
    url = urlsplit(record["source_uri"])
    match = re.fullmatch(r"noaa-goes(16|17|18|19)\.s3\.amazonaws\.com", url.netloc)
    if not match or url.scheme != "https" or url.query or url.fragment:
        raise ValueError("Unverified GLM source authority")
    platform = "G" + match[1]
    name = url.path.rsplit("/", 1)[-1]
    if not re.fullmatch(
        rf"/GLM-L2-LCFA/\d{{4}}/\d{{3}}/\d{{2}}/OR_GLM-L2-LCFA_{platform}_s\d{{14}}_e\d{{14}}_c\d{{14}}\.nc",
        url.path,
    ):
        raise ValueError("Unexpected native GLM product key")
    if record["dataset_version"].startswith('"') and record["dataset_version"] != record["etag"]:
        raise IntegrityError("GLM catalog revision mismatch")
    counts = {"total": 0, "usable": 0, "unusable": 0}
    output = bytearray()
    with nc.Dataset(str(vault._path("objects", record["sha256"])), "r") as data:
        metadata = attributes(data, np)
        if (
            metadata.get("title") != "GLM L2 Lightning Detections: Events, Groups, and Flashes"
            or metadata.get("dataset_name") != name
            or metadata.get("platform_ID") != platform
        ):
            raise ValueError("GLM product metadata mismatch")
        start, end = (
            parse_time(metadata.get("time_coverage_start")),
            parse_time(metadata.get("time_coverage_end")),
        )
        if not 0 < (end - start).total_seconds() <= 60:
            raise ValueError("Invalid GLM product coverage")
        key_times = re.search(r"_s(\d{14})_e(\d{14})_c(\d{14})\.nc$", name)

        def key_time(raw):
            return datetime.strptime(raw[:-1], "%Y%j%H%M%S").replace(
                tzinfo=timezone.utc
            ) + timedelta(milliseconds=int(raw[-1]) * 100)

        if (
            key_time(key_times[1]) != start
            or key_time(key_times[2]) != end
            or url.path.split("/")[2:5]
            != [str(start.year), f"{start.timetuple().tm_yday:03d}", f"{start.hour:02d}"]
        ):
            # Path indices: ['', 'GLM-L2-LCFA', 'year', 'day', 'hour', 'file'].
            raise ValueError("Product path/coverage timestamp mismatch")
        if not all(n in data.variables for n in FIELDS):
            raise ValueError("Missing native GLM flash fields")
        variables = {n: data[n] for n in FIELDS}
        shape = variables["flash_id"].shape
        if (
            len(shape) != 1
            or shape[0] > MAX_FLASHES
            or any(
                v.shape != shape or v.dimensions != variables["flash_id"].dimensions
                for v in variables.values()
            )
        ):
            raise ValueError("GLM flash dimensions exceed bounds or mismatch")
        if (
            variables["flash_id"].dtype.kind not in "iu"
            or variables["flash_quality_flag"].dtype.kind not in "iu"
        ):
            raise ValueError("GLM flash identifier and quality flag must be integral")
        attrs = {n: attributes(v, np) for n, v in variables.items()}
        if any(
            attrs[k].get("units") != val
            for k, val in (
                ("flash_lat", "degrees_north"),
                ("flash_lon", "degrees_east"),
                ("flash_area", "m2"),
                ("flash_energy", "J"),
                ("flash_id", "1"),
                ("flash_quality_flag", "1"),
            )
        ):
            raise ValueError("Unknown GLM native units")
        first, last = FIELDS[3:5]
        if (
            time_origin(attrs[first]["units"]) != start
            or time_origin(attrs[last]["units"]) != start
        ):
            raise ValueError("GLM time origin differs from product start")
        flags = attrs["flash_quality_flag"].get("flag_meanings", "").split()
        codes = attrs["flash_quality_flag"].get("flag_values")
        if (
            not isinstance(codes, list)
            or len(codes) != len(flags)
            or "good_quality_qf" not in flags
        ):
            raise ValueError("Missing GLM provider quality definitions")
        good = codes[flags.index("good_quality_qf")]
        data.set_auto_maskandscale(True)
        values = {n: np.ma.asarray(v[:]) for n, v in variables.items()}
        seen = set()
        for idx in range(shape[0]):
            row = {"index": idx}
            missing = []
            for n, array in values.items():
                v = array[idx]
                if np.ma.is_masked(v) or not np.isfinite(v):
                    row[n] = None
                    missing.append(n)
                else:
                    row[n] = int(v) if n in ("flash_id", "flash_quality_flag") else float(v)
            reasons = []
            if row["flash_id"] is not None:
                if row["flash_id"] in seen:
                    raise IntegrityError("Duplicate product-local flash ID")
                seen.add(row["flash_id"])
            if missing:
                reasons.append("missing_or_nonfinite")
            if row["flash_quality_flag"] != good:
                reasons.append("not_provider_good_quality")
            lat, lon = row["flash_lat"], row["flash_lon"]
            if lat is None or lon is None or not -90 <= lat <= 90 or not -180 <= lon <= 180:
                reasons.append("invalid_centroid")
            a, b = row[first], row[last]
            row["first_utc"] = row["last_utc"] = None
            # LCFA can report the beginning of a flash in the previous product.
            # Bound offsets conservatively rather than assigning to a wrong file.
            if a is None or b is None or not -5 <= a <= b <= (end - start).total_seconds() + 5:
                reasons.append("invalid_flash_interval")
            else:
                row["first_utc"] = encode_time(start + timedelta(seconds=a))
                row["last_utc"] = encode_time(start + timedelta(seconds=b))
            if any(row[n] is None or row[n] < 0 for n in ("flash_area", "flash_energy")):
                reasons.append("invalid_area_or_energy")
            row["quality_reasons"] = reasons
            row["usable"] = not reasons
            counts["total"] += 1
            counts["usable" if row["usable"] else "unusable"] += 1
            output.extend(canonical(row))
            if len(output) > MAX_ROWS_BYTES:
                raise ValueError("GLM decoded rows exceed memory bound")
    return vault.publish_manifest(
        {
            "schema": "terramind.lightning.v1",
            "algorithm": DECODER,
            "source_acquisition": acquisition,
            "platform": platform,
            "start": encode_time(start),
            "end": encode_time(end),
            "native_metadata": metadata,
            "variables": attrs,
            "software": {"numpy": np.__version__, "netCDF4": nc.__version__},
            "counts": counts,
            "rows": {"sha256": vault.put(bytes(output)), "count": counts["total"]},
            "source_kind": "GLM L2 provider-clustered optical flash centroids, not raw detector events",
        }
    )


def earth_scan_angles(lat, lon, p):
    """Forward geostationary sweep-x projection of nominal ellipsoid location."""
    if (
        p.get("grid_mapping_name") != "geostationary"
        or p.get("sweep_angle_axis") != "x"
        or p.get("latitude_of_projection_origin") != 0
    ):
        raise ValueError("Unsupported geostationary projection")
    a, b, h, lon0 = [
        float(p[k])
        for k in (
            "semi_major_axis",
            "semi_minor_axis",
            "perspective_point_height",
            "longitude_of_projection_origin",
        )
    ]
    if (
        not all(isfinite(v) for v in (a, b, h, lon0))
        or not 0 < b <= a
        or h <= 0
        or not -180 <= lon0 <= 180
    ):
        raise ValueError("Invalid projection parameters")
    phi, lam = radians(lat), radians(lon - lon0)
    e2 = 1 - (b / a) ** 2
    N = a / sqrt(1 - e2 * sin(phi) ** 2)
    X = N * cos(phi) * cos(lam)
    Y = N * cos(phi) * sin(lam)
    Z = N * (1 - e2) * sin(phi)
    H = a + h
    # Visibility: dot of outward surface normal and vector to satellite.
    if (H - X) * X / a**2 - Y * Y / a**2 - Z * Z / b**2 <= 0:
        return None
    return atan2(Y, sqrt((H - X) ** 2 + Z**2)), atan2(Z, H - X)


def axis_edges(axis):
    a = list(map(float, axis))
    if len(a) < 2 or not all(isfinite(x) for x in a):
        raise ValueError("Missing native pixel boundaries")
    reverse = a[0] > a[-1]
    if reverse:
        a.reverse()
    if not all(x < y for x, y in zip(a, a[1:])):
        raise ValueError("Non-monotone native axis")
    edges = [
        a[0] - (a[1] - a[0]) / 2,
        *[(x + y) / 2 for x, y in zip(a, a[1:])],
        a[-1] + (a[-1] - a[-2]) / 2,
    ]
    return edges, reverse


def cell(angle, edge_and_order):
    edges, reverse = edge_and_order
    if not edges[0] <= angle < edges[-1]:
        return None
    i = bisect_right(edges, angle) - 1
    return len(edges) - 2 - i if reverse else i


def _row_records(vault, m):
    lines = vault.get(m["rows"]["sha256"]).splitlines()
    if len(lines) != m["rows"]["count"]:
        raise IntegrityError("GLM row count mismatch")
    return map(json.loads, lines)


def join_scene(vault, rasters, lightning):
    np, _ = scientific_dependencies()
    if (
        not 1 <= len(rasters) <= 16
        or not 1 <= len(lightning) <= 60
        or len(set(rasters)) != len(rasters)
        or len(set(lightning)) != len(lightning)
    ):
        raise ValueError("Require unique bounded ABI and GLM inputs")
    scenes = []
    for ref in rasters:
        m = vault.verify(ref)
        if m["schema"] != "terramind.raster.v1":
            raise ValueError("Expected ABI radiance raster")
        start, end = parse_time(m["start"]), parse_time(m["end"])
        if start >= end:
            raise ValueError("Invalid ABI scan interval")
        scenes.append((start, end, ref, m))
    scenes.sort(key=lambda x: x[0])
    if any(b[0] < a[1] for a, b in zip(scenes, scenes[1:])):
        raise ValueError("Overlapping ABI scenes would double assign records")
    platform = scenes[0][3]["grid"]["platform"]
    if any(s[3]["grid_identity"] != scenes[0][3]["grid_identity"] for s in scenes):
        raise ValueError("ABI context requires one native grid and band")
    glms = []
    for ref in lightning:
        m = vault.verify(ref)
        if m["schema"] != "terramind.lightning.v1" or m["platform"] != platform:
            raise ValueError("Expected same-platform GLM product")
        start, end = parse_time(m["start"]), parse_time(m["end"])
        if start >= end:
            raise ValueError("Invalid GLM coverage interval")
        glms.append((start, end, ref, m))
    glms.sort(key=lambda x: x[0])
    if any(b[0] < a[1] for a, b in zip(glms, glms[1:])):
        raise ValueError("Overlapping GLM product coverage")
    # Bounded scene data, load only current scene when sampling.
    first_scene = scenes[0][3]
    arrays = first_scene["arrays"]
    x = axis_edges(load_array(vault, arrays["x_radians"], np))
    y = axis_edges(load_array(vault, arrays["y_radians"], np))
    p = first_scene["grid"]["projection"]
    counts = dict(
        records=0, unusable=0, outside_time=0, outside_grid=0, masked_radiance=0, matched=0
    )
    by_scene = {s[2]: 0 for s in scenes}
    out = bytearray()
    cache_ref = None
    for _, _, ref, m in glms:
        for row in _row_records(vault, m):
            counts["records"] += 1
            if not row["usable"]:
                counts["unusable"] += 1
                continue
            begin, finish = parse_time(row["first_utc"]), parse_time(row["last_utc"])
            scene = next((s for s in scenes if s[0] <= begin <= finish < s[1]), None)
            if scene is None:
                counts["outside_time"] += 1
                continue
            angles = earth_scan_angles(row["flash_lat"], row["flash_lon"], p)
            ix = cell(angles[0], x) if angles is not None else None
            iy = cell(angles[1], y) if angles is not None else None
            if ix is None or iy is None:
                counts["outside_grid"] += 1
                continue
            _, _, scene_ref, s = scene
            if cache_ref != scene_ref:
                mask = load_array(vault, s["arrays"]["usable"], np)
                radiance = load_array(vault, s["arrays"]["radiance"], np)
                cache_ref = scene_ref
            if mask[iy, ix] != 1 or not np.isfinite(radiance[iy, ix]):
                counts["masked_radiance"] += 1
                continue
            out.extend(
                canonical(
                    {
                        "glm": ref,
                        "flash_id": row["flash_id"],
                        "flash_index": row["index"],
                        "first": row["first_utc"],
                        "last": row["last_utc"],
                        "lat": row["flash_lat"],
                        "lon": row["flash_lon"],
                        "energy_J": row["flash_energy"],
                        "area_m2": row["flash_area"],
                        "abi": scene_ref,
                        "row": iy,
                        "col": ix,
                        "radiance": float(radiance[iy, ix]),
                    }
                )
            )
            counts["matched"] += 1
            by_scene[scene_ref] += 1
            if len(out) > MAX_ROWS_BYTES:
                raise ValueError("Joined context exceeds output limit")
    return vault.publish_manifest(
        {
            "schema": "terramind.scene-context.v1",
            "algorithm": JOIN,
            "rasters": [s[2] for s in scenes],
            "lightning": [s[2] for s in glms],
            "grid_identity": first_scene["grid_identity"],
            "platform": platform,
            "radiance_unit": first_scene["grid"]["unit"],
            "counts": counts,
            "matches_by_scene": by_scene,
            "rows": {"sha256": vault.put(bytes(out)), "count": counts["matched"]},
            "interpretation": "GLM flash intervals fully within ABI scene scan bounds; nominal ellipsoid centroid maps "
            "to one native cell. Not precise simultaneity, flash extent, ground strike or parallax correction. "
            "No absence-of-lightning labels, causal claim, alert or forecast.",
        }
    )


def replay_lightning(vault, address):
    m = vault.verify(address)
    if m["schema"] == "terramind.lightning.v1":
        result = decode_glm(vault, m["source_acquisition"])
    elif m["schema"] == "terramind.scene-context.v1":
        result = join_scene(vault, m["rasters"], m["lightning"])
    else:
        raise ValueError("Unknown GLM research artifact")
    if result != address:
        raise IntegrityError("Lightning replay changed its content address")
    return result
