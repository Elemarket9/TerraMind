"""Bounded decoding of documented Sentinel Level-2/2P geophysical retrievals.

This is not a Level-0 processor or an atmospheric/ocean forecast. It retains the
provider bytes, native packing, coordinates, time and quality fields. Only the
supported product profiles below are accepted; unsupported SAFE members fail
closed. The original acquisition is preserved and every derivative is replayable.
"""

import math
import re
import stat
from contextlib import contextmanager
from hashlib import sha256
from pathlib import PurePosixPath
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from .goes import metadata_value, put_array, scientific_dependencies
from .vault import SHA256, IntegrityError, Vault

SCHEMA = "terramind.sentinel-netcdf.v1"
SCHEMAS = (SCHEMA,)
DECODER = "sentinel-level2-geophysical.v1"
SCOPE = "Provider-processed Level-2/2P geophysical retrievals; not raw sensor data, causal discovery or a forecast. Native time fields are retained without assuming UTC conversion; local-file origin is operator supplied."
MAX_INPUT = 512 * 1024 * 1024
MAX_MEMBER = 512 * 1024 * 1024
MAX_POINTS = 1_000_000
MAX_CHUNK_BYTES = 64 * 1024 * 1024

# Official product definitions:
# S3 SLSTR L2 marine collection 3/4 PDFS (EUM/SEN3/SPE/22/1253377).
# S5P NO2 PUM issue 4.2.0 (S5P-KNMI-L2-0021-MA) and PRF 02.05.00.
# S3 / Jason-CS S6 Along-track L2P SLA Handbook (SALP-MU-P-EA-23014-CLS).
# S6 native P4 L2 grouped product PFS EUM/LEO-JASCS/SPE/17/901187 v4B pp11-14,
# GPFS 897975 v4 p18, and PGS 901321 v5 §§3.4.3, 3.5.3-4, 5.3.3, 5.3.8.
PRODUCTS = {
    "s3-slstr-sst": {
        "field": "sea_surface_temperature",
        "quality": "quality_level",
        "latitude": "lat",
        "longitude": "lon",
        "kind": "GHRSST L2P skin sea-surface temperature retrieval",
        "units": ("K", "kelvin"),
        "policy": "GHRSST quality_level=5 (best quality); finite unmasked value, coordinates and time.",
        "docs": "https://user.eumetsat.int/s3/ope-eup-strapi-media/S3_IPF_PDS_Product_Data_Format_Specification_PDFS_Collection_3_4d8725494f.pdf",
    },
    "s5p-no2": {
        "field": "nitrogendioxide_tropospheric_column",
        "quality": "qa_value",
        "latitude": "latitude",
        "longitude": "longitude",
        "kind": "TROPOMI L2 tropospheric nitrogen-dioxide vertical-column retrieval",
        "units": ("mol m-2", "mol m^-2", "mol/m2"),
        "policy": "NO2 qa_value>0.75 and <=1; finite unmasked value, coordinates and time. Negative retrievals are not clipped.",
        "docs": "https://sentinels.copernicus.eu/documents/d/sentinel/s5p-knmi-l2-0021-ma-product_user_manual_for_the_sentinel_5_precursor_nitrogen_dioxide-4-2-0-20230926",
    },
    "s3-l2p-sla": {
        "field": "sea_level_anomaly",
        "quality": "validation_flag",
        "latitude": "latitude",
        "longitude": "longitude",
        "kind": "Sentinel-3 L2P corrected along-track sea-level anomaly relative to mean sea surface",
        "units": ("m", "meters", "metres"),
        "policy": "validation_flag=0 (valid_data_over_ocean); finite unmasked value, coordinates and time.",
        "docs": "https://user.eumetsat.int/s3/eup-strapi-media/Along_track_Level_2_L2_P_SLA_Sentinel_3_Product_Handbook_3_3_9425e2580c.pdf",
    },
    "s6-p4-l2-ssha": {
        "field": "ssha",
        "quality": "surface_classification_flag",
        "latitude": "latitude",
        "longitude": "longitude",
        "kind": "Sentinel-6 Poseidon-4 L2 1-Hz Ku-band corrected sea-surface-height anomaly relative to provider mean sea surface",
        "units": ("m",),
        "policy": "Conservative research subset: surface_classification_flag=0 (open ocean), rain_flag=0 (no rain), manoeuvre_flag=0 (no manoeuvre), range_ocean_numval>0 and finite unmasked values, coordinates and UTC time. Not full provider editing, independent ice clearance, or L2P validation.",
        "docs": "https://user.eumetsat.int/s3/eup-strapi-media/Sentinel_6_Jason_CS_ALT_Level_2_Product_Generation_Specification_L2_ALT_PGS_V5_09f3679da5.pdf",
    },
    "s6-l2p-sla": {
        "field": "sea_level_anomaly",
        "quality": "validation_flag",
        "latitude": "latitude",
        "longitude": "longitude",
        "kind": "Sentinel-6/Jason-CS L2P corrected along-track sea-level anomaly relative to mean sea surface",
        "units": ("m", "meters", "metres"),
        "policy": "validation_flag=0 (valid_data_over_ocean); finite unmasked value, coordinates and time.",
        "docs": "https://user.eumetsat.int/s3/eup-strapi-media/Along_track_Level_2_L2_P_SLA_Sentinel_3_Product_Handbook_3_3_9425e2580c.pdf",
    },
}

PROVIDERS = {
    "Copernicus-CDSE": ("dataspace.copernicus.eu",),
    "EUMETSAT": ("eumetsat.int",),
    "NASA-PO.DAAC": ("earthdata.nasa.gov", "jpl.nasa.gov"),
}
GLOBAL_ATTRS = (
    "platform",
    "sensor",
    "instrument",
    "title",
    "source",
    "processing_level",
    "product_type",
    "product_version",
    "processor_version",
    "software_version",
    "tracking_id",
    "time_coverage_start",
    "time_coverage_end",
    "time_coverage_stop",
    "time_reference",
    "first_meas_time",
    "last_meas_time",
    "id",
    "Conventions",
)
VAR_ATTRS = (
    "units",
    "standard_name",
    "long_name",
    "scale_factor",
    "add_offset",
    "_Unsigned",
    "_FillValue",
    "missing_value",
    "valid_min",
    "valid_max",
    "valid_range",
    "flag_values",
    "flag_meanings",
    "flag_masks",
    "calendar",
    "coordinates",
    "depth",
    "comment",
    "quality_flag",
)

P4_GLOBAL_ATTRS = GLOBAL_ATTRS + (
    "mission_name",
    "altimeter_sensor_name",
    "product_name",
    "xref_mean_sea_surface_sol1",
    "xref_ocean_tide_sol2",
    "xref_processor_configuration",
    "xref_orbit",
)
P4_VAR_ATTRS = VAR_ATTRS + (
    "tai_utc_difference",
    "leap_second",
)


def _bounded_attrs(var, names, np):
    result = {}
    available = set(var.ncattrs())
    for name in names:
        if name not in available:
            continue
        val = var.getncattr(name)
        if isinstance(val, np.ndarray) and val.size > 256:
            raise ValueError("Excessive native metadata array")
        value = metadata_value(val, np)
        if len(str(value)) > 8192:
            raise ValueError("Excessive native metadata value")
        result[name] = value
    return result


def _platform(product, metadata):
    if product == "s6-p4-l2-ssha":
        # GPFS identifies native P4 products by mission_name and sensor, not
        # the separate L2P platform attribute. Bind mode to the product name.
        mission = metadata.get("mission_name")
        title = metadata.get("title")
        name = metadata.get("product_name")
        if (
            mission not in ("Sentinel-6A", "Sentinel-6B")
            or metadata.get("altimeter_sensor_name") != f"Poseidon-4{mission[-1]}"
            or not isinstance(title, str)
            or not isinstance(name, str)
            or not any(
                title.startswith(f"Altimeter L2 {mode} ")
                and name.startswith(f"S6{mission[-1]}_P4_2__{mode}_")
                for mode in ("LR", "HR")
            )
        ):
            raise IntegrityError("Expected native Sentinel-6 Poseidon-4 L2 LR/HR product identity")
        if "platform" in metadata and metadata["platform"] != mission:
            raise IntegrityError("Conflicting native Sentinel-6 platform identity")
        return mission
    native = metadata.get("platform")
    if not isinstance(native, str):
        raise IntegrityError("Sentinel native platform metadata is required")
    normalized = re.sub(r"[^a-z0-9]", "", native.lower())
    if product.startswith("s3-") and normalized in {
        "sentinel3a",
        "sentinel3b",
        "sentinel3c",
        "sentinel3d",
        "s3a",
        "s3b",
        "s3c",
        "s3d",
    }:
        return native
    if product.startswith("s6-") and normalized in {
        "sentinel6a",
        "sentinel6b",
        "sentinel6michaelfreilich",
        "sentinel6amichaelfreilich",
        "jasoncssentinel6a",
        "jasoncssentinel6b",
        "sentinel6mf",
        "sentinel6amf",
        "s6a",
        "s6b",
    }:
        return native
    if product == "s5p-no2" and normalized in {"sentinel5precursor", "sentinel5p", "s5p"}:
        return native
    raise ValueError("Sentinel platform does not match requested product profile")


def _acquisition(vault, ref):
    record = vault.manifest(ref)
    if (
        record["schema"] != "terramind.acquisition.v1"
        or record.get("provider") not in PROVIDERS
        or not 0 < record["byte_size"] <= MAX_INPUT
    ):
        raise ValueError("Expected bounded Sentinel acquisition from a supported provider")
    if record["origin"] == "https":
        url = urlsplit(record["source_uri"])
        host = url.hostname or ""
        if (
            url.scheme != "https"
            or url.username is not None
            or url.password is not None
            or url.fragment
            or url.port not in (None, 443)
            or not any(
                host == suffix or host.endswith("." + suffix)
                for suffix in PROVIDERS[record["provider"]]
            )
        ):
            raise ValueError("Unexpected Sentinel provider origin")
    return vault.verify(ref)


def _safe_member(member):
    if (
        not isinstance(member, str)
        or len(member) > 512
        or "\\" in member
        or any(ord(c) < 32 for c in member)
    ):
        raise ValueError("Invalid Sentinel ZIP member")
    key = PurePosixPath(member)
    if key.is_absolute() or ".." in key.parts or str(key) != member or key.suffix.lower() != ".nc":
        raise ValueError("Select an exact non-traversing NetCDF ZIP member")


@contextmanager
def _native_file(vault, record, member):
    path = vault._path("objects", record["sha256"])
    if member is None:
        with path.open("rb") as f:
            magic = f.read(8)
        if magic != b"\x89HDF\r\n\x1a\n" and not magic.startswith(
            (b"CDF\x01", b"CDF\x02", b"CDF\x05")
        ):
            raise ValueError(
                "Expected local NetCDF bytes; for ZIP explicitly select its .nc member"
            )
        yield path, record["sha256"], record["byte_size"]
        return
    _safe_member(member)
    try:
        with ZipFile(path) as archive:
            matches = [info for info in archive.infolist() if info.filename == member]
            if len(matches) != 1:
                raise ValueError("Missing or duplicate exact Sentinel ZIP member")
            item = matches[0]
            if (
                item.is_dir()
                or stat.S_ISLNK(item.external_attr >> 16)
                or item.flag_bits & 1
                or not 0 < item.file_size <= MAX_MEMBER
            ):
                raise ValueError("Unsafe or excessive selected Sentinel ZIP member")
            # Stream a single bounded member into a new temporary file, never extract paths.
            with NamedTemporaryFile(suffix=".nc") as temporary:
                hashed = sha256()
                actual = 0
                with archive.open(item) as stream:
                    while block := stream.read(1024 * 1024):
                        actual += len(block)
                        if actual > MAX_MEMBER or actual > item.file_size:
                            raise ValueError("NetCDF ZIP member exceeded declared bound")
                        hashed.update(block)
                        temporary.write(block)
                temporary.flush()
                if actual != item.file_size:
                    raise ValueError("NetCDF ZIP member length mismatch")
                yield temporary.name, hashed.hexdigest(), actual
    except BadZipFile as exc:
        raise ValueError("Malformed Sentinel ZIP archive or member CRC") from exc


def _var(group, name, expected_dims, expected_shape, np):
    var = group.variables.get(name)
    if var is None or tuple(var.dimensions) != expected_dims or tuple(var.shape) != expected_shape:
        raise ValueError(f"Missing or incompatible native variable {name}")
    dtype = np.dtype(var.dtype)
    if dtype.kind not in "iuf" or dtype.itemsize not in (1, 2, 4, 8):
        raise ValueError(f"Unsupported native numeric type for {name}")
    chunks = var.chunking()
    if isinstance(chunks, (tuple, list)) and math.prod(chunks) * dtype.itemsize > MAX_CHUNK_BYTES:
        raise ValueError("Excessive native NetCDF chunk")
    return var


def _unit(var, allowed, name):
    if getattr(var, "units", None) not in allowed:
        raise ValueError(f"Missing or unsupported units for {name}")


def _packing(var, np):
    for name in ("scale_factor", "add_offset"):
        if name in var.ncattrs():
            value = np.asarray(var.getncattr(name))
            if value.size != 1 or value.dtype.kind not in "iuf" or not np.isfinite(value).all():
                raise ValueError("Invalid native scale/offset")
            if name == "scale_factor" and float(value.item()) == 0:
                raise ValueError("Zero native scale factor")


def _read(var, selection, expected, vault, np):
    _packing(var, np)
    var.set_auto_maskandscale(False)
    raw = np.asarray(var[selection])
    if raw.shape != expected:
        raise ValueError("Native packed slice shape mismatch")
    native = put_array(vault, raw, np)
    var.set_auto_maskandscale(True)
    value = np.ma.asarray(var[selection], dtype=np.float64)
    if value.shape != expected:
        raise ValueError("Native decoded slice shape mismatch")
    good = ~np.ma.getmaskarray(value) & np.isfinite(value.data)
    data = np.where(good, value.data, 0).astype("<f8")
    return data, good, native


def _check_p4_flag_metadata(attrs, expected):
    """Provider PGS fixes code zero; fail closed if a file contradicts it."""
    if attrs.get("flag_masks") is not None:
        raise ValueError("Unexpected P4 categorical flag bitmask")
    codes = attrs.get("flag_values")
    meanings = attrs.get("flag_meanings")
    if codes is None and meanings is None:
        return  # documented PGS mapping, not guessed from variable name
    if isinstance(codes, str):
        try:
            codes = [int(x) for x in codes.replace(",", " ").split()]
        except ValueError as exc:
            raise ValueError("Invalid P4 native flag values") from exc
    if (
        not isinstance(codes, list)
        or not all(type(x) is int for x in codes)
        or len(set(codes)) != len(codes)
        or codes.count(0) != 1
        or not isinstance(meanings, str)
        or len(meanings.split()) != len(codes)
        or meanings.split()[codes.index(0)] not in expected
    ):
        raise ValueError("P4 native flag mapping contradicts the official zero-code interpretation")


def _profile(dataset, product, np):
    spec = PRODUCTS[product]
    meta = _bounded_attrs(
        dataset, P4_GLOBAL_ATTRS if product == "s6-p4-l2-ssha" else GLOBAL_ATTRS, np
    )
    platform = _platform(product, meta)
    if product == "s6-p4-l2-ssha":
        group = dataset.groups.get("data_01")
        band = group.groups.get("ku") if group is not None else None
    else:
        group = dataset.groups.get("PRODUCT") if product == "s5p-no2" else dataset
        band = group
    if group is None or band is None or spec["field"] not in band.variables:
        raise ValueError("Missing Sentinel documented product group or science field")
    primary = band.variables[spec["field"]]
    dims, shape = tuple(primary.dimensions), tuple(primary.shape)
    if product == "s6-p4-l2-ssha":
        if (
            dims != ("time",)
            or len(shape) != 1
            or "time" not in group.dimensions
            or group.dimensions["time"].isunlimited()
            or primary.get_dims()[0].group().path != "/data_01"
            or primary.get_dims()[0].name != "time"
            or len(group.dimensions["time"]) != shape[0]
        ):
            raise ValueError(
                "Expected native one-Hz Ku-band P4 data on the common data_01 time dimension"
            )
    elif product.endswith("l2p-sla"):
        if dims != ("time",) or len(shape) != 1:
            raise ValueError("Expected one-dimensional along-track L2P SLA")
        if str(meta.get("processing_level", "")).upper() != "L2P":
            raise ValueError("Expected native level-2P SLA processing metadata")
    elif product == "s5p-no2":
        if dims != ("time", "scanline", "ground_pixel") or len(shape) != 3 or shape[0] != 1:
            raise ValueError("Expected TROPOMI single-time swath")
    elif (
        dims not in (("time", "nj", "ni"), ("time", "nj", "nl")) or len(shape) != 3 or shape[0] != 1
    ):
        raise ValueError("Expected GHRSST single-time SLSTR marine swath")
    if not all(type(n) is int and n > 0 for n in shape):
        raise ValueError("Invalid empty Sentinel dimensions")
    return spec, meta, platform, group, dims, shape


def _decode(vault, acquisition_ref, product, member, start, count):
    np, nc = scientific_dependencies()
    if product not in PRODUCTS:
        raise ValueError("Unsupported Sentinel NetCDF product profile")
    if (
        type(start) is not int
        or start < 0
        or (count is not None and (type(count) is not int or count <= 0))
    ):
        raise ValueError("Invalid explicit Sentinel row range")
    record = _acquisition(vault, acquisition_ref)
    with (
        _native_file(vault, record, member) as (path, native_hash, native_bytes),
        nc.Dataset(str(path), "r") as dataset,
    ):
        spec, meta, platform, group, dims, shape = _profile(dataset, product, np)
        swath = len(shape) == 3
        rows = shape[1] if swath else shape[0]
        count = rows - start if count is None else count
        if not 0 <= start < rows or not 1 <= count <= rows - start:
            raise ValueError("Sentinel row range outside native dimensions")
        outshape = (count, shape[-1]) if swath else (count,)
        if math.prod(outshape) > MAX_POINTS:
            raise ValueError("Sentinel sample cap exceeded; provide explicit smaller row count")
        row = slice(start, start + count)
        selector = (0, row, slice(None)) if swath else (row,)
        arrays = {}
        variables = {}

        def read(key, name, source_dims, source_shape, selection, selected_shape, units=None):
            native_group = group
            if product == "s6-p4-l2-ssha" and key in ("value", "range_count"):
                native_group = group.groups["ku"]
            var = _var(native_group, name, source_dims, source_shape, np)
            if units is not None:
                _unit(var, units, name)
            attrs = _bounded_attrs(
                var, P4_VAR_ATTRS if product == "s6-p4-l2-ssha" else VAR_ATTRS, np
            )
            native_name = name
            if product == "s6-p4-l2-ssha":
                native_name = f"{native_group.path}/{name}"
                if var.get_dims()[0].group().path != "/data_01":
                    raise ValueError(
                        "P4 native variable does not use the shared one-Hz time dimension"
                    )
                if "_FillValue" not in attrs:
                    raise ValueError("Missing explicit P4 native fill-value definition")
                if key in ("quality", "rain", "manoeuvre", "range_count") and (
                    np.dtype(var.dtype).kind not in "iu"
                    or attrs.get("scale_factor", 1) != 1
                    or attrs.get("add_offset", 0) != 0
                ):
                    raise ValueError("P4 categorical flags/range count must be unscaled integers")
            result, good, packed = _read(var, selection, selected_shape, vault, np)
            variables[key] = {"name": native_name, "dimensions": list(source_dims), "attrs": attrs}
            arrays[key + "_packed"] = packed
            arrays[key] = put_array(vault, result, np)
            arrays[key + "_present"] = put_array(vault, good.astype("u1"), np)
            return result, good

        values, value_good = read(
            "value", spec["field"], dims, shape, selector, outshape, spec["units"]
        )
        quality, qgood = read("quality", spec["quality"], dims, shape, selector, outshape)
        if product == "s3-slstr-sst":
            latdim, latshape, coordselect = dims[1:], shape[1:], (row, slice(None))
        else:
            latdim, latshape, coordselect = dims, shape, selector
        latitude, latgood = read(
            "latitude",
            spec["latitude"],
            latdim,
            latshape,
            coordselect,
            outshape,
            ("degrees_north",),
        )
        longitude, longood = read(
            "longitude",
            spec["longitude"],
            latdim,
            latshape,
            coordselect,
            outshape,
            ("degrees_east",),
        )
        if product != "s5p-no2":
            flag_attrs = variables["quality"]["attrs"]
            if flag_attrs.get("scale_factor", 1) != 1 or flag_attrs.get("add_offset", 0) != 0:
                raise ValueError("Unexpected packing on categorical quality flags")
        if product == "s3-slstr-sst":
            _, refgood = read("time", "time", ("time",), (1,), (slice(None),), (1,))
            _, offsetgood = read(
                "time_offset", "sst_dtime", dims, shape, selector, outshape, ("seconds", "s")
            )
            time_good = bool(refgood[0]) & offsetgood
            qpass = quality == 5
        elif product == "s5p-no2":
            _, refgood = read("time", "time", ("time",), (1,), (slice(None),), (1,))
            _, offsetgood = read(
                "time_offset",
                "delta_time",
                dims[:2],
                shape[:2],
                (0, row),
                (count,),
                ("milliseconds", "ms"),
            )
            time_good = bool(refgood[0]) & offsetgood[:, None]
            qpass = (quality > 0.75) & (quality <= 1)
        elif product == "s6-p4-l2-ssha":
            # Official PGS v5 §3.5.4, §5.3.3 and §3.4.3 respectively
            # document code zero for open ocean, no rain and no manoeuvre.
            # This explicitly conservative subset is only a starting screen,
            # not the full mission cal/val editing criteria or L2P SLA QC.
            _, time_good = read(
                "time",
                "time",
                dims,
                shape,
                selector,
                outshape,
                ("seconds since 2000-01-01 00:00:00.0", "seconds since 2000-01-01 00:00:00"),
            )
            rain, rain_good = read("rain", "rain_flag", dims, shape, selector, outshape)
            manoeuvre, manoeuvre_good = read(
                "manoeuvre", "manoeuvre_flag", dims, shape, selector, outshape
            )
            range_count, range_good = read(
                "range_count", "range_ocean_numval", dims, shape, selector, outshape, ("1", "count")
            )
            for key, meanings in {
                "quality": ("open_ocean",),
                "rain": ("no_rain",),
                "manoeuvre": ("no_manoeuvre", "no_maneuver", "not_in_manoeuvre", "not_in_maneuver"),
            }.items():
                _check_p4_flag_metadata(variables[key]["attrs"], meanings)
            qpass = (quality == 0) & rain_good & (rain == 0) & manoeuvre_good & (manoeuvre == 0)
            qpass &= range_good & (range_count > 0)
        else:
            _, time_good = read("time", "time", dims, shape, selector, outshape)
            meanings = variables["quality"]["attrs"].get("flag_meanings", "")
            if not isinstance(meanings, str) or "valid_data_over_ocean" not in meanings.split():
                raise ValueError("Missing official L2P validation flag definitions")
            codes = variables["quality"]["attrs"].get("flag_values")
            if codes not in ([0, 1], "0, 1", "0,1") or meanings.split()[:2] != [
                "valid_data_over_ocean",
                "rejected_data",
            ]:
                raise ValueError("Unexpected official L2P validation flag mapping")
            qpass = quality == 0
        time_units = variables["time"]["attrs"].get("units")
        if not isinstance(time_units, str) or " since " not in time_units:
            raise ValueError("Native CF time reference is missing")
        coords = latgood & longood & (latitude >= -90) & (latitude <= 90)
        longitude_max = 360 if product.endswith("l2p-sla") or product == "s6-p4-l2-ssha" else 180
        coords &= (longitude >= -180) & (longitude <= longitude_max)
        usable = value_good & qgood & qpass & coords & time_good
        arrays["usable"] = put_array(vault, usable.astype("u1"), np)
        # A separate usable mask must always accompany the values. Keep finite
        # quality-rejected physical retrievals in value to preserve evidence.
        arrays["usable_value"] = put_array(vault, np.where(usable, values, 0), np)
    manifest = {
        "schema": SCHEMA,
        "decoder": DECODER,
        "product": product,
        "source_acquisition": acquisition_ref,
        "source_origin": record["origin"],
        "source_kind": spec["kind"],
        "native_member": member,
        "native_sha256": native_hash,
        "native_bytes": native_bytes,
        "platform": platform,
        "native_metadata": meta,
        "documentation": spec["docs"],
        "selected_rows": {"start": start, "count": count, "native_rows": rows},
        "native_dimensions": list(dims),
        "native_shape": list(shape),
        "software": {"numpy": np.__version__, "netCDF4": nc.__version__},
        "variables": variables,
        "arrays": arrays,
        "quality_policy": spec["policy"],
        "total_samples": math.prod(outshape),
        "usable_samples": int(usable.sum()),
        "scope": SCOPE,
    }
    return vault.publish_manifest(manifest)


def decode(vault, acquisition_ref, product, *, member=None, start=0, count=None):
    """Decode a documented native file or explicitly named NetCDF ZIP member."""
    return _decode(vault, acquisition_ref, product, member, start, count)


def blob_refs(manifest):
    yield from (desc["sha256"] for desc in manifest["arrays"].values())


def validate_manifest(m):
    expected_keys = {
        "schema",
        "decoder",
        "product",
        "source_acquisition",
        "source_origin",
        "source_kind",
        "native_member",
        "native_sha256",
        "native_bytes",
        "platform",
        "native_metadata",
        "documentation",
        "selected_rows",
        "native_dimensions",
        "native_shape",
        "software",
        "variables",
        "arrays",
        "quality_policy",
        "total_samples",
        "usable_samples",
        "scope",
    }
    if (
        not isinstance(m, dict)
        or set(m) != expected_keys
        or m.get("schema") != SCHEMA
        or m.get("decoder") != DECODER
        or m.get("scope") != SCOPE
        or m.get("product") not in PRODUCTS
    ):
        raise IntegrityError("Invalid Sentinel NetCDF manifest")
    spec = PRODUCTS[m["product"]]
    if (
        m.get("source_kind") != spec["kind"]
        or m.get("documentation") != spec["docs"]
        or m.get("quality_policy") != spec["policy"]
    ):
        raise IntegrityError("Sentinel scientific profile metadata mismatch")
    for key in ("source_acquisition", "native_sha256"):
        if not isinstance(m.get(key), str) or not SHA256.fullmatch(m[key]):
            raise IntegrityError("Invalid Sentinel native hash reference")
    if (
        m.get("source_origin") not in ("https", "local_file")
        or type(m.get("native_bytes")) is not int
        or not 0 < m["native_bytes"] <= MAX_MEMBER
    ):
        raise IntegrityError("Invalid Sentinel native acquisition context")
    if m.get("native_member") is not None:
        _safe_member(m["native_member"])
    sr, shape = m.get("selected_rows"), m.get("native_shape")
    if (
        not isinstance(sr, dict)
        or set(sr) != {"start", "count", "native_rows"}
        or any(type(n) is not int for n in sr.values())
        or not 0 <= sr["start"] < sr["native_rows"]
        or not 1 <= sr["count"] <= sr["native_rows"] - sr["start"]
        or not isinstance(shape, list)
        or len(shape) not in (1, 3)
        or not all(type(n) is int and n > 0 for n in shape)
    ):
        raise IntegrityError("Invalid Sentinel row selection")
    dims = m.get("native_dimensions")
    if (
        (m["product"].endswith("l2p-sla") or m["product"] == "s6-p4-l2-ssha")
        and (len(shape) != 1 or dims != ["time"])
        or m["product"] == "s5p-no2"
        and (len(shape) != 3 or dims != ["time", "scanline", "ground_pixel"])
        or m["product"] == "s3-slstr-sst"
        and (len(shape) != 3 or dims not in (["time", "nj", "ni"], ["time", "nj", "nl"]))
        or len(shape) == 3
        and shape[0] != 1
        or shape[1 if len(shape) == 3 else 0] != sr["native_rows"]
    ):
        raise IntegrityError("Sentinel native shape/profile mismatch")
    outshape = [sr["count"], shape[-1]] if len(shape) == 3 else [sr["count"]]
    total = math.prod(outshape)
    if (
        total > MAX_POINTS
        or type(m.get("total_samples")) is not int
        or m.get("total_samples") != total
        or type(m.get("usable_samples")) is not int
        or not 0 <= m["usable_samples"] <= total
    ):
        raise IntegrityError("Invalid Sentinel sample denominator")
    if not isinstance(m.get("native_metadata"), dict) or _platform(
        m["product"], m["native_metadata"]
    ) != m.get("platform"):
        raise IntegrityError("Invalid Sentinel platform context")
    keys = {"value", "quality", "latitude", "longitude", "time"}
    if len(shape) == 3:
        keys.add("time_offset")
    if m["product"] == "s6-p4-l2-ssha":
        keys.update(("rain", "manoeuvre", "range_count"))
    expected = {k + suffix for k in keys for suffix in ("", "_packed", "_present")}
    expected.update(("usable", "usable_value"))
    arrays = m.get("arrays")
    if (
        not isinstance(arrays, dict)
        or set(arrays) != expected
        or not isinstance(m.get("variables"), dict)
        or set(m["variables"]) != keys
    ):
        raise IntegrityError("Incomplete Sentinel scientific arrays")
    expected_native_names = {
        "value": spec["field"],
        "quality": spec["quality"],
        "latitude": spec["latitude"],
        "longitude": spec["longitude"],
        "time": "time",
    }
    if m["product"] == "s6-p4-l2-ssha":
        expected_native_names = {
            "value": "/data_01/ku/ssha",
            "quality": "/data_01/surface_classification_flag",
            "latitude": "/data_01/latitude",
            "longitude": "/data_01/longitude",
            "time": "/data_01/time",
            "rain": "/data_01/rain_flag",
            "manoeuvre": "/data_01/manoeuvre_flag",
            "range_count": "/data_01/ku/range_ocean_numval",
        }
    if len(shape) == 3:
        expected_native_names["time_offset"] = (
            "delta_time" if m["product"] == "s5p-no2" else "sst_dtime"
        )
    for key, info in m["variables"].items():
        if (
            not isinstance(info, dict)
            or set(info) != {"name", "dimensions", "attrs"}
            or info["name"] != expected_native_names[key]
            or not isinstance(info["attrs"], dict)
        ):
            raise IntegrityError("Invalid Sentinel variable provenance")
        expected_dims = dims
        if len(shape) == 3 and key == "time":
            expected_dims = ["time"]
        elif m["product"] == "s5p-no2" and key == "time_offset":
            expected_dims = dims[:2]
        elif m["product"] == "s3-slstr-sst" and key in ("latitude", "longitude"):
            expected_dims = dims[1:]
        if info["dimensions"] != expected_dims:
            raise IntegrityError("Invalid Sentinel variable dimension provenance")
        if m["product"] == "s6-p4-l2-ssha" and "_FillValue" not in info["attrs"]:
            raise IntegrityError("Missing P4 native fill-value provenance")
    software = m.get("software")
    if (
        not isinstance(software, dict)
        or set(software) != {"numpy", "netCDF4"}
        or not all(isinstance(x, str) and 0 < len(x) <= 128 for x in software.values())
    ):
        raise IntegrityError("Invalid Sentinel decoder software provenance")
    for key, desc in arrays.items():
        Vault._validate_array(desc)
        expected_shape = outshape
        if key in ("time", "time_packed", "time_present") and len(shape) == 3:
            expected_shape = [1]
        if key.startswith("time_offset") and m["product"] == "s5p-no2":
            expected_shape = [sr["count"]]
        if desc["shape"] != expected_shape:
            raise IntegrityError("Sentinel scientific array coordinate mismatch")
        if key.endswith("_present") or key == "usable":
            if desc["dtype"] != "|u1":
                raise IntegrityError("Invalid Sentinel mask dtype")
        elif not key.endswith("_packed") and desc["dtype"] != "<f8":
            raise IntegrityError("Invalid Sentinel physical array dtype")


# Alias follows the other adapters' validate(v) convention.
validate = validate_manifest


def verify_links(vault, manifest):
    source = _acquisition(vault, manifest["source_acquisition"])
    if source["origin"] != manifest["source_origin"]:
        raise IntegrityError("Sentinel native origin differs from manifest")
    if manifest["native_member"] is None and (
        source["sha256"] != manifest["native_sha256"]
        or source["byte_size"] != manifest["native_bytes"]
    ):
        raise IntegrityError("Sentinel native file differs from acquisition")
    if manifest["native_member"] is not None:
        with _native_file(vault, source, manifest["native_member"]) as (
            _,
            member_hash,
            member_bytes,
        ):
            if member_hash != manifest["native_sha256"] or member_bytes != manifest["native_bytes"]:
                raise IntegrityError("Sentinel native ZIP member differs from manifest")
    for key, desc in manifest["arrays"].items():
        if vault.verify_blob(desc["sha256"]) != desc["byte_size"]:
            raise IntegrityError("Sentinel derived array length mismatch")
        if key == "usable" or key.endswith("_present"):
            mask = vault.get(desc["sha256"])
            if mask.count(0) + mask.count(1) != len(mask):
                raise IntegrityError("Nonbinary Sentinel evidence mask")
            if key == "usable" and mask.count(1) != manifest["usable_samples"]:
                raise IntegrityError("Sentinel usable sample denominator differs from mask")


def replay(vault, report_ref):
    report = vault.verify(report_ref)
    if report["schema"] != SCHEMA:
        raise ValueError("Expected Sentinel NetCDF report")
    rows = report["selected_rows"]
    replayed = decode(
        vault,
        report["source_acquisition"],
        report["product"],
        member=report["native_member"],
        start=rows["start"],
        count=rows["count"],
    )
    if replayed != report_ref:
        raise IntegrityError("Sentinel NetCDF replay differs; check source and library versions")
    return replayed
