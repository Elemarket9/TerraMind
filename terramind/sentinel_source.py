"""Bounded Copernicus discovery and explicitly authorized product/member retrieval.

Catalogue metadata is not scientific measurement. Actual download bytes remain
separate acquisition objects; credentials never enter request URLs or the Vault.
"""

import hashlib
import os
import re
import shutil
import ssl
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urljoin, urlsplit
from urllib.request import Request, build_opener

from . import catalog
from .online_research import FetchError, retry_seconds
from .vault import SHA256, IntegrityError, Vault

PROVIDER = "Copernicus-CDSE"
COLLECTIONS = {
    "s1": ("SENTINEL-1", ()),
    "s2": ("SENTINEL-2", ()),
    "s3": ("SENTINEL-3", ()),
    "s5p": ("SENTINEL-5P", ()),
    "s6": ("SENTINEL-6", ()),
    "pod-s1": ("SENTINEL-1", ("AUX_POEORB", "AUX_RESORB", "AUX_MOEORB")),
    "pod-s2": ("SENTINEL-2", ("AUX_POEORB", "AUX_RESORB", "AUX_MOEORB")),
    "pod-s3": ("SENTINEL-3", ("AUX_POEORB", "AUX_RESORB", "AUX_MOEORB")),
    "pod-s6": ("SENTINEL-6", ("AX____POE__AX", "AX____ROE__AX", "AX____MOED_AX", "AUX_COMB")),
}
FAMILIES = {
    "s1": ("GRD", "RTC"),
    "s2": ("MSIL2A", "MSIL1C"),
    "s3": ("SL_2_WST", "SR_2_WAT", "OL_2_WFR"),
    "s5p": ("L2__NO2", "L2__O3", "L2__CO"),
    "s6": ("P4_2", "MW_2"),
}
DOWNLOAD = "https://download.dataspace.copernicus.eu/odata/v1/Products"
DOWNLOAD_HOSTS = {"download.dataspace.copernicus.eu", "zipper.dataspace.copernicus.eu"}
CATALOG_LIMIT = 2 * 1024 * 1024
MAX_DOWNLOAD = 128 * 1024 * 1024
NODE = re.compile(r"[A-Za-z0-9_.-]{1,240}")


@dataclass(frozen=True)
class Query:
    lane: str
    start: str
    end: str
    limit: int = 10
    family: str | None = None

    def url(self):
        if self.lane not in COLLECTIONS or type(self.limit) is not int or not 1 <= self.limit <= 50:
            raise ValueError("Unsupported Sentinel lane or page bound")
        a, b = [datetime.strptime(x, "%Y-%m-%dT%H:%M:%SZ") for x in (self.start, self.end)]
        if not timedelta(0) < b - a <= timedelta(days=31):
            raise ValueError("Select a bounded UTC interval of up to 31 days")
        collection, names = COLLECTIONS[self.lane]
        if self.family is not None:
            if self.family not in FAMILIES.get(self.lane, ()):
                raise ValueError("Unsupported mission product family")
            names = (self.family,)
        clauses = [
            f"Collection/Name eq '{collection}'",
            f"ContentDate/Start ge {self.start}",
            f"ContentDate/Start lt {self.end}",
        ]
        if names:
            clauses.append("(" + " or ".join(f"contains(Name,'{name}')" for name in names) + ")")
        return (
            catalog.CDSE
            + "?"
            + urlencode(
                {
                    "$filter": " and ".join(clauses),
                    "$top": self.limit,
                    "$orderby": "ContentDate/Start asc",
                }
            )
        )


def _approved(url, catalog_only):
    p = urlsplit(url)
    return (
        p.scheme == "https"
        and p.username is None
        and p.password is None
        and not p.fragment
        and p.port in (None, 443)
        and (
            p.hostname == "catalogue.dataspace.copernicus.eu" and p.path == "/odata/v1/Products"
            if catalog_only
            else p.hostname in DOWNLOAD_HOSTS
            and p.path.startswith("/odata/v1/Products(")
            and not p.query
        )
    )


def fetch(url, *, timeout, limit, token=None):
    """No off-origin redirects, no printed HTTP bodies or credentials."""
    metadata = token is None
    if not _approved(url, metadata) or not 1 <= timeout <= 300 or not 1 <= limit <= MAX_DOWNLOAD:
        raise ValueError("Invalid Sentinel request")
    if token is not None and (
        not token or len(token) > 16384 or any(ord(c) < 33 or ord(c) > 126 for c in token)
    ):
        raise ValueError("Invalid CDSE access token")
    headers = {
        "User-Agent": "TerraMind/0.2 scientific archive",
        "Accept": "application/json" if metadata else "*/*",
        "Accept-Encoding": "identity",
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    opener = build_opener(catalog.NoRedirect())
    started = time.monotonic()
    for _ in range(4):
        remaining = timeout - (time.monotonic() - started)
        if remaining <= 0:
            raise FetchError("deadline-exceeded", True)
        try:
            with opener.open(Request(url, headers=headers), timeout=remaining) as response:
                if response.status != 200 or response.geturl() != url:
                    raise FetchError("unexpected-response")
                kind = response.headers.get_content_type()
                if response.headers.get("Content-Encoding", "identity") != "identity":
                    raise FetchError("unsupported-content")
                if (
                    metadata
                    and "json" not in kind
                    or not metadata
                    and kind in ("text/html", "application/json")
                ):
                    raise FetchError("unsupported-content")
                advertised = response.headers.get("Content-Length")
                if advertised is not None and (
                    not advertised.isdecimal() or int(advertised) > limit
                ):
                    raise FetchError("response-size-limit")
                body = bytearray()
                while True:
                    if time.monotonic() - started > timeout:
                        raise FetchError("deadline-exceeded", True)
                    chunk = response.read1(min(65536, limit - len(body) + 1))
                    if not chunk:
                        break
                    body.extend(chunk)
                    if len(body) > limit:
                        raise FetchError("response-size-limit")
                if not body or advertised is not None and len(body) != int(advertised):
                    raise FetchError("incomplete-response", True)
                return bytes(body), {k.lower(): v for k, v in response.headers.items()}
        except HTTPError as exc:
            code = exc.code
            wait = retry_seconds(exc.headers.get("Retry-After"))
            location = exc.headers.get("Location")
            exc.close()
            if not metadata and code in (301, 302, 303, 307, 308) and location:
                dest = urljoin(url, location)
                # CDSE's documented zipper origin may redirect, but never transfer a
                # bearer token to any other URL or product/member path.
                if _approved(dest, False) and urlsplit(dest).path == urlsplit(url).path:
                    url = dest
                    continue
                raise FetchError("download-redirect-refused") from None
            raise FetchError(f"http-{code}", code in (408, 429, 500, 502, 503, 504), wait) from None
        except (URLError, OSError, HTTPException) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise FetchError("tls-verification-failed") from None
            raise FetchError("network-error", True) from None
    raise FetchError("download-redirect-limit")


def _records(raw, query):
    if len(raw) > CATALOG_LIMIT:
        raise IntegrityError("Sentinel catalogue page exceeds size limit")
    records, next_url = catalog.parse_cdse(raw)
    if len(records) > query.limit or len({r["id"] for r in records}) != len(records):
        raise IntegrityError("Catalogue exceeded requested record bound or duplicated products")
    names = (query.family,) if query.family is not None else COLLECTIONS[query.lane][1]
    low, high = (datetime.fromisoformat(v.replace("Z", "+00:00")) for v in (query.start, query.end))
    for record in records:
        try:
            start = datetime.fromisoformat(record["start"].replace("Z", "+00:00"))
            if not low <= start < high:
                raise IntegrityError("Catalogue product outside frozen date window")
        except (TypeError, AttributeError, ValueError) as exc:
            raise IntegrityError("Malformed catalogue product time") from exc
        if (
            not isinstance(record["name"], str)
            or not record["name"]
            .upper()
            .startswith(
                {
                    "SENTINEL-1": "S1",
                    "SENTINEL-2": "S2",
                    "SENTINEL-3": "S3",
                    "SENTINEL-5P": "S5P",
                    "SENTINEL-6": "S6",
                }[COLLECTIONS[query.lane][0]]
            )
            or names
            and not any(n in record["name"] for n in names)
        ):
            raise IntegrityError("Catalogue returned unexpected product name")
    return records, bool(next_url)


def search(vault: Vault, query: Query, *, timeout=25, fetcher=fetch):
    url = query.url()
    started = catalog.utc()
    raw, headers = fetcher(url, timeout=timeout, limit=CATALOG_LIMIT)
    records, more = _records(raw, query)
    ref = catalog.page_manifest(vault, PROVIDER, url, raw, headers, started)
    return {"page": ref, "count": len(records), "more": more, "catalog_only": True}


def replay(vault: Vault, query: Query, page):
    record = vault.verify(page)
    if (
        record["schema"] != "terramind.acquisition.v1"
        or record["provider"] != PROVIDER
        or record["source_uri"] != query.url()
        or record["processing_level"] != "catalog-metadata"
    ):
        raise IntegrityError("Catalogue acquisition does not match frozen query")
    rows, more = _records(vault.get(record["sha256"]), query)
    return {"page": page, "count": len(rows), "more": more, "catalog_only": True, "entries": rows}


def product_url(product, member):
    uid = str(uuid.UUID(product))
    if uid != product:
        raise ValueError("Product ID must be canonical UUID from the catalogue")
    url = f"{DOWNLOAD}({uid})"
    if member is not None:
        if (
            not isinstance(member, str)
            or not 1 <= len(member) <= 512
            or len(member.split("/")) > 16
        ):
            raise ValueError("Invalid bounded CDSE member path")
        for piece in member.split("/"):
            if not NODE.fullmatch(piece) or piece in (".", ".."):
                raise ValueError("Invalid explicit CDSE member path")
            url += "/Nodes(" + quote(piece, safe="") + ")"
    return url + "/$value"


def retrieve(
    vault,
    query,
    page,
    product,
    *,
    token,
    member=None,
    max_bytes=MAX_DOWNLOAD,
    timeout=120,
    expected_sha256=None,
    max_total_bytes=2 * 1024**3,
    fetcher=fetch,
):
    """Retrieve one explicitly selected product/member, never bulk-download by default."""
    if not token:
        raise ValueError("A CDSE account access token is needed for actual product downloads")
    if not 1 <= max_bytes <= MAX_DOWNLOAD:
        raise ValueError("Download exceeds bounded in-memory product cap; select a member")
    if expected_sha256 is not None and not SHA256.fullmatch(expected_sha256):
        raise ValueError("Invalid expected SHA-256")
    entries = replay(vault, query, page)["entries"]
    record = next((r for r in entries if r["id"] == product), None)
    if not record or record["online"] is not True:
        raise ValueError("Select an online product in this verified catalogue page")
    if not member and type(record["size_reported"]) is int and record["size_reported"] > max_bytes:
        raise ValueError("Catalogue reports product exceeds byte cap; select a member")
    if not isinstance(max_total_bytes, int) or max_total_bytes < max_bytes:
        raise ValueError("Invalid total archive capacity")
    used = sum(
        (Path(directory) / name).stat().st_size
        for directory, _, names in os.walk(vault.root, followlinks=False)
        for name in names
        if not (Path(directory) / name).is_symlink()
    )
    if used + max_bytes > max_total_bytes or shutil.disk_usage(vault.root).free < max_bytes * 2:
        raise ValueError("Sentinel archive capacity exhausted; preserve prior data")
    url = product_url(product, member)
    started = catalog.utc()
    raw, headers = fetcher(url, timeout=timeout, limit=max_bytes, token=token)
    if not 0 < len(raw) <= max_bytes:
        raise IntegrityError("Download size outside requested bound")
    sha = hashlib.sha256(raw).hexdigest()
    if expected_sha256 and sha != expected_sha256:
        raise IntegrityError("Download failed operator-supplied checksum")
    if raw.startswith(b"PK\x03\x04"):
        fmt = "sentinel-product-zip"
    elif raw.startswith((b"CDF", b"\x89HDF\r\n\x1a\n")):
        fmt = "sentinel-netcdf"
    elif raw.startswith((b"#dP", b"#dV")):
        fmt = "sentinel-pod-sp3"
    elif raw.startswith(b"\x1f\x8b") and (member or record["name"]).lower().endswith(".sp3.gz"):
        fmt = "sentinel-pod-sp3-gzip"
    elif raw.lstrip().startswith(b"<?xml") or raw.lstrip().startswith(b"<Earth_Explorer_File"):
        fmt = "sentinel-pod-xml"
    elif raw.startswith((b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+", b"\x00\x00\x00\x0cjP  ")):
        fmt = "sentinel-raster"
    else:
        raise IntegrityError(
            "Unsupported Sentinel product byte signature; not a verified decoder input"
        )
    return vault.publish_bounded_acquisition(
        raw,
        {
            "schema": "terramind.acquisition.v1",
            "acquisition_id": uuid.uuid4().hex,
            "origin": "https",
            "metadata_origin": "operator_supplied",
            "provider": PROVIDER,
            "source_uri": url,
            "dataset_version": str(record["revision"] or "unknown"),
            "format": fmt,
            "rights": "source-terms-review-required",
            "processing_level": "provider-product-member" if member else "provider-product",
            "started_at": started,
            "acquired_at": catalog.utc(),
            "content_type": headers.get("content-type", ""),
            "etag": headers.get("etag", ""),
            "last_modified": headers.get("last-modified", ""),
            "expected_sha256": expected_sha256,
            "byte_size": len(raw),
            "sha256": sha,
            "sentinel_catalog_page": page,
            "sentinel_product_id": product,
            "sentinel_member": member,
            "sentinel_query": asdict(query),
        },
        max_total_bytes,
    )


def verify_product_link(vault, manifest):
    try:
        query = Query(**manifest["sentinel_query"])
        product = manifest["sentinel_product_id"]
        member = manifest["sentinel_member"]
        if manifest["provider"] != PROVIDER or manifest["source_uri"] != product_url(
            product, member
        ):
            raise IntegrityError("Sentinel product source mismatch")
        page = manifest["sentinel_catalog_page"]
        source = vault.manifest(page)
        # Do not recursively follow arbitrarily chained acquisition manifests.
        if (
            "sentinel_catalog_page" in source
            or source.get("processing_level") != "catalog-metadata"
        ):
            raise IntegrityError("Invalid Sentinel catalogue dependency")
        rows = replay(vault, query, page)["entries"]
        if not any(r["id"] == product and r["online"] is True for r in rows):
            raise IntegrityError("Product is not present in its archived catalogue")
    except (KeyError, TypeError, ValueError) as exc:
        raise IntegrityError("Invalid Sentinel product provenance") from exc
