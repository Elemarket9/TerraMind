"""Bounded online scientific discovery with immutable evidence and durable resume.

Only named public API endpoints and versioned domain topics are executable.
Fetched metadata is inert: no external links, code, abstracts or instructions
are automatically sent to other services or executed.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import json
import os
import re
import sqlite3
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, parse_qs
from urllib.request import Request, build_opener, HTTPSHandler
import uuid

from .catalog import NoRedirect, utc
from .invention import address, exact_int, keys, refs, require, text, timestamp
from .vault import canonical, IntegrityError

PLAN = "terramind.online-research-plan.v1"
STEP = "terramind.online-research-step.v1"
PROGRESS = "terramind.online-research-progress.v1"
PROGRESS_V2 = "terramind.online-research-progress.v2"
PROGRESS_SCHEMAS = (PROGRESS, PROGRESS_V2)
SCHEMAS = (PLAN, STEP, *PROGRESS_SCHEMAS)
CROSSREF = "https://api.crossref.org/works"
DATACITE = "https://api.datacite.org/dois"
PROVIDERS = ("crossref", "datacite")
MAX_ROWS = 10
MAX_JOBS = 64
MAX_BYTES = 2 * 1024 * 1024
MAX_RETRY_AFTER = 999_999_999
# Append-only v1 topic catalogue. Never change existing topic strings;
# altering an existing request requires a new schema version.
TOPICS = {
    "PHYSICS": "harmonic oscillator numerical integrator energy conservation",
    "COUNTERFACTUAL_EARTH": "Earth energy balance climate model observations",
    "MATH_UNIVERSE": "polynomial identity verification exact arithmetic",
    "COMPUTER_SCIENCE": "Boolean satisfiability two SAT proof certificates",
    "VIRTUAL_PLANT_WORLD": "plant water balance environmental observations",
    "SPACE": "Keplerian orbit astronomical observations",
    "MINERALS_AND_MATERIALS": "mineral reflectance spectroscopy reference data",
    "OCEAN": "ocean mixing water level oceanographic observations",
    "SPACETIME": "special relativity clock comparison",
    "MATTER": "statistical mechanics equilibrium partition function",
    "REGENERATION_INSPIRED_SYSTEMS": "fault tolerant repair resource constrained systems",
    "GENERAL_RELATIVITY": "Schwarzschild geometry gravitational redshift observations",
    "QUANTUM_MECHANICS": "two level quantum unitary evolution experimental data",
    "COSMOLOGY": "cosmological expansion distance redshift observations",
    "MARINE_ECOSYSTEMS": "marine nutrient cycling ecosystem observations",
    "VIRTUAL_PRECLINICAL": "computational model verification validation reference inert tracer preclinical studies",
    "CELL_BIOLOGY": "cell turnover homeostasis microscopy observational studies",
    "GENETICS": "neutral population genetics allele frequency survey",
    "MICROBIOLOGY": "environmental microbiome community composition diversity survey",
    "BIOCHEMISTRY": "biochemical equilibrium binding thermodynamics educational models",
    "SYSTEMS_BIOLOGY": "biological network dynamics systems modeling review",
    "ASTROBIOLOGY": "planetary habitability stellar irradiation observations",
    "BIODIVERSITY": "biodiversity occurrence monitoring ecological sampling datasets",
    "DEVELOPMENTAL_BIOLOGY": "developmental lineage tree microscopy observational datasets",
    "EVOLUTIONARY_BIOLOGY": "neutral population evolution stochastic models observational studies",
}
DOI = re.compile(r"10\.[0-9]{4,9}/[^\s\x00-\x1f\x7f]{1,220}", re.I)


def domain_names():
    from .worlds import registry

    return sorted({m.DOMAIN for m in registry().values()} & TOPICS.keys())


def jobs(domains, providers, rows, ocean):
    out = []
    for domain in domains:
        topic = TOPICS[domain]
        for source in providers:
            if source == "crossref":
                url = (
                    CROSSREF
                    + "?"
                    + urlencode(
                        {
                            "query.bibliographic": topic,
                            "rows": rows,
                            "select": "DOI,title,type,issued,publisher",
                        }
                    )
                )
            else:
                # Restrict searches to dataset metadata; do not follow deposit links.
                url = (
                    DATACITE
                    + "?"
                    + urlencode(
                        {
                            "query": f"({topic}) AND types.resourceTypeGeneral:Dataset",
                            "page[size]": rows,
                        }
                    )
                )
            out.append({"domain": domain, "provider": source, "url": url, "topic": topic})
    if ocean is not None:
        from .ocean_observations import request

        spec = request(ocean["station"], ocean["begin_date"], ocean["end_date"])
        out.append(
            {
                "domain": "OCEAN",
                "provider": "coops",
                "url": spec.url,
                "topic": "operator-selected measured coastal water levels",
            }
        )
    require(1 <= len(out) <= MAX_JOBS, "Online research exceeds bounded job denominator")
    return out


def validate(value):
    kind = value.get("schema")
    if kind == PLAN:
        require(
            keys(value, "schema created_at domains providers rows ocean jobs")
            and timestamp(value["created_at"])
            and exact_int(value["rows"], 1, MAX_ROWS),
            "Invalid online research plan",
        )
        domains, providers = value["domains"], value["providers"]
        require(
            isinstance(domains, list)
            and domains
            and all(isinstance(x, str) and x in TOPICS for x in domains)
            and domains == sorted(set(domains)),
            "Invalid online domain selection",
        )
        require(
            isinstance(providers, list)
            and providers
            and all(isinstance(x, str) and x in PROVIDERS for x in providers)
            and providers == sorted(set(providers)),
            "Invalid online provider selection",
        )
        ocean = value["ocean"]
        if ocean is not None:
            require(
                keys(ocean, "station begin_date end_date") and "OCEAN" in domains,
                "Ocean acquisition requires a selected ocean domain and station interval",
            )
        require(
            value["jobs"] == jobs(domains, providers, value["rows"], ocean),
            "Online plan contains a changed or unauthorized request",
        )
    elif kind == STEP:
        require(
            keys(
                value,
                "schema plan job_index outcome attempts acquisition observation records error",
            )
            and address(value["plan"])
            and exact_int(value["job_index"], 0, MAX_JOBS - 1)
            and value["outcome"] in ("COMPLETED", "FAILED")
            and exact_int(value["attempts"], 0, 3)
            and isinstance(value["records"], list)
            and len(value["records"]) <= MAX_ROWS,
            "Invalid online research result",
        )
        if value["outcome"] == "COMPLETED":
            require(
                value["attempts"] >= 1
                and address(value["acquisition"])
                and value["error"] is None
                and (value["observation"] is None or address(value["observation"])),
                "Incomplete online acquisition result",
            )
            for row in value["records"]:
                require(
                    keys(row, "doi title year type")
                    and isinstance(row["doi"], str)
                    and DOI.fullmatch(row["doi"])
                    and text(row["title"], 512)
                    and (row["year"] is None or exact_int(row["year"], 1000, 3000))
                    and text(row["type"], 80),
                    "Invalid indexed metadata record",
                )
        else:
            require(
                (value["acquisition"] is None or address(value["acquisition"]))
                and value["observation"] is None
                and not value["records"]
                and text(value["error"], 200)
                and value["attempts"] >= 1,
                "Invalid failed online research result",
            )
    elif kind in PROGRESS_SCHEMAS:
        require(
            keys(value, "schema plan results")
            and address(value["plan"])
            and refs(value["results"], MAX_JOBS)
            and value["results"],
            "Invalid online checkpoint",
        )
    else:
        raise IntegrityError("Unknown online research schema")


def freeze(vault, domains=None, providers=None, rows=5, ocean=None, created_at=None):
    domains = domain_names() if domains is None else domains
    providers = list(PROVIDERS) if providers is None else providers
    require(
        isinstance(domains, list)
        and all(isinstance(x, str) for x in domains)
        and isinstance(providers, list)
        and all(isinstance(x, str) for x in providers),
        "Invalid online selection",
    )
    domains, providers = sorted(domains), sorted(providers)
    require(
        all(d in domain_names() for d in domains) and all(p in PROVIDERS for p in providers),
        "Unregistered online research domain or source",
    )
    require(exact_int(rows, 1, MAX_ROWS), "Invalid online record budget")
    require(
        ocean is None or (keys(ocean, "station begin_date end_date") and "OCEAN" in domains),
        "Ocean acquisition requires a selected domain and station interval",
    )
    value = {
        "schema": PLAN,
        "created_at": created_at or datetime.now(timezone.utc).isoformat(),
        "domains": domains,
        "providers": providers,
        "rows": rows,
        "ocean": ocean,
        "jobs": jobs(domains, providers, rows, ocean),
    }
    validate(value)
    return vault.publish_manifest(value)


def manifest_refs(value):
    if value["schema"] == PLAN:
        return []
    if value["schema"] in PROGRESS_SCHEMAS:
        return [value["plan"], *value["results"]]
    return [
        value["plan"],
        *[value[k] for k in ("acquisition", "observation") if value[k] is not None],
    ]


def _verified(vault, ref, schema):
    require(vault.manifest(ref)["schema"] == schema, "Online research reference schema mismatch")
    return vault.verify(ref)


def metadata_records(provider, raw, limit):
    require(len(raw) <= MAX_BYTES, "Research metadata exceeds byte limit")

    def unique_fields(pairs):
        obj = {}
        for key, value in pairs:
            require(key not in obj, "Duplicate provider JSON field")
            obj[key] = value
        return obj

    data = json.loads(raw, object_pairs_hook=unique_fields)
    require(isinstance(data, dict), "Expected research metadata object")
    if provider == "crossref":
        require(
            data.get("status") == "ok" and isinstance(data.get("message"), dict),
            "Crossref response not successful",
        )
        items = data["message"].get("items")
    elif provider == "datacite":
        items = data.get("data")
    else:
        raise IntegrityError("Unknown metadata provider")
    require(
        isinstance(items, list) and len(items) <= limit,
        "Metadata response exceeds record denominator",
    )
    result = []
    seen = set()
    for item in items:
        require(isinstance(item, dict), "Invalid research metadata record")
        if provider == "crossref":
            doi = item.get("DOI")
            titles = item.get("title")
            date = item.get("issued") or {}
            parts = date.get("date-parts") if isinstance(date, dict) else None
            year = (
                parts[0][0]
                if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0]
                else None
            )
            resource_type = item.get("type")
        else:
            attrs = item.get("attributes")
            require(isinstance(attrs, dict), "DataCite item lacks attributes")
            doi = attrs.get("doi")
            titles = attrs.get("titles")
            titles = (
                [t.get("title") for t in titles if isinstance(t, dict)]
                if isinstance(titles, list)
                else None
            )
            year = attrs.get("publicationYear")
            types = attrs.get("types")
            resource_type = types.get("resourceTypeGeneral") if isinstance(types, dict) else None
        # Missing titles or DOI records are not inventable; retain provider
        # response bytes, index only valid bibliographic entries.
        if not isinstance(doi, str) or not DOI.fullmatch(doi) or not isinstance(titles, list):
            continue
        title = next((t.strip() for t in titles if isinstance(t, str) and t.strip()), None)
        if (
            title is None
            or len(title) > 512
            or not isinstance(resource_type, str)
            or not text(resource_type, 80)
        ):
            continue
        if provider == "datacite" and resource_type.lower() != "dataset":
            continue
        doi = doi.lower()
        if doi in seen:
            continue
        seen.add(doi)
        result.append(
            {
                "doi": doi,
                "title": title,
                "year": year if exact_int(year, 1000, 3000) else None,
                "type": resource_type,
            }
        )
    return result


def source_provider(job):
    return {"crossref": "CROSSREF", "datacite": "DATACITE", "coops": "NOAA-COOPS"}[job["provider"]]


def _verify_acquisition(vault, ref, job):
    a = _verified(vault, ref, "terramind.acquisition.v1")
    require(
        a["provider"] == source_provider(job)
        and a["source_uri"] == job["url"]
        and a["origin"] == "https"
        and 0 < a["byte_size"] <= MAX_BYTES,
        "Online research source provenance mismatch",
    )
    return a


def verify_links(vault, value):
    if value["schema"] == PLAN:
        return
    plan = _verified(vault, value["plan"], PLAN)
    if value["schema"] == STEP:
        require(value["job_index"] < len(plan["jobs"]), "Online result outside plan")
        job = plan["jobs"][value["job_index"]]
        if value["acquisition"] is not None:
            a = _verify_acquisition(vault, value["acquisition"], job)
        if value["outcome"] != "COMPLETED":
            return
        if job["provider"] == "coops":
            from .ocean_observations import SCHEMA, replay

            require(
                address(value["observation"]) and not value["records"],
                "CO-OPS result lacks observation",
            )
            m = _verified(vault, value["observation"], SCHEMA)
            require(
                m["source_acquisition"] == value["acquisition"],
                "CO-OPS observation not bound to acquisition",
            )
            replay(vault, value["observation"])
        else:
            require(
                value["observation"] is None
                and metadata_records(job["provider"], vault.get(a["sha256"]), plan["rows"])
                == value["records"],
                "Online metadata index does not reproduce from source bytes",
            )
    else:
        require(len(value["results"]) <= len(plan["jobs"]), "Online checkpoint exceeds denominator")
        previous = -1
        for n, ref in enumerate(value["results"]):
            result = _verified(vault, ref, STEP)
            index = result["job_index"]
            require(
                result["plan"] == value["plan"]
                and (index == n if value["schema"] == PROGRESS else index > previous),
                "Online checkpoint result substitution or reorder",
            )
            previous = index


class FetchError(ValueError):
    def __init__(self, code, retryable=False, retry_after=0):
        super().__init__(code)
        self.code, self.retryable, self.retry_after = code, retryable, retry_after


def retry_seconds(value, now=None):
    if not value:
        return 0
    now = time.time() if now is None else now
    try:
        if re.fullmatch(r"[0-9]{1,9}", value):
            return min(MAX_RETRY_AFTER, int(value))
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            return 0
        return max(0, min(MAX_RETRY_AFTER, int(dt.timestamp() - now + 1)))
    except (ValueError, TypeError, OverflowError):
        return 0


def fetch(job, timeout, limit):
    # Only a validated, reconstructed plan can supply job. Never follow a
    # discovered URL; no redirects and no credentials or arbitrary headers.
    url = job["url"]
    endpoints = {
        "crossref": CROSSREF,
        "datacite": DATACITE,
        "coops": "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter",
        "gbif": "https://api.gbif.org/v1/occurrence/search",
        "koi": "https://exoplanetarchive.ipac.caltech.edu/TAP/sync",
        "usgs": "https://earthquake.usgs.gov/fdsnws/event/1/query",
    }
    is_ndbc = job.get("provider") == "ndbc"
    actual = urlsplit(url)
    if is_ndbc:
        from .ocean import SOURCE, source_url

        match = SOURCE.fullmatch(actual.path)
        require(
            match is not None and url == source_url(match.group(1)) and 0 < limit <= 5_000_000,
            "Unapproved NDBC endpoint or budget",
        )
    else:
        require(job.get("provider") in endpoints, "Unapproved online provider")
        allowed = urlsplit(endpoints[job["provider"]])
        require(
            actual.scheme == "https"
            and actual.netloc == allowed.netloc
            and actual.path == allowed.path
            and not actual.fragment
            and actual.query,
            "Unapproved online endpoint",
        )
    if job["provider"] == "gbif":
        from .biodiversity_records import request_year

        request_year(url)
    if job["provider"] == "usgs":
        from .earthquakes import request_params

        request_params(url)
    if job["provider"] == "koi":
        from .planet_catalog import url as koi_url

        query = parse_qs(actual.query)
        match = re.search(r"where kepid=([0-9]{1,9}) order by", query.get("query", [""])[0])
        require(match is not None and url == koi_url(int(match[1])), "Unapproved KOI query")
    context = ssl.create_default_context()
    request = Request(
        url,
        headers={
            "User-Agent": "TerraMind/1.0 (https://github.com/Elemarket9/TerraMind)",
            "Accept": "text/plain" if is_ndbc else "application/json",
            "Accept-Encoding": "identity",
        },
    )
    started = time.monotonic()
    try:
        with build_opener(NoRedirect(), HTTPSHandler(context=context)).open(
            request, timeout=timeout
        ) as response:
            if response.status != 200 or response.geturl() != url:
                raise FetchError("unexpected-response")
            content_type = response.headers.get_content_type()
            if (
                content_type != "text/plain" if is_ndbc else "json" not in content_type
            ) or response.headers.get("Content-Encoding", "identity") != "identity":
                raise FetchError("unsupported-content")
            advertised = response.headers.get("Content-Length")
            if advertised is not None and (not advertised.isdecimal() or int(advertised) > limit):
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
            if not body or (advertised is not None and len(body) != int(advertised)):
                raise FetchError("incomplete-response", True)
            return bytes(body), dict((k.lower(), v) for k, v in response.headers.items())
    except HTTPError as exc:
        wait = retry_seconds(exc.headers.get("Retry-After"))
        code = exc.code
        exc.close()
        raise FetchError(f"http-{code}", code in (408, 429, 500, 502, 503, 504), wait) from exc
    except (URLError, OSError, HTTPException) as exc:
        # Never write server-controlled error bodies or host credentials.
        reason = exc.reason if isinstance(exc, URLError) else exc
        if isinstance(reason, ssl.SSLCertVerificationError):
            raise FetchError("tls-verification-failed") from exc
        raise FetchError("network-error", True) from exc


def _archive(vault, job, body, headers, started):
    if job["provider"] == "coops":
        from .ocean_observations import request

        q = parse_qs(urlsplit(job["url"]).query)
        spec = request(q["station"][0], q["begin_date"][0], q["end_date"][0])
        version, format_, rights, level = spec.version, spec.format, spec.rights, spec.level
    else:
        version, format_, rights, level = (
            "provider-response",
            "research-metadata-json",
            "source-terms-review-required",
            "bibliographic-metadata",
        )
    return vault.publish_manifest(
        {
            "schema": "terramind.acquisition.v1",
            "acquisition_id": uuid.uuid4().hex,
            "started_at": started,
            "acquired_at": utc(),
            "origin": "https",
            "metadata_origin": "operator_supplied",
            "source_uri": job["url"],
            "provider": source_provider(job),
            "dataset_version": version,
            "format": format_,
            "rights": rights,
            "processing_level": level,
            "content_type": headers.get("content-type", ""),
            "etag": headers.get("etag", ""),
            "last_modified": headers.get("last-modified", ""),
            "expected_sha256": None,
            "byte_size": len(body),
            "sha256": vault.put(body),
        }
    )


@contextmanager
def _run_state(vault):
    """Local exclusive runner and durable checkpoints/retry throttles (POSIX/WSL)."""
    if os.name != "posix":
        raise ValueError("Online research runner requires POSIX or WSL")
    import fcntl

    vault.root.mkdir(parents=True, exist_ok=True)
    fd = os.open(
        vault.root / ".online-research.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600
    )
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("An online research runner is already active for this Vault") from exc
        db = sqlite3.connect(vault.root / "online-research.sqlite3", timeout=5)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS progress(plan TEXT PRIMARY KEY, checkpoint TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS cooldown(provider TEXT PRIMARY KEY, until REAL NOT NULL)"
            )
            db.commit()
            yield db
        finally:
            db.close()
    finally:
        os.close(fd)


def _cooldown(db, provider):
    row = db.execute("SELECT until FROM cooldown WHERE provider=?", (provider,)).fetchone()
    return max(0, row[0] - time.time()) if row else 0


def _pace(db, provider, delay):
    with db:
        db.execute(
            "INSERT INTO cooldown(provider,until) VALUES(?,?) ON CONFLICT(provider) DO UPDATE SET until=max(until,excluded.until)",
            (provider, time.time() + delay),
        )


def _read(vault, root):
    m = vault.manifest(root)
    if m["schema"] == PLAN:
        return root, _verified(vault, root, PLAN), {}
    require(m["schema"] in PROGRESS_SCHEMAS, "Invalid online progress schema")
    m = _verified(vault, root, m["schema"])
    results = {vault.manifest(ref)["job_index"]: ref for ref in m["results"]}
    return m["plan"], vault.manifest(m["plan"]), results


def _extends(prior, current):
    """The same immutable results must remain attached to their planned jobs."""
    return all(current.get(index) == ref for index, ref in prior.items())


def extends(vault, old, new):
    """Recognize monotonic progress across both v1 prefix and v2 sparse manifests."""
    old_plan, _, prior = _read(vault, old)
    new_plan, _, current = _read(vault, new)
    return old_plan == new_plan and _extends(prior, current)


def advance(vault, root, limit=2, attempts=2, timeout=20, byte_limit=MAX_BYTES, fetcher=fetch):
    """Durably advance a frozen plan; each request has bounded retry and bytes."""
    require(
        exact_int(limit, 1, MAX_JOBS)
        and exact_int(attempts, 1, 3)
        and exact_int(timeout, 2, 30)
        and exact_int(byte_limit, 1024, MAX_BYTES),
        "Invalid online execution budget",
    )
    plan_ref, plan, results = _read(vault, root)
    with _run_state(vault) as db:
        saved = db.execute("SELECT checkpoint FROM progress WHERE plan=?", (plan_ref,)).fetchone()
        if saved:
            saved_plan, _, current = _read(vault, saved[0])
            require(
                saved_plan == plan_ref
                and (_extends(current, results) or _extends(results, current)),
                "Conflicting online checkpoint",
            )
            if _extends(results, current):
                root, results = saved[0], current

        def save(ref):
            with db:
                db.execute(
                    "INSERT INTO progress(plan,checkpoint) VALUES(?,?) ON CONFLICT(plan) DO UPDATE SET checkpoint=excluded.checkpoint",
                    (plan_ref, ref),
                )

        # Preserve an imported, verified newer checkpoint even if no provider
        # is currently eligible to advance it.
        if results and (not saved or root != saved[0]):
            save(root)
        if len(results) == len(plan["jobs"]):
            yield root
            return
        completed = 0
        for index, job in enumerate(plan["jobs"]):
            if completed >= limit:
                break
            if index in results:
                continue
            provider = job["provider"]
            # Skip (do not consume) this provider's jobs during long cooldown.
            # Other providers must still be able to advance.
            if _cooldown(db, provider) > 5:
                continue
            result = {
                "schema": STEP,
                "plan": plan_ref,
                "job_index": index,
                "outcome": "FAILED",
                "attempts": 0,
                "acquisition": None,
                "observation": None,
                "records": [],
                "error": "not-attempted",
            }
            for trial in range(attempts):
                delay = _cooldown(db, provider)
                if delay > 5:
                    if trial == 0:
                        break
                    result["error"] = "provider-cooldown"
                    break
                if delay > 0:
                    time.sleep(delay)
                result["attempts"] += 1
                _pace(db, provider, 2.0)
                started = utc()
                try:
                    body, headers = fetcher(job, timeout, byte_limit)
                    require(
                        isinstance(body, bytes) and 0 < len(body) <= byte_limit,
                        "Online response exceeds job budget",
                    )
                    result["acquisition"] = _archive(vault, job, body, headers, started)
                except FetchError as exc:
                    result["error"] = exc.code
                    if exc.retryable:
                        _pace(
                            db,
                            provider,
                            max(2**trial, exc.retry_after or (30 if exc.code == "http-429" else 2)),
                        )
                    if not exc.retryable or _cooldown(db, provider) > 5:
                        break
                    continue
                # Network and archival failures do not masquerade as
                # scientific validation failures. Archive integrity errors
                # escape, preserving the previous durable checkpoint.
                try:
                    if provider == "coops":
                        from .ocean_observations import decode

                        result["observation"] = decode(vault, result["acquisition"])
                    else:
                        result["records"] = metadata_records(provider, body, plan["rows"])
                    result["outcome"] = "COMPLETED"
                    result["error"] = None
                except (ValueError, RecursionError, ArithmeticError):
                    result["error"] = "response-validation-failed"
                break
            if result["attempts"] == 0:
                continue
            validate(result)
            ref = vault.publish_manifest(result)
            results[index] = ref
            checkpoint = vault.publish_manifest(
                {
                    "schema": PROGRESS_V2,
                    "plan": plan_ref,
                    "results": [results[i] for i in sorted(results)],
                }
            )
            # Commit pointer after immutable checkpoint publication. A crash
            # before this transaction may repeat one idempotent GET.
            save(checkpoint)
            root = checkpoint
            completed += 1
            yield checkpoint
        if not completed:
            yield root


def status(vault, root, latest=True):
    plan_ref, plan, results = _read(vault, root)
    database = vault.root / "online-research.sqlite3"
    if latest and database.exists() and root == plan_ref:
        db = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            row = db.execute("SELECT checkpoint FROM progress WHERE plan=?", (plan_ref,)).fetchone()
        finally:
            db.close()
        if row:
            saved_plan, plan, results = _read(vault, row[0])
            require(saved_plan == plan_ref, "Online status checkpoint plan mismatch")
            root = row[0]
    out = []
    for i, job in enumerate(plan["jobs"]):
        result = vault.manifest(results[i]) if i in results else None
        out.append(
            {
                **job,
                "state": result["outcome"] if result else "PENDING",
                "records": result["records"] if result else [],
                "observation": result["observation"] if result else None,
                "acquisition": result["acquisition"] if result else None,
                "evidence_kind": (
                    "NONE"
                    if not result or result["outcome"] != "COMPLETED"
                    else "DECODED_OBSERVATIONS"
                    if result["observation"] is not None
                    else "BIBLIOGRAPHIC_METADATA_ONLY"
                ),
                "result": results.get(i),
                "error": result["error"] if result else None,
            }
        )
    return {
        "plan": plan_ref,
        "checkpoint": root,
        "progress": len(results),
        "planned": len(out),
        "complete": len(results) == len(out),
        "jobs": out,
        "scope": "Provider metadata and explicitly decoded observations, not scientific proof or automatic paper review.",
    }


def replay(vault, root):
    schema = vault.manifest(root)["schema"]
    require(schema in PROGRESS_SCHEMAS, "Invalid online progress schema")
    _verified(vault, root, schema)
    return root
