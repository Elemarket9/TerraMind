"""Public NOAA GOES ABI L1b catalog access and quality-preserving NetCDF decoding.

L1b radiance is calibrated instrument data, not unprocessed L0 samples.
Catalog XML, original NetCDF4 bytes and packed sample arrays remain immutable.
"""

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import json
import re
from urllib.parse import urlencode, quote, urlsplit
from urllib.request import Request, build_opener
from urllib.error import HTTPError
import xml.etree.ElementTree as ET

from .catalog import NoRedirect, utc, page_manifest
from .vault import Vault, canonical, IntegrityError, digest

S3_NS = {"s": "http://s3.amazonaws.com/doc/2006-03-01/"}
MAX_CATALOG_BYTES = 4 * 1024 * 1024
MAX_RASTER_INPUT = 128 * 1024 * 1024
MAX_PIXELS = 4_000_000
GOES_DECODER = "goes-abi-l1b-radiance.v1"


@dataclass(frozen=True)
class GoesQuery:
    satellite: int
    hour: str
    sector: str
    band: int
    mode: int = 6
    limit: int = 10
    page_size: int = 20
    max_pages: int = 10

    def validate(self):
        date = datetime.strptime(self.hour, "%Y-%m-%dT%H:%M:%SZ")
        if (
            date.minute
            or date.second
            or date.year < 2017
            or date.year > datetime.now(timezone.utc).year
        ):
            raise ValueError("GOES discovery requires an explicit UTC hour boundary")
        if self.satellite not in (16, 17, 18, 19) or self.sector not in ("F", "C", "M1", "M2"):
            raise ValueError("Unsupported GOES satellite or scene")
        if not 1 <= self.band <= 16 or self.mode not in (3, 4, 6):
            raise ValueError("Invalid ABI channel or scan mode")
        if (
            not 1 <= self.limit <= 1000
            or not 1 <= self.page_size <= 100
            or not 1 <= self.max_pages <= 100
        ):
            raise ValueError("Invalid bounded catalog limits")
        return date

    @property
    def base(self):
        return f"https://noaa-goes{self.satellite}.s3.amazonaws.com/"

    def prefix(self):
        time = self.validate()
        sector = "M" if self.sector.startswith("M") else self.sector
        return (
            f"ABI-L1b-Rad{sector}/{time.year}/{time.timetuple().tm_yday:03d}/{time.hour:02d}/"
            f"OR_ABI-L1b-Rad{self.sector}-M{self.mode}C{self.band:02d}_G{self.satellite}_"
        )

    def url(self, token=None):
        query = {
            "list-type": "2",
            "prefix": self.prefix(),
            "max-keys": min(self.page_size, self.limit),
        }
        if token is not None:
            if not isinstance(token, str) or len(token) > 8192 or "\r" in token or "\n" in token:
                raise ValueError("Invalid GOES continuation token")
            query["continuation-token"] = token
        return self.base + "?" + urlencode(query)


@dataclass(frozen=True)
class GoesGlmQuery:
    satellite: int
    hour: str
    limit: int = 20
    page_size: int = 20
    max_pages: int = 10
    product: str = "GLM-L2-LCFA"

    def validate(self):
        if self.product != "GLM-L2-LCFA":
            raise ValueError("Unsupported GLM product")
        return GoesQuery(
            self.satellite, self.hour, "F", 1, 6, self.limit, self.page_size, self.max_pages
        ).validate()

    @property
    def base(self):
        return f"https://noaa-goes{self.satellite}.s3.amazonaws.com/"

    def prefix(self):
        time = self.validate()
        return f"GLM-L2-LCFA/{time.year}/{time.timetuple().tm_yday:03d}/{time.hour:02d}/OR_GLM-L2-LCFA_G{self.satellite}_"

    def url(self, token=None):
        return GoesQuery.url(self, token)


def fetch_goes(url):
    request = Request(
        url,
        headers={
            "User-Agent": "TerraMind/0.5 public NOAA catalog discovery",
            "Accept": "application/xml",
            "Accept-Encoding": "identity",
        },
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=30) as response:
            if response.status != 200 or response.geturl() != url:
                raise ValueError("Unexpected public bucket response")
            if response.headers.get("Content-Encoding", "identity") != "identity":
                raise ValueError("Unexpected catalog encoding")
            body = response.read(MAX_CATALOG_BYTES + 1)
            if not body or len(body) > MAX_CATALOG_BYTES:
                raise ValueError("GOES catalog page exceeds bounds")
            return body, {k.lower(): v for k, v in response.headers.items()}
    except HTTPError as exc:
        raise ValueError(f"GOES catalog HTTP {exc.code}; respect provider limits") from exc


def parse_goes_page(raw, query):
    if (
        not raw
        or len(raw) > MAX_CATALOG_BYTES
        or b"<!DOCTYPE" in raw.upper()
        or b"<!ENTITY" in raw.upper()
    ):
        raise ValueError("Invalid bounded GOES catalog XML")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError("Invalid GOES catalog XML") from exc
    if root.tag != "{" + S3_NS["s"] + "}ListBucketResult":
        raise ValueError("Unexpected GOES S3 response")
    prefix = query.prefix()
    if root.findtext("s:Name", namespaces=S3_NS) != f"noaa-goes{query.satellite}":
        raise ValueError("GOES catalog bucket name mismatch")
    if root.findtext("s:Prefix", namespaces=S3_NS) != prefix:
        raise ValueError("Returned bucket prefix does not match requested observations")
    records = []
    for entry in root.findall("s:Contents", S3_NS):
        key = entry.findtext("s:Key", namespaces=S3_NS)
        size = entry.findtext("s:Size", namespaces=S3_NS)
        etag = entry.findtext("s:ETag", namespaces=S3_NS)
        if (
            not key
            or not key.startswith(prefix)
            or not re.fullmatch(r"s\d{14}_e\d{14}_c\d{14}\.nc", key[len(prefix) :])
        ):
            raise ValueError("Unexpected object key in GOES catalog")
        if size is None or not size.isdecimal() or not 1 <= int(size) <= 2**63 - 1:
            raise ValueError("Invalid GOES catalog object size")
        records.append(
            {
                "provider": "NOAA-GOES",
                "id": key,
                "name": key.rsplit("/", 1)[-1],
                "revision": etag,
                "size_reported": int(size),
                "satellite": query.satellite,
                **(
                    {"product": query.product}
                    if isinstance(query, GoesGlmQuery)
                    else {"sector": query.sector, "band": query.band}
                ),
                "access": "public_bucket",
                "download_candidates": [query.base + quote(key, safe="/")],
            }
        )
    truncated = root.findtext("s:IsTruncated", namespaces=S3_NS)
    if truncated not in ("true", "false"):
        raise ValueError("Missing S3 pagination state")
    token = root.findtext("s:NextContinuationToken", namespaces=S3_NS)
    if truncated == "true" and not token:
        raise ValueError("Missing S3 continuation token")
    return records, token if truncated == "true" else None


def merge_goes_records(records, index, limit):
    for row in records:
        existing = index.get(row["id"])
        if existing is not None and existing != row:
            raise ValueError("GOES object changed during catalog traversal")
        if existing is None and len(index) < limit:
            index[row["id"]] = row


def discover_goes(vault, query, fetch=fetch_goes):
    query.validate()
    pages = []
    index = {}
    seen = set()
    token = None
    stop = "page_limit"
    for _ in range(query.max_pages):
        if token in seen:
            raise ValueError("GOES catalog pagination loop")
        seen.add(token)
        url = query.url(token)
        start = utc()
        raw, headers = fetch(url)
        records, next_token = parse_goes_page(raw, query)
        pages.append(
            page_manifest(vault, "NOAA-GOES", url, raw, headers, start, format="catalog-xml")
        )
        merge_goes_records(records, index, query.limit)
        if len(index) >= query.limit:
            stop = "record_limit"
            break
        if next_token is None:
            stop = "provider_page_end"
            break
        token = next_token
    payload = canonical(list(index.values()))
    return vault.publish_manifest(
        {
            "schema": "terramind.catalog.v1",
            "provider": "goes",
            "query": asdict(query),
            "pages": pages,
            "index": {"sha256": vault.put(payload), "count": len(index)},
            "stop_reason": stop,
            "catalog_only": True,
        }
    )


def replay_goes_catalog(vault, manifest):
    query = (GoesGlmQuery if "product" in manifest["query"] else GoesQuery)(**manifest["query"])
    query.validate()
    index = {}
    for ref in manifest["pages"]:
        page = vault.manifest(ref)
        records, _ = parse_goes_page(vault.get(page["sha256"]), query)
        merge_goes_records(records, index, query.limit)
    payload = canonical(list(index.values()))
    if payload != vault.get(manifest["index"]["sha256"]):
        raise IntegrityError("GOES catalog replay differs")
    return payload


def scientific_dependencies():
    try:
        import numpy as np
        import netCDF4
    except ImportError as exc:
        raise ValueError(
            "Satellite decoding requires the optional requirements-satellite.txt dependencies"
        ) from exc
    return np, netCDF4


def metadata_value(value, np):
    if isinstance(value, np.ndarray):
        return metadata_value(value.tolist(), np)
    if isinstance(value, np.generic):
        return metadata_value(value.item(), np)
    if isinstance(value, (tuple, list)):
        return [metadata_value(v, np) for v in value]
    if isinstance(value, bytes):
        return value.decode("utf-8")
    if isinstance(value, float) and not np.isfinite(value):
        return {"nonfinite": str(value)}
    if value is None or isinstance(value, (str, float, int, bool)):
        return value
    raise ValueError("Unsupported native metadata value")


def attributes(var, np):
    return {k: metadata_value(var.getncattr(k), np) for k in sorted(var.ncattrs())}


def put_array(vault, array, np):
    arr = np.asarray(array)
    if arr.dtype.kind not in "iuf" or arr.dtype.itemsize not in (1, 2, 4, 8):
        raise ValueError("Unsupported packed or calibrated numeric array")
    # Explicit byte order, layout, dtype and shape for independent online/offline replay.
    arr = np.ascontiguousarray(arr.astype(arr.dtype.newbyteorder("<"), copy=False))
    data = arr.tobytes(order="C")
    return {
        "sha256": vault.put(data),
        "dtype": arr.dtype.str,
        "shape": list(arr.shape),
        "byte_size": len(data),
        "order": "C",
    }


def load_array(vault, descriptor, np):
    size = vault.verify_blob(descriptor["sha256"])
    if size != descriptor["byte_size"]:
        raise IntegrityError("Array size differs from manifest")
    return np.frombuffer(
        vault.get(descriptor["sha256"]), dtype=np.dtype(descriptor["dtype"])
    ).reshape(descriptor["shape"])


def _decode(vault, acquisition):
    np, nc = scientific_dependencies()
    record = vault.verify(acquisition)
    if (
        record["schema"] != "terramind.acquisition.v1"
        or record["provider"] != "NOAA-GOES"
        or record["origin"] != "https"
        or record["byte_size"] > MAX_RASTER_INPUT
    ):
        raise ValueError("Expected bounded public NOAA GOES native acquisition")
    url = urlsplit(record["source_uri"])
    key = url.path.lstrip("/")
    if (
        url.scheme != "https"
        or url.netloc not in {f"noaa-goes{i}.s3.amazonaws.com" for i in (16, 17, 18, 19)}
        or url.query
        or url.fragment
        or not key.startswith("ABI-L1b-Rad")
        or not key.endswith(".nc")
    ):
        raise ValueError("Unverified source is not accepted by this native decoder")
    version = record["dataset_version"]
    if version.startswith('"') and version.endswith('"') and version != record["etag"]:
        raise IntegrityError("Product changed between catalog listing and acquisition")
    path = vault._path("objects", record["sha256"])
    arrays = {}
    with nc.Dataset(str(path), "r") as dataset:
        globals_ = attributes(dataset, np)
        if (
            globals_.get("title") != "ABI L1b Radiances"
            or globals_.get("dataset_name") != key.rsplit("/", 1)[-1]
        ):
            raise ValueError("GOES file metadata does not match catalog product")
        platform = globals_.get("platform_ID")
        expected_platform = "G" + url.netloc.removeprefix("noaa-goes").split(".")[0]
        if platform != expected_platform:
            raise ValueError("GOES platform does not match provider bucket")
        start, end = globals_.get("time_coverage_start"), globals_.get("time_coverage_end")
        start_time = parse_time(start)
        end_time = parse_time(end)
        if end_time <= start_time:
            raise ValueError("Invalid native observation interval")
        required = ("Rad", "DQF", "x", "y", "band_id", "goes_imager_projection")
        if not all(name in dataset.variables for name in required):
            raise ValueError("Missing GOES native variables")
        rad, dqf, x, y = [dataset.variables[name] for name in ("Rad", "DQF", "x", "y")]
        if (
            rad.dimensions != ("y", "x")
            or dqf.dimensions != rad.dimensions
            or rad.shape != dqf.shape
            or len(rad.shape) != 2
            or rad.shape[0] * rad.shape[1] > MAX_PIXELS
            or not all(d > 0 for d in rad.shape)
            or x.shape != (rad.shape[1],)
            or y.shape != (rad.shape[0],)
        ):
            raise ValueError("Unsupported or excessive native grid")
        projection = attributes(dataset.variables["goes_imager_projection"], np)
        if projection.get("grid_mapping_name") != "geostationary":
            raise ValueError("Unsupported native projection")
        rad_attrs = attributes(rad, np)
        dqf_attrs = attributes(dqf, np)
        unit = rad_attrs.get("units")
        if not isinstance(unit, str) or not unit or x.units != "rad" or y.units != "rad":
            raise ValueError("Native units missing or unexpected")
        # Exact packed arrays first; calibrate with the library's documented
        # mask/scale, unsigned and valid-range support, never by guessing.
        variable_metadata = {}
        dataset.set_auto_maskandscale(False)
        for name in ("Rad", "DQF", "x", "y"):
            var = dataset.variables[name]
            variable_metadata[name] = attributes(var, np)
            arrays[name] = put_array(vault, var[:], np)
        band_values = np.asarray(dataset.variables["band_id"][:]).reshape(-1)
        if band_values.size != 1:
            raise ValueError("Expected single ABI band")
        band = int(band_values[0])
        if not 1 <= band <= 16 or not re.search(rf"C{band:02d}_G", key):
            raise ValueError("Native ABI band mismatch")
        scalar_metadata = {}
        for name in (
            "t",
            "time_bounds",
            "band_id",
            "band_wavelength",
            "esun",
            "kappa0",
            "planck_fk1",
            "planck_fk2",
            "planck_bc1",
            "planck_bc2",
            "valid_pixel_count",
            "algorithm_product_version_container",
            "processing_parm_version_container",
        ):
            if name in dataset.variables:
                var = dataset.variables[name]
                if var.size <= 16:
                    scalar_metadata[name] = {
                        "values": metadata_value(np.asarray(var[:]), np),
                        "attrs": attributes(var, np),
                    }
        dataset.set_auto_maskandscale(True)
        physical = np.ma.asarray(rad[:], dtype=np.float64)
        quality = np.ma.asarray(dqf[:])
        flags = dqf_attrs.get("flag_meanings", "").split()
        values = dqf_attrs.get("flag_values")
        if (
            not isinstance(values, list)
            or len(values) != len(flags)
            or "good_pixel_qf" not in flags
        ):
            raise ValueError("Missing provider quality flag definitions")
        good_code = values[flags.index("good_pixel_qf")]
        usable = (
            ~np.ma.getmaskarray(physical)
            & ~np.ma.getmaskarray(quality)
            & np.isfinite(physical.data)
            & (quality.data == good_code)
        )
        physical_values = np.where(usable, physical.data, 0.0).astype("<f8")
        xx = np.ma.asarray(x[:], dtype=np.float64)
        yy = np.ma.asarray(y[:], dtype=np.float64)
        if (
            np.ma.getmaskarray(xx).any()
            or np.ma.getmaskarray(yy).any()
            or not np.isfinite(xx.data).all()
            or not np.isfinite(yy.data).all()
            or not (np.all(np.diff(xx.data) > 0) or np.all(np.diff(xx.data) < 0))
            or not (np.all(np.diff(yy.data) > 0) or np.all(np.diff(yy.data) < 0))
        ):
            raise ValueError("Invalid native coordinate axes")
        arrays["radiance"] = put_array(vault, physical_values, np)
        arrays["usable"] = put_array(vault, usable.astype("u1"), np)
        arrays["x_radians"] = put_array(vault, xx.data.astype("<f8"), np)
        arrays["y_radians"] = put_array(vault, yy.data.astype("<f8"), np)
    grid = {
        "platform": platform,
        "band": band,
        "unit": unit,
        "projection": projection,
        "x": arrays["x_radians"]["sha256"],
        "y": arrays["y_radians"]["sha256"],
        "shape": arrays["radiance"]["shape"],
    }
    manifest = {
        "schema": "terramind.raster.v1",
        "decoder": GOES_DECODER,
        "software": {"numpy": np.__version__, "netCDF4": nc.__version__},
        "source_acquisition": acquisition,
        "source_kind": "calibrated ABI Level 1b radiance",
        "start": start,
        "end": end,
        "native_metadata": globals_,
        "variables": variable_metadata,
        "calibration": scalar_metadata,
        "grid": grid,
        "grid_identity": digest(canonical(grid)),
        "arrays": arrays,
        "usable_pixels": int(usable.sum()),
        "total_pixels": int(usable.size),
        "quality_policy": "Only provider good_pixel_qf with unmasked finite calibrated radiance; raw flags retained. Derived unusable values are placeholders masked by usable.",
    }
    return vault.publish_manifest(manifest)


def parse_time(value):
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("Native UTC timestamp required")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def decode_goes(vault, acquisition):
    return _decode(vault, acquisition)


def replay_raster(vault, address):
    manifest = vault.verify(address)
    if manifest["schema"] != "terramind.raster.v1" or manifest["decoder"] != GOES_DECODER:
        raise ValueError("Unsupported native raster manifest")
    reproduced = decode_goes(vault, manifest["source_acquisition"])
    if reproduced != address:
        raise IntegrityError("Raster replay changed its address; check decoder/library version")
    return address
