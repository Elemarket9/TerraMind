"""Bounded, replayable Sentinel-1 RTC and Sentinel-2 L2A calibrated raster imports.

These are *not* raw SAFE radiometric processing: calibration/quality declarations
must come from the actual product metadata or documented processing recipe.
The declaration is preserved as operator-supplied evidence, not authenticated
provider certification. Never infer calibration from a TIFF filename.
"""

import itertools
import json
import math
import re
import warnings
import zipfile
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from .goes import put_array
from .raster_patterns import components
from .vault import IntegrityError, canonical, digest

SCHEMA = "terramind.sentinel-raster.v1"
ANALYSIS_SCHEMA = "terramind.sentinel-raster-analysis.v1"
SCHEMAS = (SCHEMA, ANALYSIS_SCHEMA)
DECODER = "sentinel-calibrated-raster.v1"
ANALYSIS = "sentinel-past-only-median-mad.v1"
MAX_INPUT = 128 * 1024 * 1024
MAX_PIXELS = 4_000_000
MAX_SCENE_DIM = 50_000
MAX_READ_PIXELS = 8_000_000
MAX_HISTORY = 16
_MAX_ZIP_ENTRIES = 4096
_PROVIDERS = {"Copernicus-CDSE", "ESA-Sentinel", "Element84-EarthSearch", "NASA-OPERA"}
_REMOTE_HOSTS = {
    "download.dataspace.copernicus.eu",
    "catalogue.dataspace.copernicus.eu",
    "zipper.dataspace.copernicus.eu",
    "eodata.dataspace.copernicus.eu",
    "sentinel-cogs.s3.us-west-2.amazonaws.com",
    "e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com",
    "opera-pst-rs-pop1.s3.us-west-2.amazonaws.com",
}
_METADATA_FIELDS = {
    "mission",
    "platform",
    "product_type",
    "product_id",
    "processing_baseline",
    "band",
    "quantity",
    "unit",
    "scale",
    "offset",
    "start",
    "end",
    "calibration_source",
    "quality_policy",
    "quality_source",
}
_METADATA_OPTIONAL = {
    "member",
    "quality_member",
    "window",
    "view_geometry",
    "stac_acquisition",
    "stac_item",
    "stac_asset",
    "stac_grid",
}
_POLICY = (
    "Operator-supplied calibrated-product interpretation; source bytes verified by hash. "
    "No radiometric calibration of raw SAFE data, no claim of provider certification. "
    "Usable = finite calibrated value, valid dataset mask and co-registered quality mask; "
    "unusable values are zero placeholders, not zero measurements."
)
_ANALYSIS_SCOPE = (
    "Exploratory past-only same-grid calibrated pixel deviations. Not a flood, crop, "
    "weather or other hazard classification, causal claim or operational warning."
)


def _require(condition, message):
    if not condition:
        raise IntegrityError(message)


def _address(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _time(value):
    _require(isinstance(value, str) and value.endswith("Z"), "Expected UTC timestamp")
    try:
        dt = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise IntegrityError("Invalid UTC timestamp") from exc
    _require(dt.tzinfo == timezone.utc, "Expected UTC timestamp")
    return dt


def _number(value):
    _require(isinstance(value, str) and 0 < len(value) <= 32, "Explicit decimal string required")
    try:
        n = Decimal(value)
    except InvalidOperation as exc:
        raise IntegrityError("Invalid calibration coefficient") from exc
    _require(n.is_finite() and abs(n) <= Decimal(1000000), "Invalid calibration magnitude")
    return n


def _member(path):
    _require(
        isinstance(path, str)
        and 0 < len(path) <= 1024
        and "\\" not in path
        and not path.startswith("/")
        and not any(p in ("", ".", "..") for p in path.split("/"))
        and PurePosixPath(path).suffix.lower() in (".tif", ".tiff", ".jp2"),
        "Select one exact safe GeoTIFF or JP2 member",
    )
    return path


def validate_metadata(meta):
    _require(
        isinstance(meta, dict)
        and _METADATA_FIELDS <= set(meta)
        and set(meta) <= _METADATA_FIELDS | _METADATA_OPTIONAL,
        "Incomplete or unknown calibrated raster declaration",
    )
    for name in _METADATA_FIELDS - {"scale", "offset", "start", "end"}:
        s = meta[name]
        _require(
            isinstance(s, str) and 0 < len(s.strip()) <= 2048 and not any(ord(c) < 32 for c in s),
            f"Missing or invalid {name}",
        )
    stac_keys = {"stac_acquisition", "stac_item", "stac_asset", "stac_grid"}
    if stac_keys & set(meta):
        _require(
            stac_keys <= set(meta)
            and _address(meta["stac_acquisition"])
            and meta["mission"] == "Sentinel-2"
            and all(
                isinstance(meta[k], str) and 0 < len(meta[k]) <= 256
                for k in ("stac_item", "stac_asset")
            )
            and "member" not in meta
            and "quality_member" not in meta,
            "Invalid public STAC source declaration",
        )
    _require(
        _time(meta["end"]) > _time(meta["start"])
        or stac_keys <= set(meta)
        and _time(meta["end"]) == _time(meta["start"]),
        "Invalid product observation interval",
    )
    scale, offset = _number(meta["scale"]), _number(meta["offset"])
    _require(scale > 0, "Calibration scale must be positive")
    _require(meta["unit"] == "1", "Only dimensionless calibrated power or reflectance supported")
    if meta["mission"] == "Sentinel-1":
        _require(
            re.fullmatch(r"S1[A-D]", meta["platform"]) is not None
            and meta["product_type"] == "RTC"
            and meta["quantity"] == "gamma0_terrain_linear_power"
            and meta["band"] in ("HH", "HV", "VV", "VH")
            and scale == 1
            and offset == 0
            and meta["quality_policy"] == "s1-binary-valid"
            and isinstance(meta.get("view_geometry"), str)
            and 0 < len(meta["view_geometry"].strip()) <= 256
            and not any(ord(c) < 32 for c in meta["view_geometry"]),
            "Require Sentinel-1 RTC calibrated linear gamma0 power, documented comparable view geometry and binary validity mask; not GRD amplitude or dB",
        )
    elif meta["mission"] == "Sentinel-2":
        _require(
            re.fullmatch(r"S2[A-D]", meta["platform"]) is not None
            and meta["product_type"] == "L2A"
            and meta["quantity"] == "boa_reflectance"
            and meta["band"]
            in ("B01", "B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B09", "B11", "B12")
            and meta["quality_policy"] == "s2-scl-clear-land-water"
            and "view_geometry" not in meta,
            "Require Sentinel-2 L2A bottom-of-atmosphere reflectance and co-registered SCL mask",
        )
    else:
        raise IntegrityError("Only Sentinel-1 RTC and Sentinel-2 L2A are supported")
    for key in ("member", "quality_member"):
        if key in meta:
            _member(meta[key])
    if "window" in meta:
        w = meta["window"]
        _require(
            isinstance(w, list)
            and len(w) == 4
            and all(type(x) is int for x in w)
            and min(w[:2]) >= 0
            and min(w[2:]) > 0
            and max(w) <= MAX_SCENE_DIM
            and w[2] * w[3] <= MAX_PIXELS,
            "Window must be [row, column, height, width] with bounded positive size",
        )


def _source(vault, ref, member=None):
    _require(_address(ref), "Invalid acquisition reference")
    m = vault.manifest(ref)
    _require(
        m["schema"] == "terramind.acquisition.v1"
        and m["provider"] in _PROVIDERS
        and m["byte_size"] <= MAX_INPUT,
        "Expected a bounded Sentinel provider acquisition",
    )
    if m["origin"] == "https":
        url = urlsplit(m["source_uri"])
        _require(
            url.scheme == "https"
            and url.hostname in _REMOTE_HOSTS
            and not url.username
            and not url.password
            and url.port in (None, 443)
            and not url.fragment,
            "Unapproved Sentinel product source",
        )
    vault.verify(ref)
    raw = vault.get(m["sha256"])
    if member is not None:
        _member(member)
        try:
            with zipfile.ZipFile(BytesIO(raw)) as archive:
                members = archive.infolist()
                _require(len(members) <= _MAX_ZIP_ENTRIES, "Archive member limit exceeded")
                matching = [x for x in members if x.filename == member]
                _require(len(matching) == 1, "Missing or duplicate selected raster member")
                info = matching[0]
                _require(
                    not info.is_dir()
                    and not (info.flag_bits & 1)
                    and (info.external_attr >> 16 & 0o170000) != 0o120000
                    and 0 < info.file_size <= MAX_INPUT
                    and info.compress_size > 0
                    and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                    "Invalid, encrypted, excessive or unsupported selected member",
                )
                with archive.open(info) as stream:
                    raw = stream.read(MAX_INPUT + 1)
                _require(len(raw) == info.file_size, "Selected member size mismatch")
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError) as exc:
            raise IntegrityError("Invalid bounded Sentinel ZIP product") from exc
    _require(
        0 < len(raw) <= MAX_INPUT
        and (
            raw[:4] in (b"II*\0", b"MM\0*", b"II+\0", b"MM\0+")
            or raw[:12] == b"\x00\x00\x00\x0cjP  \r\n\x87\n"
        ),
        "A calibrated GeoTIFF or JP2 is required; raw SAFE/VRT is not decoded",
    )
    return m, raw


def _stac(vault, ref, item_id, asset_key):
    acquisition = vault.manifest(ref)
    uri = urlsplit(acquisition.get("source_uri", ""))
    _require(
        acquisition.get("schema") == "terramind.acquisition.v1"
        and acquisition.get("provider") == "Element84-EarthSearch"
        and acquisition.get("origin") == "https"
        and acquisition.get("format") == "stac-json"
        and 0 < acquisition["byte_size"] <= 2 * 1024 * 1024
        and uri.scheme == "https"
        and uri.hostname == "earth-search.aws.element84.com"
        and uri.path == "/v1/search"
        and not uri.username
        and not uri.password
        and not uri.fragment
        and uri.port in (None, 443),
        "Require verified public Earth Search STAC acquisition",
    )
    vault.verify(ref)
    from .ocean_observations import unique_object

    page = json.loads(vault.get(acquisition["sha256"]), object_pairs_hook=unique_object)
    _require(isinstance(page, dict), "Invalid STAC response")
    rows = page.get("features", [])
    _require(isinstance(rows, list) and 0 < len(rows) <= 100, "Invalid bounded STAC page")
    items = [x for x in rows if x.get("id") == item_id and x.get("collection") == "sentinel-2-l2a"]
    _require(len(items) == 1, "Expected exact unique Sentinel-2 L2A STAC item")
    item = items[0]
    props = item["properties"]
    assets = item["assets"]
    _require(props.get("s2:product_type") == "S2MSI2A", "Unsupported STAC product type")
    data = assets[asset_key]
    quality = assets["scl"]
    for a in (data, quality):
        u = urlsplit(a["href"])
        _require(
            u.scheme == "https"
            and u.hostname
            in {
                "sentinel-cogs.s3.us-west-2.amazonaws.com",
                "e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com",
            }
            and not u.query
            and not u.username
            and not u.password
            and not u.fragment
            and u.port in (None, 443)
            and u.path.endswith(".tif"),
            "Expected public COG asset",
        )
    _require(
        data["href"] != quality["href"]
        and data["proj:shape"] == quality["proj:shape"]
        and data["proj:transform"] == quality["proj:transform"],
        "STAC quality grid mismatch",
    )
    rb = data["raster:bands"]
    qb = quality["raster:bands"]
    eb = data["eo:bands"]
    _require(
        len(rb) == len(qb) == len(eb) == 1 and rb[0].get("nodata") == qb[0].get("nodata") == 0,
        "Unsupported STAC packed and quality band descriptors",
    )
    scale, offset = str(rb[0]["scale"]), str(rb[0]["offset"])
    when = props["datetime"]
    start = props.get("start_datetime") or when
    end = props.get("end_datetime") or when
    platform = props["platform"].upper().replace("SENTINEL-", "S")
    return (
        {
            "mission": "Sentinel-2",
            "platform": platform,
            "product_type": "L2A",
            "product_id": item_id,
            "processing_baseline": props["s2:processing_baseline"],
            "band": eb[0]["name"],
            "quantity": "boa_reflectance",
            "unit": "1",
            "scale": scale,
            "offset": offset,
            "start": start,
            "end": end,
            "calibration_source": "Archived Earth Search STAC raster:bands scale and offset",
            "quality_policy": "s2-scl-clear-land-water",
            "quality_source": "Same STAC item SCL raster",
            "stac_acquisition": ref,
            "stac_item": item_id,
            "stac_asset": asset_key,
            "stac_grid": {
                "shape": data["proj:shape"],
                "transform": data["proj:transform"],
                "epsg": props["proj:epsg"],
            },
        },
        data["href"],
        quality["href"],
    )


def earthsearch_metadata(vault, stac_acquisition, item, asset, *, window=None):
    metadata, _, _ = _stac(vault, stac_acquisition, item, asset)
    if window is not None:
        metadata["window"] = window
    validate_metadata(metadata)
    return metadata


def _bind_product(vault, record, meta, role):
    """Cross-check official catalogue linkage when available.

    A product fetched from CDSE cannot be re-labelled as a different mission,
    processing level or product by the caller's operator-supplied declaration.
    Authorized local exports lack this independent catalogue link and are
    explicitly retained as operator-attributed imports.
    """
    if "stac_acquisition" in meta:
        expected, data, quality = _stac(
            vault, meta["stac_acquisition"], meta["stac_item"], meta["stac_asset"]
        )
        _require(
            all(meta.get(k) == value for k, value in expected.items()),
            "Declared calibration differs from archived STAC metadata",
        )
        _require(
            record["provider"] == "Element84-EarthSearch"
            and record["origin"] == "https"
            and record["source_uri"] == (data if role == "data" else quality),
            "Raster source URL differs from declared STAC band/quality asset",
        )
        return meta["stac_item"]
    if "sentinel_catalog_page" not in record:
        return None
    from .sentinel_source import Query
    from .sentinel_source import replay as replay_catalog

    query = Query(**record["sentinel_query"])
    expected = "s1" if meta["mission"] == "Sentinel-1" else "s2"
    _require(query.lane == expected, "Sentinel catalogue mission mismatch")
    result = replay_catalog(vault, query, record["sentinel_catalog_page"])
    product = next((r for r in result["entries"] if r["id"] == record["sentinel_product_id"]), None)
    _require(product is not None, "Sentinel catalogue product missing")
    name = product["name"]
    _require(
        meta["product_id"] in (name, product["id"]), "Sentinel catalogue product identity mismatch"
    )
    _require(
        name.startswith(meta["platform"])
        and ("RTC" in name if expected == "s1" else "MSIL2A" in name),
        "Catalogue product processing level is not the declared calibrated raster",
    )

    # Catalogue observation interval must agree exactly as instants, regardless
    # of formatting differences in fractional seconds.
    def time(value):
        _require(isinstance(value, str), "Catalogue observation time missing")
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise IntegrityError("Invalid catalogue observation timestamp") from exc

    _require(
        time(product["start"]) == _time(meta["start"])
        and time(product["end"]) == _time(meta["end"]),
        "Catalogue observation time mismatch",
    )
    return product["id"]


def _deps():
    try:
        import numpy as np
        import rasterio
        from rasterio.io import MemoryFile
        from rasterio.windows import Window
    except ImportError as exc:
        raise ValueError(
            "Sentinel rasters require optional numpy and rasterio dependencies"
        ) from exc
    return np, rasterio, MemoryFile, Window


def _window(ds, meta, Window):
    _require(
        ds.driver in ("GTiff", "JP2OpenJPEG")
        and ds.count == 1
        and not ds.subdatasets
        and 0 < ds.width <= MAX_SCENE_DIM
        and 0 < ds.height <= MAX_SCENE_DIM,
        "Require a bounded single-band GeoTIFF or JP2",
    )
    r, c, h, w = meta.get("window", [0, 0, ds.height, ds.width])
    _require(
        r + h <= ds.height and c + w <= ds.width and h * w <= MAX_PIXELS,
        "Selected window exceeds raster dimensions or pixel budget",
    )
    # Native reads decompress intersected blocks, not just requested output pixels.
    bh, bw = ds.block_shapes[0]
    nr = (r + h - 1) // bh - r // bh + 1
    nc = (c + w - 1) // bw - c // bw + 1
    _require(nr * nc * bh * bw <= MAX_READ_PIXELS, "Native block read exceeds pixel budget")
    return Window(c, r, w, h)


def _grid(ds, window):
    _require(
        ds.crs is not None and (ds.crs.is_projected or ds.crs.is_geographic), "Missing Earth CRS"
    )
    affine = ds.window_transform(window)
    matrix = [float(x) for x in tuple(affine)[:6]]
    _require(
        all(math.isfinite(x) for x in matrix)
        and abs(matrix[0] * matrix[4] - matrix[1] * matrix[3]) > 0
        and not ds.transform.is_identity
        and not ds.gcps[0]
        and not ds.rpcs,
        "Invalid or unsupported affine georeferencing",
    )
    crs = ds.crs.to_wkt()
    _require(isinstance(crs, str) and 0 < len(crs) <= 16384, "Invalid CRS metadata")
    return {"crs_wkt": crs, "transform": matrix, "shape": [int(window.height), int(window.width)]}


def _read_data(raw, meta, quality=False):
    np, rasterio, MemoryFile, Window = _deps()
    jp2 = raw[:12] == b"\x00\x00\x00\x0cjP  \r\n\x87\n"
    _require(
        not jp2 or meta["mission"] == "Sentinel-2", "JP2 is supported only for L2A optical rasters"
    )
    driver = "JP2OpenJPEG" if jp2 else "GTiff"
    with (
        rasterio.Env(
            GDAL_PAM_ENABLED="NO", GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", PROJ_NETWORK="OFF"
        ),
        MemoryFile(raw) as mem,
        mem.open(driver=driver) as ds,
    ):
        _require(ds.driver == driver, "Unexpected raster decoder")
        win = _window(ds, meta, Window)
        grid = _grid(ds, win)
        dtype = np.dtype(ds.dtypes[0])
        _require(
            dtype.kind in ("iu" if quality else "iuf") and dtype.itemsize <= 8,
            "Unsupported measurement type",
        )
        data = np.asarray(ds.read(1, window=win))
        valid = np.asarray(ds.read_masks(1, window=win)) != 0
        s, o = float(ds.scales[0]), float(ds.offsets[0])
        _require(math.isfinite(s) and math.isfinite(o), "Invalid GeoTIFF calibration metadata")
        _require(not quality or (s, o) == (1.0, 0.0), "Quality mask cannot be calibrated")
        nodata = ds.nodatavals[0]
        if nodata is not None and math.isfinite(nodata):
            valid &= data != nodata
        unit = ds.units[0]
        details = {
            "source_shape": [ds.height, ds.width],
            "driver": ds.driver,
            "dtype": dtype.name,
            "embedded_scale": s,
            "embedded_offset": o,
            "embedded_unit": unit,
            "nodata": nodata if nodata is None or math.isfinite(nodata) else str(nodata),
        }
        return grid, data, valid, details


def decode(vault, acquisition, metadata, quality_acquisition=None):
    """Decode a calibrated GeoTIFF or S2 L2A JP2 and matching quality raster.

    quality_acquisition may equal acquisition only when different ZIP members
    are named. Both byte hashes and the complete interpretation are preserved.
    """
    validate_metadata(metadata)
    _require(_address(quality_acquisition), "A quality raster acquisition is mandatory")
    _require(
        acquisition != quality_acquisition
        or (
            "member" in metadata
            and "quality_member" in metadata
            and metadata["member"] != metadata["quality_member"]
        ),
        "Quality raster must be a distinct acquisition or archive member",
    )
    np, rasterio, _, _ = _deps()
    source, raw = _source(vault, acquisition, metadata.get("member"))
    quality_source, quality_raw = _source(
        vault, quality_acquisition, metadata.get("quality_member")
    )
    _require(
        source["provider"] == quality_source["provider"], "Measurement and mask provider mismatch"
    )
    product = _bind_product(vault, source, metadata, "data")
    quality_product = _bind_product(vault, quality_source, metadata, "quality")
    _require(
        product is None and quality_product is None or product == quality_product,
        "Measurement and quality product must have identical catalogue identity",
    )

    _require(digest(raw) != digest(quality_raw), "Measurement and quality raster bytes identical")
    grid, packed, valid, native = _read_data(raw, metadata)
    qgrid, flags, qvalid, qnative = _read_data(quality_raw, metadata, quality=True)
    _require(
        grid == qgrid and native["source_shape"] == qnative["source_shape"],
        "Quality mask grid differs; no resampling allowed",
    )
    if "stac_grid" in metadata:
        declared = metadata["stac_grid"]
        _require(
            declared["shape"] == native["source_shape"]
            and len(declared["transform"]) == 6
            and type(declared["epsg"]) is int,
            "STAC raster dimensions/CRS mismatch",
        )
        row, col, _, _ = metadata.get("window", [0, 0, *native["source_shape"]])
        transform = declared["transform"]
        expected = list(transform)
        expected[2] += transform[0] * col + transform[1] * row
        expected[5] += transform[3] * col + transform[4] * row
        _require(
            all(
                math.isclose(float(x), float(y), rel_tol=0, abs_tol=1e-7)
                for x, y in zip(expected, grid["transform"])
            )
            and rasterio.crs.CRS.from_wkt(grid["crs_wkt"]).to_epsg() == declared["epsg"],
            "STAC raster geographic transform differs from actual COG",
        )
    scale, offset = float(_number(metadata["scale"])), float(_number(metadata["offset"]))
    if (native["embedded_scale"], native["embedded_offset"]) != (1.0, 0.0):
        _require(
            math.isclose(native["embedded_scale"], scale, rel_tol=1e-12, abs_tol=1e-15)
            and math.isclose(native["embedded_offset"], offset, rel_tol=1e-12, abs_tol=1e-15),
            "GeoTIFF and declared calibration disagree",
        )
    if native["embedded_unit"] not in (
        None,
        "",
        "1",
        "unitless",
        "dimensionless",
        "reflectance",
        "linear_power",
    ):
        raise IntegrityError("GeoTIFF unit is incompatible with declared power or reflectance")
    if metadata["mission"] == "Sentinel-1":
        _require(
            packed.dtype.kind == "f", "Sentinel-1 RTC linear-power samples must be floating-point"
        )
        _require(np.isin(flags[qvalid], [0, 1]).all(), "Unknown binary validity codes")
        selected = flags == 1
    else:
        _require(np.isin(flags[qvalid], list(range(12))).all(), "Unknown Sentinel-2 SCL codes")
        selected = np.isin(flags, [4, 5, 6])
        if native["driver"] == "JP2OpenJPEG":
            valid &= packed != 0
    with np.errstate(over="ignore", invalid="ignore"):
        physical = packed.astype("float64") * scale + offset
    usable = valid & qvalid & selected & np.isfinite(physical)
    if metadata["mission"] == "Sentinel-1":
        usable &= physical >= 0
    # Keep native samples, flags, original masks and complete usable mask, not
    # merely the calibrated numbers. Negative S2 reflectance can be legitimate.
    arrays = {
        "packed": put_array(vault, packed, np),
        "quality_flags": put_array(vault, flags, np),
        "data_valid": put_array(vault, valid.astype("u1"), np),
        "quality_valid": put_array(vault, qvalid.astype("u1"), np),
        "physical": put_array(vault, np.where(usable, physical, 0.0).astype("<f8"), np),
        "usable": put_array(vault, usable.astype("u1"), np),
    }
    grid.update(
        {
            "mission": metadata["mission"],
            "platform": metadata["platform"],
            "product_type": metadata["product_type"],
            "processing_baseline": metadata["processing_baseline"],
            "band": metadata["band"],
            "quantity": metadata["quantity"],
            "unit": metadata["unit"],
            "quality_policy": metadata["quality_policy"],
            "view_geometry": metadata.get("view_geometry"),
        }
    )
    manifest = {
        "schema": SCHEMA,
        "decoder": DECODER,
        "source_acquisition": acquisition,
        "quality_acquisition": quality_acquisition,
        "source_member_sha256": digest(raw),
        "quality_member_sha256": digest(quality_raw),
        "metadata": metadata,
        "metadata_origin": "operator_supplied_product_interpretation",
        "software": {
            "numpy": np.__version__,
            "rasterio": rasterio.__version__,
            "GDAL": rasterio.__gdal_version__,
        },
        "native": native,
        "quality_native": qnative,
        "grid": grid,
        "grid_identity": digest(canonical(grid)),
        "arrays": arrays,
        "total_pixels": int(usable.size),
        "usable_pixels": int(usable.sum()),
        "scope": _POLICY,
    }
    return vault.publish_manifest(manifest)


def _count(value, hi):
    return type(value) is int and 0 <= value <= hi


def _descriptors(arrays, names, shape):
    _require(isinstance(arrays, dict) and set(arrays) == set(names), "Unexpected arrays")
    for name, d in arrays.items():
        _require(
            isinstance(d, dict)
            and set(d) == {"sha256", "dtype", "shape", "byte_size", "order"}
            and _address(d["sha256"])
            and isinstance(d["dtype"], str)
            and re.fullmatch(r"(?:[<|][iuf][1248])", d["dtype"]) is not None
            and d["shape"] == shape
            and d["order"] == "C"
            and type(d["byte_size"]) is int
            and d["byte_size"] == shape[0] * shape[1] * int(d["dtype"][-1]),
            f"Invalid array descriptor {name}",
        )


def validate(manifest):
    _require(
        isinstance(manifest, dict) and manifest.get("schema") in SCHEMAS,
        "Unknown Sentinel raster schema",
    )
    schema = manifest["schema"]
    if schema == SCHEMA:
        keys = {
            "schema",
            "decoder",
            "source_acquisition",
            "quality_acquisition",
            "source_member_sha256",
            "quality_member_sha256",
            "metadata",
            "metadata_origin",
            "software",
            "native",
            "quality_native",
            "grid",
            "grid_identity",
            "arrays",
            "total_pixels",
            "usable_pixels",
            "scope",
        }
        _require(
            set(manifest) == keys
            and manifest["decoder"] == DECODER
            and manifest["scope"] == _POLICY,
            "Invalid raster manifest",
        )
        for key in (
            "source_acquisition",
            "quality_acquisition",
            "source_member_sha256",
            "quality_member_sha256",
        ):
            _require(_address(manifest[key]), "Invalid source reference")
        _require(
            manifest["metadata_origin"] == "operator_supplied_product_interpretation",
            "Unsupported metadata origin",
        )
        validate_metadata(manifest["metadata"])
        grid = manifest["grid"]
        _require(
            isinstance(grid, dict)
            and set(grid)
            == {
                "crs_wkt",
                "transform",
                "shape",
                "mission",
                "platform",
                "product_type",
                "processing_baseline",
                "band",
                "quantity",
                "unit",
                "quality_policy",
                "view_geometry",
            },
            "Invalid calibrated grid",
        )
        _require(
            isinstance(grid["crs_wkt"], str) and 0 < len(grid["crs_wkt"]) <= 16384, "Invalid CRS"
        )
        tr = grid["transform"]
        _require(
            isinstance(tr, list)
            and len(tr) == 6
            and all(type(x) in (int, float) and math.isfinite(x) for x in tr)
            and tr[0] * tr[4] - tr[1] * tr[3] != 0,
            "Invalid affine",
        )
        for key in (
            "mission",
            "platform",
            "product_type",
            "processing_baseline",
            "band",
            "quantity",
            "unit",
            "quality_policy",
            "view_geometry",
        ):
            _require(grid[key] == manifest["metadata"].get(key), "Grid metadata mismatch")
        shape = grid["shape"]
        _require(
            isinstance(shape, list)
            and len(shape) == 2
            and all(type(x) is int and x > 0 for x in shape)
            and shape[0] * shape[1] <= MAX_PIXELS,
            "Invalid grid size",
        )
        _require(
            digest(canonical(grid)) == manifest["grid_identity"]
            and manifest["total_pixels"] == shape[0] * shape[1]
            and _count(manifest["usable_pixels"], shape[0] * shape[1]),
            "Grid identity or counts invalid",
        )
        _descriptors(
            manifest["arrays"],
            ("packed", "quality_flags", "data_valid", "quality_valid", "physical", "usable"),
            shape,
        )
        for k in ("data_valid", "quality_valid", "usable"):
            _require(manifest["arrays"][k]["dtype"] == "|u1", "Invalid binary mask")
        _require(manifest["arrays"]["physical"]["dtype"] == "<f8", "Invalid calibrated array")
    else:
        _require(
            set(manifest)
            == {
                "schema",
                "algorithm",
                "target",
                "history",
                "parameters",
                "grid_identity",
                "arrays",
                "counts",
                "groups",
                "software",
                "scope",
            }
            and manifest["algorithm"] == ANALYSIS
            and manifest["scope"] == _ANALYSIS_SCOPE,
            "Invalid analysis manifest",
        )
        history = manifest["history"]
        p = manifest["parameters"]
        _require(
            _address(manifest["grid_identity"])
            and _address(manifest["target"])
            and isinstance(history, list)
            and 2 <= len(history) <= MAX_HISTORY
            and all(_address(x) for x in history)
            and len(set(history)) == len(history)
            and manifest["target"] not in history,
            "Invalid analysis input",
        )
        _require(
            isinstance(p, dict)
            and set(p) == {"min_history", "threshold"}
            and type(p["min_history"]) is int
            and 2 <= p["min_history"] <= len(history)
            and 0 < _number(p["threshold"]) <= 1000,
            "Invalid analysis parameters",
        )
        shape = manifest["arrays"].get("candidate", {}).get("shape")
        _require(
            isinstance(shape, list)
            and len(shape) == 2
            and all(type(x) is int and x > 0 for x in shape)
            and shape[0] * shape[1] <= MAX_PIXELS,
            "Invalid analysis shape",
        )
        _descriptors(
            manifest["arrays"],
            (
                "eligible",
                "candidate",
                "support_count",
                "baseline_median",
                "baseline_mad",
                "deviation",
            ),
            shape,
        )
        for k in ("eligible", "candidate", "support_count"):
            _require(manifest["arrays"][k]["dtype"] == "|u1", "Invalid analysis mask")
        for k in ("baseline_median", "baseline_mad", "deviation"):
            _require(manifest["arrays"][k]["dtype"] == "<f8", "Invalid analysis numerical array")
        counts = manifest["counts"]
        _require(
            isinstance(counts, dict)
            and set(counts) == {"total_pixels", "eligible_pixels", "candidate_pixels"}
            and counts["total_pixels"] == shape[0] * shape[1]
            and _count(counts["eligible_pixels"], counts["total_pixels"])
            and _count(counts["candidate_pixels"], counts["eligible_pixels"]),
            "Invalid analysis counts",
        )


def blob_refs(manifest):
    for desc in manifest["arrays"].values():
        yield desc["sha256"]


def manifest_refs(manifest):
    if manifest["schema"] == SCHEMA:
        yield manifest["source_acquisition"]
        yield manifest["quality_acquisition"]
        if "stac_acquisition" in manifest["metadata"]:
            yield manifest["metadata"]["stac_acquisition"]
    else:
        yield manifest["target"]
        yield from manifest["history"]


def verify_links(vault, manifest):
    for desc in manifest["arrays"].values():
        _require(
            vault.verify_blob(desc["sha256"]) == desc["byte_size"], "Raster blob size mismatch"
        )
    if manifest["schema"] == SCHEMA:
        meta = manifest["metadata"]
        linked_products = []
        for ref, member, expected, role in (
            (
                manifest["source_acquisition"],
                meta.get("member"),
                manifest["source_member_sha256"],
                "data",
            ),
            (
                manifest["quality_acquisition"],
                meta.get("quality_member"),
                manifest["quality_member_sha256"],
                "quality",
            ),
        ):
            record, raw = _source(vault, ref, member)
            _require(digest(raw) == expected, "Raster source bytes differ from declared member")
            linked_products.append(_bind_product(vault, record, meta, role))
        _require(
            linked_products[0] == linked_products[1],
            "Measurement and quality product must have identical catalogue identity",
        )
    else:
        refs = [manifest["target"], *manifest["history"]]
        records = [vault.manifest(r) for r in refs]
        for r, record in zip(refs, records):
            _require(
                record["schema"] == SCHEMA and record["grid_identity"] == manifest["grid_identity"],
                "Analysis source schema/grid mismatch",
            )
            vault.verify(r)
        _check_times(records[0], records[1:])


def _check_times(current, history):
    entries = [m["metadata"] for m in history]
    now = current["metadata"]
    # Prevent duplicated source or overlapping time windows masquerading as history.
    _require(
        all(_time(x["end"]) < _time(now["start"]) for x in entries)
        and all(_time(a["end"]) < _time(b["start"]) for a, b in itertools.pairwise(entries)),
        "History must be strictly earlier, ordered and nonoverlapping",
    )
    all_sources = [current["source_member_sha256"], *[m["source_member_sha256"] for m in history]]
    _require(
        len(set(all_sources)) == len(all_sources),
        "Duplicate source bytes are not independent history",
    )


def analyze(vault, target, history, min_history=3, threshold="4"):
    """Past-only robust pixel screening; all compared grids and units identical."""
    np, _, _, _ = _deps()
    cutoff = _number(threshold)
    _require(
        type(min_history) is int
        and 2 <= min_history <= len(history) <= MAX_HISTORY
        and len(set(history)) == len(history)
        and target not in history
        and 0 < cutoff <= 1000,
        "Invalid history or threshold",
    )
    current = vault.verify(target)
    past = [(r, vault.verify(r)) for r in history]
    _require(
        current["schema"] == SCHEMA
        and all(
            m["schema"] == SCHEMA and m["grid_identity"] == current["grid_identity"]
            for _, m in past
        ),
        "Require comparable native Sentinel grids, units and processing",
    )
    past.sort(key=lambda item: _time(item[1]["metadata"]["start"]))
    _check_times(current, [m for _, m in past])
    # Do not train on a forged derived array that merely has consistent hashes.
    for ref in [target, *[r for r, _ in past]]:
        replay(vault, ref)

    def mapped(desc):
        return np.memmap(
            vault._path("objects", desc["sha256"]),
            mode="r",
            dtype=desc["dtype"],
            shape=tuple(desc["shape"]),
        )

    values = mapped(current["arrays"]["physical"])
    good = mapped(current["arrays"]["usable"])
    prior = [mapped(m["arrays"]["physical"]) for _, m in past]
    masks = [mapped(m["arrays"]["usable"]) for _, m in past]
    h, w = values.shape
    tile = max(1, min(h, (8 * 1024 * 1024) // max(1, w * len(prior) * 8 * 4)))
    eligible = np.zeros((h, w), dtype="u1")
    candidate = eligible.copy()
    support = eligible.copy()
    center = np.zeros((h, w), dtype="<f8")
    mad = center.copy()
    deviation = center.copy()
    for row in range(0, h, tile):
        sl = slice(row, min(h, row + tile))
        stack = np.stack(
            [np.where(mask[sl] == 1, data[sl], np.nan) for mask, data in zip(masks, prior)]
        )
        n = np.count_nonzero(np.isfinite(stack), axis=0)
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore", message="All-NaN slice encountered", category=RuntimeWarning
            )
            med = np.nanmedian(stack, axis=0)
            spread = np.nanmedian(np.abs(stack - med[None, :, :]), axis=0)
        ok = (
            (good[sl] == 1)
            & np.isfinite(values[sl])
            & (n >= min_history)
            & np.isfinite(med)
            & np.isfinite(spread)
        )
        delta = np.where(ok, values[sl] - med, 0.0)
        _require(np.isfinite(delta).all(), "Nonfinite deviation")
        marked = ok & (
            ((spread > 0) & (np.abs(delta) >= float(cutoff) * 1.4826 * spread))
            | ((spread == 0) & (delta != 0))
        )
        eligible[sl] = ok.astype("u1")
        candidate[sl] = marked.astype("u1")
        support[sl] = n.astype("u1")
        center[sl] = np.where(ok, med, 0.0)
        mad[sl] = np.where(ok, spread, 0.0)
        deviation[sl] = delta
    groups, scipy_version = components(candidate, np)
    arrays = {
        k: put_array(vault, v, np)
        for k, v in (
            ("eligible", eligible),
            ("candidate", candidate),
            ("support_count", support),
            ("baseline_median", center),
            ("baseline_mad", mad),
            ("deviation", deviation),
        )
    }
    return vault.publish_manifest(
        {
            "schema": ANALYSIS_SCHEMA,
            "algorithm": ANALYSIS,
            "target": target,
            "history": [r for r, _ in past],
            "parameters": {"min_history": min_history, "threshold": str(cutoff)},
            "grid_identity": current["grid_identity"],
            "arrays": arrays,
            "counts": {
                "total_pixels": h * w,
                "eligible_pixels": int(eligible.sum()),
                "candidate_pixels": int(candidate.sum()),
            },
            "groups": groups,
            "software": {"numpy": np.__version__, "scipy": scipy_version},
            "scope": _ANALYSIS_SCOPE,
        }
    )


def replay(vault, address):
    m = vault.verify(address)
    if m["schema"] == SCHEMA:
        reproduced = decode(vault, m["source_acquisition"], m["metadata"], m["quality_acquisition"])
    elif m["schema"] == ANALYSIS_SCHEMA:
        reproduced = analyze(vault, m["target"], m["history"], **m["parameters"])
    else:
        raise IntegrityError("Unsupported Sentinel raster replay")
    _require(reproduced == address, "Sentinel raster replay differs")
    return address
