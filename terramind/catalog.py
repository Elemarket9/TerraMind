"""Bounded source catalog discovery; bulk science bytes still flow through C++.

NASA CMR and CDSE are public metadata APIs. Archived response pages are evidence,
not observations or a guarantee of download entitlement.
"""

import json
import re
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .vault import IntegrityError, Vault, canonical

NASA = "https://cmr.earthdata.nasa.gov/search/granules.json"
CDSE = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products"
CATALOG_BYTE_LIMIT = 8 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def same_catalog_url(url, endpoint):
    value, allowed = urlsplit(url), urlsplit(endpoint)
    return (
        value.scheme == "https"
        and value.netloc == allowed.netloc
        and value.path == allowed.path
        and not value.fragment
    )


def public_candidate(url):
    try:
        p = urlsplit(url)
        return (
            p.scheme == "https"
            and bool(p.hostname)
            and p.username is None
            and p.password is None
            and not p.fragment
            and not p.query
        )
    except (ValueError, TypeError):
        return False


@dataclass(frozen=True)
class CatalogQuery:
    provider: str
    collection: str
    start: str
    end: str
    bbox: tuple[str, str, str, str] | None = None
    limit: int = 50
    page_size: int = 20
    max_pages: int = 10
    version: str | None = None

    def validate(self):
        if self.provider not in ("nasa", "copernicus"):
            raise ValueError("Choose nasa or copernicus")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", self.collection):
            raise ValueError("Invalid collection")
        if self.version and not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", self.version):
            raise ValueError("Invalid version")
        if self.provider == "copernicus" and self.version is not None:
            raise ValueError("CDSE discovery uses collection and dates, not CMR version")
        start, end = [datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ") for v in (self.start, self.end)]
        if start >= end:
            raise ValueError("Catalog start must be earlier than end")
        if (
            not 1 <= self.limit <= 1000
            or not 1 <= self.page_size <= 100
            or not 1 <= self.max_pages <= 100
        ):
            raise ValueError("Invalid bounded catalog page/record limits")
        if self.bbox is not None:
            if len(self.bbox) != 4:
                raise ValueError("Bounding box requires west,south,east,north")
            if not all(re.fullmatch(r"-?\d{1,3}(?:\.\d{1,8})?", x) for x in self.bbox):
                raise ValueError("Coordinates must be bounded decimal strings")
            try:
                west, south, east, north = map(Decimal, self.bbox)
                if not all(x.is_finite() for x in (west, south, east, north)):
                    raise ValueError("Nonfinite coordinates")
                if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
                    raise ValueError("Invalid bounds; split an antimeridian query into two windows")
            except InvalidOperation as exc:
                raise ValueError("Invalid bounding-box coordinates") from exc

    def endpoint(self):
        self.validate()
        page_size = min(self.limit, self.page_size)
        if self.provider == "nasa":
            params = {
                "short_name": self.collection,
                "temporal": self.start + "," + self.end,
                "page_size": page_size,
            }
            if self.version is not None:
                params["version"] = self.version
            if self.bbox is not None:
                params["bounding_box"] = ",".join(self.bbox)
            return NASA + "?" + urlencode(params)
        clauses = [
            f"Collection/Name eq '{self.collection}'",
            f"ContentDate/Start ge {self.start}",
            f"ContentDate/Start lt {self.end}",
        ]
        if self.bbox is not None:
            w, s, e, n = (format(Decimal(x), "f") for x in self.bbox)
            polygon = f"{w} {s},{e} {s},{e} {n},{w} {n},{w} {s}"
            clauses.append(f"OData.CSC.Intersects(area=geography'SRID=4326;POLYGON(({polygon}))')")
        return (
            CDSE
            + "?"
            + urlencode(
                {
                    "$filter": " and ".join(clauses),
                    "$top": page_size,
                    "$orderby": "ContentDate/Start asc",
                }
            )
        )


def fetch_page(url, headers):
    req = Request(
        url,
        headers={
            "User-Agent": "TerraMind/0.4 bounded catalog discovery",
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            **headers,
        },
    )
    try:
        with build_opener(NoRedirect()).open(req, timeout=30) as response:
            if response.status != 200 or response.geturl() != url:
                raise ValueError("Catalog response changed origin or was not HTTP 200")
            if response.headers.get("Content-Encoding", "identity") != "identity":
                raise ValueError("Unexpected catalog content encoding")
            content_type = response.headers.get_content_type()
            if "json" not in content_type:
                raise ValueError("Catalog did not return JSON")
            body = response.read(CATALOG_BYTE_LIMIT + 1)
            if not body or len(body) > CATALOG_BYTE_LIMIT:
                raise ValueError("Catalog page exceeds the bounded metadata budget")
            return body, {key.lower(): value for key, value in response.headers.items()}
    except HTTPError as exc:
        raise ValueError(
            f"Catalog HTTP {exc.code}; respect provider Retry-After {exc.headers.get('Retry-After', 'unspecified')}"
        ) from exc


def page_manifest(vault, provider, url, body, headers, started, format="catalog-json"):
    return vault.publish_manifest(
        {
            "schema": "terramind.acquisition.v1",
            "acquisition_id": uuid.uuid4().hex,
            "started_at": started,
            "acquired_at": utc(),
            "origin": "https",
            "metadata_origin": "operator_supplied",
            "source_uri": url,
            "provider": provider,
            "dataset_version": "unknown",
            "format": format,
            "rights": "source-terms-review-required",
            "processing_level": "catalog-metadata",
            "content_type": headers.get("content-type", ""),
            "etag": headers.get("etag", ""),
            "last_modified": headers.get("last-modified", ""),
            "expected_sha256": None,
            "byte_size": len(body),
            "sha256": vault.put(body),
            "catalog_response": {
                "cmr-search-after": headers.get("cmr-search-after"),
                "cmr-hits": headers.get("cmr-hits"),
            },
        }
    )


def parse_nasa(body):
    data = json.loads(body)
    if not isinstance(data, dict) or not isinstance(data.get("feed"), dict):
        raise ValueError("Malformed CMR response")
    entries = data["feed"].get("entry")
    if not isinstance(entries, list):
        raise ValueError("Malformed CMR granule page")
    results = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            raise ValueError("CMR granule lacks a stable concept ID")
        links = []
        for link in entry.get("links", []):
            if not isinstance(link, dict) or link.get("inherited") is True:
                continue
            href = link.get("href")
            if (
                isinstance(href, str)
                and isinstance(link.get("rel"), str)
                and link["rel"].endswith("/data#")
                and public_candidate(href)
            ):
                links.append(href)
        results.append(
            {
                "id": entry["id"],
                "name": entry.get("producer_granule_id") or entry.get("title"),
                "collection": entry.get("collection_concept_id"),
                "revision": entry.get("updated"),
                "start": entry.get("time_start"),
                "end": entry.get("time_end"),
                "spatial": {
                    "boxes": entry.get("boxes"),
                    "polygons": entry.get("polygons"),
                    "points": entry.get("points"),
                    "lines": entry.get("lines"),
                },
                "download_candidates": sorted(set(links)),
                "access": "not_verified",
                "provider": "NASA-CMR",
            }
        )
    return results


def parse_cdse(body):
    data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError("Malformed CDSE response")
    products = data.get("value")
    if not isinstance(products, list):
        raise ValueError("Malformed CDSE Products page")
    out = []
    for p in products:
        if not isinstance(p, dict) or not isinstance(p.get("Id"), str):
            raise ValueError("CDSE product lacks a stable ID")
        try:
            product_id = str(uuid.UUID(p["Id"]))
        except ValueError as exc:
            raise ValueError("Invalid CDSE product ID") from exc
        content = p.get("ContentDate")
        if content is None:
            content = {}
        elif not isinstance(content, dict):
            raise ValueError("Malformed CDSE product ContentDate")
        out.append(
            {
                "id": product_id,
                "name": p.get("Name"),
                "collection": None,
                "revision": p.get("ModificationDate"),
                "start": content.get("Start"),
                "end": content.get("End"),
                "spatial": p.get("GeoFootprint", p.get("Footprint")),
                "size_reported": p.get("ContentLength"),
                "online": p.get("Online"),
                "reported_checksums": p.get("Checksum"),
                "download_candidates": [
                    f"https://download.dataspace.copernicus.eu/odata/v1/Products({product_id})/$value"
                ],
                "access": "token_required",
                "provider": "Copernicus-CDSE",
            }
        )
    return out, data.get("@odata.nextLink")


def discover(vault: Vault, query: CatalogQuery, fetch=fetch_page):
    url = query.endpoint()
    entries = {}
    pages = []
    seen = set()
    cursor = None
    stop = "page_limit"
    for _ in range(query.max_pages):
        started = utc()
        page_key = (url, cursor)
        if page_key in seen:
            raise ValueError("Catalog pagination loop")
        seen.add(page_key)
        headers = {"CMR-Search-After": cursor} if cursor is not None else {}
        body, response_headers = fetch(url, headers)
        if not body or len(body) > CATALOG_BYTE_LIMIT:
            raise ValueError("Catalog page exceeds size bound")
        provider = "NASA-CMR" if query.provider == "nasa" else "Copernicus-CDSE"
        page = page_manifest(vault, provider, url, body, response_headers, started)
        pages.append(page)
        if query.provider == "nasa":
            records = parse_nasa(body)
            next_cursor = response_headers.get("cmr-search-after")
            if next_cursor is not None and (
                not isinstance(next_cursor, str)
                or len(next_cursor) > 8192
                or "\r" in next_cursor
                or "\n" in next_cursor
            ):
                raise ValueError("Invalid CMR next-page cursor")
            next_url = url
        else:
            records, next_url = parse_cdse(body)
            next_cursor = None
            if next_url and (not isinstance(next_url, str) or not same_catalog_url(next_url, CDSE)):
                raise ValueError("CDSE nextLink left the approved catalog endpoint")
        for record in records:
            previous = entries.get(record["id"])
            if previous is not None and previous != record:
                raise ValueError("Provider revised a product while paging; restart bounded query")
            if previous is None and len(entries) < query.limit:
                entries[record["id"]] = record
        if len(entries) >= query.limit:
            stop = "record_limit"
            break
        if (
            not records
            or (query.provider == "nasa" and not next_cursor)
            or (query.provider == "copernicus" and not next_url)
        ):
            stop = "provider_page_end"
            break
        url, cursor = next_url, next_cursor
    # Preserve every archived page, including provider-provided spatial/time metadata.
    index = canonical(list(entries.values()))
    if len(index) > 32 * 1024 * 1024:
        raise ValueError("Catalog index exceeds size bound")
    result = {
        "schema": "terramind.catalog.v1",
        "provider": query.provider,
        "query": asdict(query),
        "pages": pages,
        "index": {"sha256": vault.put(index), "count": len(entries)},
        "stop_reason": stop,
        "catalog_only": True,
    }
    return vault.publish_manifest(result)


def entries(vault, address):
    manifest = vault.verify(address)
    if manifest["schema"] != "terramind.catalog.v1":
        raise ValueError("Not a catalog manifest")
    value = json.loads(vault.get(manifest["index"]["sha256"]))
    if not isinstance(value, list) or len(value) != manifest["index"]["count"]:
        raise IntegrityError("Catalog index count mismatch")
    return value


def replay_catalog(vault, address):
    """Reconstruct the normalized index from archived native catalog pages only."""
    manifest = vault.verify(address)
    if manifest["schema"] != "terramind.catalog.v1":
        raise ValueError("Not a catalog manifest")
    if manifest["provider"] == "goes":
        from .goes import replay_goes_catalog

        replay_goes_catalog(vault, manifest)
        return address
    limit = manifest["query"]["limit"]
    q = CatalogQuery(**manifest["query"])
    q.validate()
    records = {}
    for ref in manifest["pages"]:
        page = vault.manifest(ref)
        raw = vault.get(page["sha256"])
        rows = parse_nasa(raw) if q.provider == "nasa" else parse_cdse(raw)[0]
        for record in rows:
            previous = records.get(record["id"])
            if previous is not None and previous != record:
                raise IntegrityError("Archived pages contain conflicting product revisions")
            if previous is None and len(records) < limit:
                records[record["id"]] = record
    payload = canonical(list(records.values()))
    if vault.get(manifest["index"]["sha256"]) != payload or manifest["index"]["count"] != len(
        records
    ):
        raise IntegrityError("Replayed catalog index differs from archived index")
    return address
