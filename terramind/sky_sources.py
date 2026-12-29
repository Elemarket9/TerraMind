"""Bounded public archive acquisition for EAGLE EYE sky surveys."""

import json
import re
import ssl
import time
import uuid
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPSHandler, Request, build_opener

from .catalog import NoRedirect, utc
from .invention import exact_int, require
from .online_research import FetchError, retry_seconds

TAP = "https://exoplanetarchive.ipac.caltech.edu/TAP/sync"
MAST = "https://mast.stsci.edu/api/v0/invoke"
DOWNLOAD = "https://mast.stsci.edu/api/v0.1/Download/file"
KEPLER = "https://archive.stsci.edu/pub/kepler/lightcurves/"
TESS_FILE = re.compile(r"tess[0-9]{13}-s([0-9]{4})-([0-9]{16})-[0-9]{4}-s_lc\.fits")
META_LIMIT = 2 * 1024**2
FITS_LIMIT = 16 * 1024**2


def target_url(cursor):
    require(exact_int(cursor, 0, 999999999), "Invalid stellar catalog cursor")
    return (
        TAP
        + "?"
        + urlencode(
            {
                "query": f"select top 1 kepid from keplerstellar where kepid>{cursor} order by kepid",
                "format": "json",
            }
        )
    )


def kepler_dir(target):
    require(exact_int(target, 1, 999999999), "Invalid Kepler target")
    ident = f"{target:09d}"
    return KEPLER + ident[:4] + "/" + ident + "/"


def mast_url(service, params, size=100):
    return (
        MAST
        + "?"
        + urlencode(
            {
                "request": json.dumps(
                    {
                        "service": service,
                        "params": params,
                        "format": "json",
                        "pagesize": size,
                        "page": 1,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                )
            }
        )
    )


def crossmatch_url(target):
    kepler_dir(target)
    return mast_url(
        "Mast.Catalogs.Filtered.Tic",
        {
            "columns": "ID,KIC",
            "filters": [{"paramName": "KIC", "values": [str(target)]}],
        },
        10,
    )


def observations_url(tic):
    require(exact_int(tic, 1, 2**50 - 1), "Invalid TIC target")
    return mast_url(
        "Mast.Caom.Filtered",
        {
            "columns": "obsid,dataURL,target_name,obs_collection",
            "filters": [
                {"paramName": key, "values": [val]}
                for key, val in (
                    ("target_name", str(tic)),
                    ("obs_collection", "TESS"),
                    ("dataproduct_type", "timeseries"),
                    ("provenance_name", "SPOC"),
                )
            ],
        },
    )


def products_url(obsid):
    require(exact_int(obsid, 1, 2**63 - 1), "Invalid MAST observation")
    return mast_url("Mast.Caom.Products", {"obsid": str(obsid)}, 100)


def tess_url(filename, tic):
    m = TESS_FILE.fullmatch(filename)
    require(m and int(m[2]) == tic, "Invalid TESS light curve filename/target")
    return DOWNLOAD + "?" + urlencode({"uri": "mast:TESS/product/" + filename})


def _parse_json(raw):
    def unique(items):
        result = {}
        for key, val in items:
            require(key not in result, "Duplicate archive JSON key")
            result[key] = val
        return result

    try:
        return json.loads(raw, object_pairs_hook=unique)
    except (ValueError, RecursionError) as exc:
        raise FetchError("malformed-catalog") from exc


def next_target(raw, cursor):
    rows = _parse_json(raw)
    require(isinstance(rows, list) and len(rows) <= 1, "Unexpected target page")
    if not rows:
        return None
    require(
        isinstance(rows[0], dict)
        and set(rows[0]) == {"kepid"}
        and exact_int(rows[0]["kepid"], cursor + 1, 999999999),
        "Invalid target catalog row",
    )
    return rows[0]["kepid"]


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.extend(v for k, v in attrs if k == "href" and isinstance(v, str))


def archive_prefixes(raw):
    parser = _Links()
    parser.feed(raw.decode("utf-8", errors="strict"))
    prefixes = sorted({int(v[:-1]) for v in parser.links if re.fullmatch(r"[0-9]{4}/", v)})
    require(prefixes and len(prefixes) <= 10000, "Invalid Kepler archive prefix listing")
    return prefixes


def archive_prefix_url(prefix):
    require(exact_int(prefix, 0, 9999), "Invalid Kepler archive prefix")
    return f"{KEPLER}{prefix:04d}/"


def archive_targets(raw, prefix):
    archive_prefix_url(prefix)
    parser = _Links()
    parser.feed(raw.decode("utf-8", errors="strict"))
    names = sorted(
        {int(v[:-1]) for v in parser.links if re.fullmatch(rf"{prefix:04d}[0-9]{{5}}/", v)}
    )
    require(names and len(names) <= 100000, "Invalid Kepler archive target listing")
    return names


def kepler_files(raw, target):
    ident = f"{target:09d}"
    parser = _Links()
    parser.feed(raw.decode("utf-8", errors="strict"))
    names = sorted(
        {v for v in parser.links if re.fullmatch(rf"kplr{ident}-[0-9]{{13}}_llc\.fits", v)}
    )
    require(len(names) <= 20, "Unexpected Kepler archive count")
    return [kepler_dir(target) + name for name in names]


def mast_rows(raw, cap):
    obj = _parse_json(raw)
    require(isinstance(obj, dict), "Invalid MAST response")
    if obj.get("status") in ("EXECUTING", "QUEUED"):
        raise FetchError("mast-pending", True, 30)
    require(
        obj.get("status") == "COMPLETE"
        and isinstance(obj.get("data"), list)
        and len(obj["data"]) < cap
        and all(isinstance(r, dict) for r in obj["data"]),
        "Incomplete or oversized MAST response",
    )
    paging = obj.get("paging")
    if paging is not None:
        require(
            isinstance(paging, dict) and paging.get("pagesFiltered") in (None, 0, 1),
            "MAST response is paginated",
        )
    return obj["data"]


def _id(v, limit):
    if isinstance(v, str) and re.fullmatch(r"[0-9]{1,19}", v):
        v = int(v)
    return v if exact_int(v, 1, limit) else None


def crossmatch(raw, target):
    rows = mast_rows(raw, 10)
    require(
        all(_id(r.get("KIC"), 999999999) == target and _id(r.get("ID"), 2**50 - 1) for r in rows),
        "Invalid TIC crossmatch",
    )
    ids = {_id(r["ID"], 2**50 - 1) for r in rows}
    return next(iter(ids)) if len(ids) == 1 else None


def tess_products(rows, tic):
    names = set()
    for row in rows:
        for key in ("dataURL", "dataURI"):
            uri = row.get(key)
            if isinstance(uri, str) and uri.startswith("mast:TESS/product/"):
                name = uri.removeprefix("mast:TESS/product/")
                m = TESS_FILE.fullmatch(name)
                if m and int(m[2]) == tic:
                    names.add(name)
    return sorted(names, key=lambda name: (int(TESS_FILE.fullmatch(name)[1]), name))


def observation_ids(rows, tic):
    return sorted(
        {
            _id(r.get("obsid"), 2**63 - 1)
            for r in rows
            if _id(r.get("obsid"), 2**63 - 1)
            and r.get("obs_collection") == "TESS"
            and str(r.get("target_name")) == str(tic)
        }
    )


def fetch(url, timeout, limit):
    # Only callers that construct the exact supported URLs pass here.
    parsed = urlsplit(url)
    require(
        parsed.scheme == "https"
        and parsed.netloc
        in (
            "archive.stsci.edu",
            "mast.stsci.edu",
            "exoplanetarchive.ipac.caltech.edu",
            "stpubdata.s3.amazonaws.com",
        )
        and not parsed.fragment,
        "Unapproved sky provider",
    )
    request = Request(
        url,
        headers={
            "User-Agent": "TerraMind/1.0 (scientific archive research)",
            "Accept-Encoding": "identity",
        },
    )
    started = time.monotonic()
    try:
        with build_opener(NoRedirect(), HTTPSHandler(context=ssl.create_default_context())).open(
            request, timeout=timeout
        ) as response:
            if (
                response.status != 200
                or response.geturl() != url
                or response.headers.get("Content-Encoding", "identity") != "identity"
            ):
                raise FetchError("unexpected-sky-response")
            advertised = response.headers.get("Content-Length")
            if advertised and (not advertised.isdecimal() or int(advertised) > limit):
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
            if not body or advertised and int(advertised) != len(body):
                raise FetchError("empty-or-truncated-response", True)
            return bytes(body), {k.lower(): v for k, v in response.headers.items()}
    except HTTPError as exc:
        raise FetchError(
            f"http-{exc.code}",
            exc.code == 429 or exc.code >= 500,
            retry_seconds(exc.headers.get("Retry-After")),
        ) from exc
    except TimeoutError as exc:
        raise FetchError("sky-request-timeout", True, 60) from exc
    except (URLError, OSError) as exc:
        code = (
            "sky-request-timeout"
            if isinstance(getattr(exc, "reason", None), TimeoutError)
            else "sky-network-error"
        )
        raise FetchError(code, True, 60) from exc


def archive(vault, url, provider, limit=META_LIMIT, timeout=20, fetcher=fetch):
    from . import online_research as online

    host = urlsplit(url).netloc
    with online._run_state(vault) as db:
        delay = online._cooldown(db, "sky:" + host)
        if delay > 5:
            raise FetchError("provider-cooldown", True, int(delay) + 1)
        if delay:
            time.sleep(delay)
        online._pace(db, "sky:" + host, 2)
        started = utc()
        try:
            raw, headers = fetcher(url, timeout, limit)
        except FetchError as exc:
            if exc.retryable:
                online._pace(db, "sky:" + host, max(2, exc.retry_after))
            raise
        require(isinstance(raw, bytes) and 0 < len(raw) <= limit, "Invalid sky source byte count")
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
                "dataset_version": headers.get("etag", "public-archive"),
                "format": "FITS" if limit == FITS_LIMIT else "catalog",
                "rights": "Public archive; retain provider citation and terms",
                "processing_level": "provider-product",
                "content_type": headers.get("content-type", ""),
                "etag": headers.get("etag", ""),
                "last_modified": headers.get("last-modified", ""),
                "expected_sha256": None,
                "byte_size": len(raw),
                "sha256": vault.put(raw),
            }
        )


def source(vault, ref, provider, url, limit):
    m = vault.verify(ref)
    require(
        m["schema"] == "terramind.acquisition.v1"
        and m["origin"] == "https"
        and m["provider"] == provider
        and m["source_uri"] == url
        and 0 < m["byte_size"] <= limit,
        "Sky archive provenance mismatch",
    )
    return vault.get(m["sha256"])


TILES = 36 * 18


def tile_url(tile):
    require(exact_int(tile, 0, TILES - 1), "Invalid sky tile")
    ra, dec = (tile % 36) * 10 + 5, (tile // 36) * 10 - 85
    return mast_url(
        "Mast.Caom.Filtered.Position",
        {
            "columns": "obsid,dataURL,target_name,obs_collection,s_ra,s_dec",
            "position": f"{ra}, {dec}, 8",
            "filters": [
                {"paramName": k, "values": [v]}
                for k, v in (
                    ("obs_collection", "TESS"),
                    ("dataproduct_type", "timeseries"),
                    ("provenance_name", "SPOC"),
                )
            ],
        },
        100,
    )


def tile_sample(raw, tile):
    # Explicitly sample page one: a truncated page never represents full tile coverage.
    from math import cos, radians, sin

    obj = _parse_json(raw)
    require(isinstance(obj, dict), "Invalid tile response")
    if obj.get("status") in ("EXECUTING", "QUEUED"):
        raise FetchError("mast-pending", True, 30)
    rows = obj.get("data")
    require(
        obj.get("status") == "COMPLETE"
        and isinstance(rows, list)
        and len(rows) <= 100
        and all(isinstance(r, dict) for r in rows),
        "Invalid bounded tile sample",
    )
    ra, dec = radians((tile % 36) * 10 + 5), radians((tile // 36) * 10 - 85)
    result = []
    for row in rows:
        tic = _id(row.get("target_name"), 2**50 - 1)
        x, y = row.get("s_ra"), row.get("s_dec")
        if (
            type(x) not in (float, int)
            or type(y) not in (float, int)
            or not 0 <= x < 360
            or not -90 <= y <= 90
            or not tic
            or row.get("obs_collection") != "TESS"
        ):
            continue
        x, y = radians(x), radians(y)
        if sin(dec) * sin(y) + cos(dec) * cos(y) * cos(x - ra) < cos(radians(8)):
            continue
        obsid = _id(row.get("obsid"), 2**63 - 1)
        if obsid:
            result.append((tic, obsid, row))
    return sorted(result, key=lambda x: (x[0], x[1]))
