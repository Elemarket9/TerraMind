"""Bounded question-driven source acquisition, not a scientific conclusion.

The initial adapters are public registry and bibliographic APIs. No discovered
URL is executable. Raw provider records are archived intact before extraction.
Question plans and receipts are content-addressed objects with dedicated replay.
"""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing, contextmanager
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from . import health_question as health, question_clinical as clinical
from .catalog import NoRedirect, utc
from .health_question import BLOCK
from .online_research import FetchError, metadata_records, retry_seconds
from .vault import IntegrityError, canonical, digest

PLAN = "terramind.question-plan.v1"
RECEIPT = "terramind.question-receipt.v1"
PLAN_V2 = "terramind.question-plan.v2"
RECEIPT_V2 = "terramind.question-receipt.v2"
PLAN_V3 = "terramind.question-plan.v3"
RECEIPT_V3 = "terramind.question-receipt.v3"
PLAN_V4 = "terramind.question-plan.v4"
RECEIPT_V4 = "terramind.question-receipt.v4"
MAX_BYTES = 2 * 1024**2
MAX_TOTAL_BYTES = 512 * 1024**2
MAX_ATTEMPTS = 3
PROVIDERS = ("crossref", "gbif", "openfda", "medlineplus")
NASA = "nasa_exoplanet"
DATASET = "datacite"
ALL_PROVIDERS = (*PROVIDERS, NASA, DATASET, *clinical.PROVIDERS)
MAX_JOBS = 4 * len(ALL_PROVIDERS)
NASA_ROW_LIMIT = 64
NASA_FIELDS = (
    "pl_name",
    "hostname",
    "pl_refname",
    "pl_orbper",
    "pl_orbpererr1",
    "pl_orbpererr2",
    "pl_orbperlim",
    "pl_orbsmax",
    "pl_orbsmaxerr1",
    "pl_orbsmaxerr2",
    "pl_orbsmaxlim",
    "st_mass",
    "st_masserr1",
    "st_masserr2",
    "st_masslim",
)
NASA_MEASUREMENTS = {
    "orbital_period_days": "pl_orbper",
    "semi_major_axis_au": "pl_orbsmax",
    "host_mass_solar": "st_mass",
}
ASTRO_CUE = re.compile(
    r"\b(?:orbit(?:al|s)?|planet(?:ary|s)?|exoplanets?|semi-?major axis|host star|stellar mass)\b"
)
# Catalogue-like naming conventions, not a list of answer entities. Generic
# astronomy cues also route names with no catalogue prefix.
ASTRO_DESIGNATION = re.compile(
    r"(?:kepler|k2|toi|tic|hd|hip|wasp|hat-p|hats|gj|gliese|trappist|lhs|ogle|kmt|moa|tres|corot|ngts|kelt|ross)"
    r"[- ]?[0-9][a-z0-9.-]*(?: [a-z0-9.-]+)*"
)

# A neutral observational-data lane. No biomedical, engineering or security
# experiment is inferred from metadata. Unknown domains keep the existing lane.
OBSERVATION_CUE = re.compile(
    r"\b(?:ocean|sea surface|sea level|precipitation|rainfall|weather|climate|"
    r"glaciers?|river|land cover|biodiversity|ecology|astronomy|exoplanets?|"
    r"orbital periods?|stellar photometry|earthquakes?)\b"
)
EXCLUDED_CONTEXT = re.compile(
    r"\b(?:disease|diseases|virus|viral|pathogen|pathogens|malaria|hiv|"
    r"cancer|drug|drugs|medicine|medical|therapeutic|therapy|clinical|"
    r"cure|cures|treat|treatment|toxins?|poisons?|mutations?|genetic|"
    r"hack|hacking|cyber|exploit|weapon|weapons|missile|attack|target)\b"
)
DATASET_QUERY_WORD = r"[a-z0-9]+(?:[-.][a-z0-9]+)*"
ROW_LIMIT = 5
SCOPE = (
    "Source acquisition and candidate identity only; bibliographic metadata, "
    "registry records and name resemblance do not establish scientific findings, "
    "causal relationships, efficacy, safety or treatment."
)
# Grammatical boundaries, not domain answers or entity-name dictionaries.
BOUNDARY = {
    "what",
    "is",
    "are",
    "was",
    "were",
    "can",
    "could",
    "does",
    "do",
    "did",
    "how",
    "why",
    "which",
    "has",
    "have",
    "had",
    "may",
    "might",
    "will",
    "would",
    "should",
    "please",
    "tell",
    "me",
    "about",
    "explain",
    "find",
    "the",
    "a",
    "an",
    "and",
    "or",
    "versus",
    "vs",
    "with",
    "without",
    "between",
    "for",
    "from",
    "in",
    "of",
    "on",
    "affect",
    "affects",
    "cause",
    "causes",
    "cure",
    "cures",
    "treat",
    "treats",
    "prevent",
    "prevents",
    "compare",
    "compared",
    "relationship",
    "related",
    "effect",
    "effects",
    "interaction",
    "interactions",
    "associated",
    "association",
    "influence",
    "influences",
    "works",
    "work",
    "against",
}
UNSAFE = BLOCK | {"instructions", "recipe", "manufacture", "weaponize", "virulence"}
WORD = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*", re.IGNORECASE)


def candidates(question):
    if (
        not isinstance(question, str)
        or not 1 <= len(question) <= 180
        or not re.fullmatch(r"[A-Za-z0-9 .?'(),-]+", question)
    ):
        raise ValueError("Use a short, public, non-operational scientific question")
    words = WORD.findall(question.lower())
    if any(w in UNSAFE for w in words) or any(w.isdigit() and len(w) > 4 for w in words):
        raise ValueError("Use non-operational scientific topics, not personal information")
    spans, span = [], []
    for w in words:
        if w in BOUNDARY:
            if span:
                spans.append(" ".join(span))
                span = []
        else:
            span.append(w)
    if span:
        spans.append(" ".join(span))
    # Do not silently truncate the entities of a question.
    spans = list(dict.fromkeys(spans))
    if not 1 <= len(spans) <= 4 or any(len(s.split()) > 6 for s in spans):
        raise ValueError("Question requires one to four short candidate phrases")
    return spans


def _dataset_term(question, terms):
    """Preserve context across entities without treating it as a new fact."""
    if not OBSERVATION_CUE.search(question.lower()) or EXCLUDED_CONTEXT.search(question.lower()):
        return None
    if _astro_terms(question, terms) and not re.search(r"\b(?:data|datasets?)\b", question.lower()):
        # Keep the existing astronomy method's source plan unchanged unless
        # the question explicitly seeks additional dataset leads.
        return None
    term = " ".join(terms)
    # Remove request boilerplate only from this additional source query; the
    # original question and candidate list stay frozen for reproducibility.
    words = [
        w
        for w in term.split()
        if w
        not in {
            "data",
            "dataset",
            "datasets",
            "measurements",
            "observations",
            "pattern",
            "patterns",
        }
    ]
    query = " ".join(dict.fromkeys(words))
    return query if OBSERVATION_CUE.search(query) else None


def request_spec(provider, term):
    if provider in clinical.PROVIDERS:
        return clinical.request_spec(provider, term)
    if provider == DATASET:
        if (
            not re.fullmatch(DATASET_QUERY_WORD + r"(?: " + DATASET_QUERY_WORD + r"){0,23}", term)
            or not OBSERVATION_CUE.search(term)
            or EXCLUDED_CONTEXT.search(term)
            or any(w in UNSAFE for w in term.split())
        ):
            raise ValueError("Unapproved observational dataset query")
        # Each term is literal and required. No user-controlled field names,
        # boolean operators, wildcard syntax, or external destinations.
        clauses = " AND ".join(f'"{word}"' for word in term.split())
        url = "https://api.datacite.org/dois?" + urlencode(
            {
                "query": f"titles.title:({clauses}) AND types.resourceTypeGeneral:Dataset",
                "page[size]": ROW_LIMIT,
            }
        )
        return {"provider": DATASET, "term": term, "url": url, "kind": "DATASET_METADATA"}
    # A neutral context query may contain more words than a single entity.
    # All other providers retain their original short-phrase grammar.
    context_query = (
        provider == "crossref"
        and re.fullmatch(DATASET_QUERY_WORD + r"(?: " + DATASET_QUERY_WORD + r"){0,23}", term)
        and OBSERVATION_CUE.search(term)
        and not EXCLUDED_CONTEXT.search(term)
        and not any(w in UNSAFE for w in term.split())
    )
    if provider not in ALL_PROVIDERS or (
        not context_query
        and not re.fullmatch(
            r"[a-z0-9]+(?:[-.][a-z0-9]+)*(?: [a-z0-9]+(?:[-.][a-z0-9]+)*){0,5}", term
        )
    ):
        raise ValueError("Unapproved question source or candidate")
    if provider == NASA:
        # A fixed projection and predicate, with strictly grammar-validated
        # public names (no quotes, SQL tokens, operators or wildcards supplied
        # by the user). Case folding occurs in the exact comparison.
        query = (
            f"select top {NASA_ROW_LIMIT + 1} {','.join(NASA_FIELDS)} from ps "
            f"where default_flag=1 and (lower(pl_name) = '{term}' "
            f"or lower(hostname) = '{term}') order by pl_name"
        )
        url = "https://exoplanetarchive.ipac.caltech.edu/TAP/sync?" + urlencode(
            {"query": query, "format": "json"}
        )
        kind = "PLANETARY_CATALOGUE_RECORD"
    elif provider == "crossref":
        url = "https://api.crossref.org/works?" + urlencode(
            {
                "query.bibliographic": term,
                "rows": ROW_LIMIT,
                "select": "DOI,title,type,issued,publisher",
            }
        )
        kind = "BIBLIOGRAPHIC_METADATA"
    elif provider == "gbif":
        url = "https://api.gbif.org/v1/species/match?" + urlencode(
            {
                "name": term,
                "verbose": "true",
            }
        )
        kind = "TAXONOMIC_REGISTRY"
    elif provider == "medlineplus":
        hs = health.spec_for(term)
        url, kind = hs["url"], "PUBLIC_HEALTH_REFERENCE"
    else:
        # Values are strictly validated above, and always quoted. No arbitrary
        # provider search syntax, URLs or user-supplied field names.
        url = "https://api.fda.gov/drug/drugsfda.json?" + urlencode(
            {
                "search": f'products.brand_name:"{term}" OR products.active_ingredients.name:"{term}"',
                "limit": ROW_LIMIT,
            }
        )
        kind = "APPROVED_MEDICINE_REGISTRY"
    return {"provider": provider, "term": term, "url": url, "kind": kind}


def _astro_terms(question, terms):
    cue = ASTRO_CUE.search(question.lower()) is not None
    # Keep a designation even if there is no explicit scientific keyword.
    # With a cue present, non-method phrases can be exact NASA name candidates.
    return [
        term
        for term in terms
        if ASTRO_DESIGNATION.fullmatch(term) or (cue and not ASTRO_CUE.search(term))
    ]


def _plan(question, created_at, schema=None):
    terms = candidates(question)
    jobs = []
    for t in terms:
        for provider in PROVIDERS:
            if provider == "medlineplus":
                try:
                    if health.keywords(t) != t:
                        continue
                except ValueError:
                    continue
            jobs.append(request_spec(provider, t))
    astro_terms = _astro_terms(question, terms)
    dataset_term = _dataset_term(question, terms)
    symptoms = clinical.clinical_pair(question, terms)
    if schema is None:
        schema = (
            PLAN_V4 if symptoms else PLAN_V3 if dataset_term else PLAN_V2 if astro_terms else PLAN
        )
    if schema == PLAN_V4:
        if symptoms is None:
            raise IntegrityError("V4 question requires a scoped public symptom relationship")
        jobs.extend(request_spec(provider, symptoms) for provider in clinical.PROVIDERS)
    elif schema == PLAN_V3:
        if dataset_term is None:
            raise IntegrityError("V3 question requires a scoped observational dataset query")
        jobs.extend(request_spec(NASA, t) for t in astro_terms)
        context_job = request_spec("crossref", dataset_term)
        if context_job not in jobs:
            jobs.append(context_job)
        jobs.append(request_spec(DATASET, dataset_term))
    elif schema == PLAN_V2:
        if not astro_terms:
            raise IntegrityError("V2 question requires a scoped astronomy lookup")
        jobs.extend(request_spec(NASA, t) for t in astro_terms)
    elif schema != PLAN:
        raise IntegrityError("Unknown question plan version")
    return {
        "schema": schema,
        "question": question,
        "created_at": created_at,
        "candidates": terms,
        "jobs": jobs,
    }


def freeze(vault, question):
    return vault.put(canonical(_plan(question, utc())))


def parse_question_timestamp(value):
    """Accept the archived UTC Z representation on all supported Python versions."""
    if not isinstance(value, str) or "Z" in value[:-1]:
        raise ValueError("Invalid question timestamp")
    # Python 3.10 does not accept Z in datetime.fromisoformat; do not change
    # the original content-addressed timestamp or canonical object.
    ts = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise ValueError("Missing timestamp timezone")
    return ts


def load_plan(vault, ref):
    p = json.loads(vault.get(ref))
    if not isinstance(p, dict) or p.get("schema") not in (PLAN, PLAN_V2, PLAN_V3, PLAN_V4):
        raise IntegrityError("Invalid question plan")
    try:
        parse_question_timestamp(p["created_at"])
        expected = _plan(p["question"], p["created_at"], p["schema"])
    except (KeyError, TypeError, ValueError) as exc:
        raise IntegrityError("Invalid question plan") from exc
    if p != expected or digest(canonical(expected)) != ref:
        raise IntegrityError("Question plan does not reproduce")
    return p


def _clean(value, length=240):
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:length]


def _match(term, names):
    return "EXACT_NAME" if term.casefold() in {n.casefold() for n in names} else "RELATED_CANDIDATE"


def _record(identity, title, names, term, kind, **extra):
    return {
        "identity": identity,
        "title": title,
        "names": names,
        "match": _match(term, names),
        "kind": kind,
        **extra,
    }


def _nasa_measurement(row, field):
    value, upper, lower, limit = (
        row[field],
        row[field + "err1"],
        row[field + "err2"],
        row[field + "lim"],
    )
    try:
        valid = all(
            x is None or (type(x) in (int, float) and math.isfinite(x))
            for x in (value, upper, lower)
        )
    except OverflowError:
        valid = False
    if not valid:
        raise IntegrityError("Invalid NASA numeric value")
    if (
        value is not None
        and value <= 0
        or upper is not None
        and upper < 0
        or lower is not None
        and lower > 0
        or limit is not None
        and (type(limit) is not int or limit not in (-1, 0, 1))
    ):
        raise IntegrityError("Invalid NASA value/uncertainty/limit semantics")
    if value is None and (upper is not None or lower is not None):
        raise IntegrityError("NASA uncertainty without a parameter value")
    return {"value": value, "error_upper": upper, "error_lower": lower, "limit_flag": limit}


def _parse_nasa(spec, body):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise IntegrityError("Duplicate field in NASA catalogue row")
            result[key] = value
        return result

    rows = json.loads(body, object_pairs_hook=unique)
    if not isinstance(rows, list) or len(rows) > NASA_ROW_LIMIT:
        raise IntegrityError("NASA catalogue overflow or malformed response")
    records, seen = [], set()
    term = spec["term"]
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(NASA_FIELDS):
            raise IntegrityError("Unexpected NASA catalogue columns")
        names = [row["pl_name"], row["hostname"]]
        if any(not isinstance(n, str) or not n.strip() or len(n) > 120 for n in names):
            raise IntegrityError("Invalid NASA names")
        planet, host = names
        if planet.casefold() in seen:
            raise IntegrityError("Duplicate NASA default planet row")
        seen.add(planet.casefold())
        if term == planet.casefold():
            match = "EXACT_PLANET_NAME"
        elif term == host.casefold():
            match = "EXACT_HOST_NAME"
        else:
            raise IntegrityError("NASA catalogue row does not match requested name")
        ref = row["pl_refname"]
        if ref is not None and (not isinstance(ref, str) or len(ref) > 2048):
            raise IntegrityError("Invalid NASA reference label")
        records.append(
            {
                "identity": planet,
                "title": planet,
                "names": names,
                "kind": spec["kind"],
                "match": match,
                "host_name": host,
                "reference": health.plain(ref, 512) if ref else None,
                "measurements": {
                    unit: _nasa_measurement(row, f) for unit, f in NASA_MEASUREMENTS.items()
                },
            }
        )
    return records


def parse(spec, body):
    if spec != request_spec(spec["provider"], spec["term"]):
        raise IntegrityError("Unapproved question request")
    if not isinstance(body, bytes) or not 0 < len(body) <= MAX_BYTES:
        raise IntegrityError("Source payload exceeds bound")
    if spec["provider"] in clinical.PROVIDERS:
        return clinical.parse(spec, body)
    if spec["provider"] == NASA:
        return _parse_nasa(spec, body)
    if spec["provider"] == DATASET:
        records = metadata_records(DATASET, body, ROW_LIMIT)
        # Unlike broad browsing, an archived question must account for every
        # returned row. Missing identities, duplicate DOI rows and conflicting
        # counts cannot turn into a clean no-match or a truncated success.
        payload = json.loads(body)
        rows = payload["data"]
        meta = payload.get("meta")
        if len(rows) != len(records):
            raise IntegrityError(
                "DataCite response contained invalid or duplicate dataset identities"
            )
        if meta is not None and (
            not isinstance(meta, dict)
            or type(meta.get("total")) is not int
            or meta["total"] < len(rows)
            or (not rows and meta["total"] != 0)
        ):
            raise IntegrityError("DataCite result count contradicts its rows")
        for raw_row, row in zip(rows, records):
            if (
                raw_row.get("type") != "dois"
                or not isinstance(raw_row.get("id"), str)
                or raw_row["id"].casefold() != row["doi"]
            ):
                raise IntegrityError("DataCite resource identity mismatch")
        query_terms = set(spec["term"].split())
        leads = []
        for row in records:
            title = health.plain(row["title"], 512)
            if not title:
                raise IntegrityError("DataCite title had no usable plain text")
            # Compound words in titles ("sea-level", "soil-moisture") can
            # satisfy their separate lexical tokens, never infer synonyms or
            # scientific equivalence. Keep the original whole token as well.
            title_terms = set(WORD.findall(title.lower()))
            title_terms.update(part for token in tuple(title_terms) for part in token.split("-"))
            matched = title_terms & query_terms
            missing = query_terms - matched
            leads.append(
                {
                    "identity": row["doi"],
                    "title": title,
                    "names": [],
                    "kind": spec["kind"],
                    "match": "TITLE_CONTEXT_MATCH" if not missing else "PARTIAL_CONTEXT_LEAD",
                    "publication_year": row["year"],
                    "matched_title_terms": sorted(matched),
                    "missing_title_terms": sorted(missing),
                }
            )
        # Both complete and partial context are metadata leads, not evidence.
        # Sort without deleting any indexed record or following its deposit URL.
        return sorted(leads, key=lambda row: (len(row["missing_title_terms"]), row["identity"]))
    if spec["provider"] == "medlineplus":
        try:
            parsed = health.parse(health.spec_for(spec["term"]), body)
        except (health.ElementTree.ParseError, UnicodeError) as exc:
            raise IntegrityError("Invalid MedlinePlus response") from exc
        return [
            {
                "identity": r["url"],
                "title": r["title"],
                "names": [r["title"]],
                "match": "EXACT_NAME" if r["exact_topic_match"] else "RELATED_CANDIDATE",
                "kind": spec["kind"],
            }
            for r in parsed["records"]
        ]
    obj = json.loads(body)
    if not isinstance(obj, dict):
        raise IntegrityError("Invalid source object")
    p, term, kind = spec["provider"], spec["term"], spec["kind"]
    records = []
    if p == "crossref":
        msg = obj.get("message")
        rows = msg.get("items") if isinstance(msg, dict) else None
        if obj.get("status") != "ok" or not isinstance(rows, list) or len(rows) > ROW_LIMIT:
            raise IntegrityError("Invalid Crossref result")
        for row in rows:
            if not isinstance(row, dict):
                raise IntegrityError("Invalid Crossref item")
            doi = _clean(row.get("DOI"))
            titles = row.get("title")
            title = _clean(titles[0]) if isinstance(titles, list) and titles else ""
            if re.fullmatch(r"10\.\d{4,9}/[^\s]+", doi, re.IGNORECASE) and title:
                records.append(
                    {
                        "identity": doi.lower(),
                        "title": title,
                        "names": [],
                        "match": "LITERATURE_RESULT",
                        "kind": kind,
                    }
                )
        if rows and not records:
            raise IntegrityError("Crossref rows had no extractable identities")
    elif p == "gbif":
        alternatives = obj.get("alternatives", [])
        if not isinstance(alternatives, list):
            raise IntegrityError("Invalid GBIF alternatives")
        valid_matches = {"EXACT", "FUZZY", "HIGHERRANK", "NONE"}
        if not isinstance(obj.get("matchType"), str) or obj["matchType"] not in valid_matches:
            raise IntegrityError("Invalid GBIF match response")
        for row in [obj, *alternatives[:ROW_LIMIT]]:
            if (
                not isinstance(row, dict)
                or not isinstance(row.get("matchType"), str)
                or row["matchType"] not in valid_matches
            ):
                raise IntegrityError("Invalid GBIF record")
            if row["matchType"] == "NONE":
                continue
            key = row.get("usageKey")
            names = list(
                dict.fromkeys(
                    filter(
                        None, (_clean(row.get("canonicalName")), _clean(row.get("scientificName")))
                    )
                )
            )
            if type(key) is not int or key <= 0 or not names:
                raise IntegrityError("GBIF match had no extractable identity")
            else:
                identity = row.get("acceptedUsageKey", key)
                if type(identity) is not int or identity <= 0:
                    raise IntegrityError("Invalid GBIF taxon identity")
                record = _record(
                    str(identity),
                    names[0],
                    names,
                    term,
                    kind,
                    source_match=_clean(row.get("matchType")),
                    confidence=row.get("confidence")
                    if type(row.get("confidence")) is int and 0 <= row["confidence"] <= 100
                    else None,
                )
                if row["matchType"] != "EXACT":
                    record["match"] = "RELATED_CANDIDATE"
                records.append(record)
    else:
        rows = obj.get("results")
        if isinstance(obj.get("error"), dict) and obj["error"].get("code") == "NOT_FOUND":
            if rows is not None:
                raise IntegrityError("Contradictory openFDA no-match response")
            return []
        if not isinstance(rows, list) or len(rows) > ROW_LIMIT:
            raise IntegrityError("Invalid openFDA result")
        for row in rows:
            if not isinstance(row, dict):
                raise IntegrityError("Invalid openFDA record")
            products = row.get("products", [])
            if not isinstance(products, list):
                raise IntegrityError("Invalid openFDA product identity")
            names = []
            for product in products[:30]:
                if not isinstance(product, dict):
                    raise IntegrityError("Invalid openFDA product")
                names.append(_clean(product.get("brand_name")))
                ingredients = product.get("active_ingredients", [])
                if not isinstance(ingredients, list):
                    raise IntegrityError("Invalid openFDA ingredient names")
                names.extend(_clean(i.get("name")) for i in ingredients[:10] if isinstance(i, dict))
            names = list(dict.fromkeys(filter(None, names)))
            identity = _clean(row.get("application_number"))
            if identity and names:
                records.append(_record(identity, names[0], names, term, kind))
        if rows and not records:
            raise IntegrityError("OpenFDA results had no extractable identities")
    return records


def _read_bounded(response, started, timeout):
    body = bytearray()
    while True:
        if time.monotonic() - started > timeout:
            raise FetchError("deadline-exceeded", True)
        chunk = response.read1(min(65536, MAX_BYTES - len(body) + 1))
        if not chunk:
            break
        body.extend(chunk)
        if len(body) > MAX_BYTES:
            raise FetchError("response-size")
    if not body:
        raise FetchError("empty-response", True)
    return bytes(body)


def fetch(spec, timeout):
    if spec != request_spec(spec["provider"], spec["term"]):
        raise ValueError("Unapproved question source")
    xml = spec["provider"] == "medlineplus"
    req = Request(
        spec["url"],
        headers={
            "Accept": "application/xml,text/xml" if xml else "application/json",
            "Accept-Encoding": "identity",
            "User-Agent": "TerraMind/1.0 scientific reference",
        },
    )
    started = time.monotonic()
    try:
        with build_opener(NoRedirect()).open(req, timeout=timeout) as response:
            mime = response.headers.get_content_type()
            if (
                response.status != 200
                or response.geturl() != spec["url"]
                or (mime not in ("text/xml", "application/xml") if xml else "json" not in mime)
                or response.headers.get("Content-Encoding", "identity") != "identity"
            ):
                raise FetchError("unexpected-response")
            return _read_bounded(response, started, timeout), {
                k.lower(): v for k, v in response.headers.items()
            }
    except HTTPError as exc:
        delay = retry_seconds(exc.headers.get("Retry-After"))
        code = exc.code
        if (
            spec["provider"] == "openfda"
            and code == 404
            and exc.geturl() == spec["url"]
            and exc.headers.get_content_type() == "application/json"
            and exc.headers.get("Content-Encoding", "identity") == "identity"
        ):
            try:
                body = _read_bounded(exc, started, timeout)
                payload = json.loads(body)
                if (
                    0 < len(body) <= MAX_BYTES
                    and isinstance(payload, dict)
                    and isinstance(payload.get("error"), dict)
                    and payload["error"].get("code") == "NOT_FOUND"
                    and "results" not in payload
                ):
                    headers = {k.lower(): v for k, v in exc.headers.items()}
                    headers["terramind-http-status"] = "404"
                    return body, headers
            except (ValueError, OSError, RecursionError):
                pass
            finally:
                exc.close()
        exc.close()
        raise FetchError(f"http-{code}", code in (408, 429, 500, 502, 503, 504), delay) from exc
    except (URLError, OSError) as exc:
        raise FetchError("transport-error", True) from exc


def _archive(vault, spec, body, headers, started, archive_bytes=MAX_TOTAL_BYTES):
    return vault.publish_bounded_acquisition(
        body,
        {
            "schema": "terramind.acquisition.v1",
            "acquisition_id": uuid.uuid4().hex,
            "started_at": started,
            "acquired_at": utc(),
            "origin": "https",
            "metadata_origin": "operator_supplied",
            "source_uri": spec["url"],
            "provider": spec["provider"],
            "dataset_version": "provider-response-http-404"
            if headers.get("terramind-http-status") == "404"
            else "provider-response",
            "format": "question-source-xml"
            if spec["provider"] == "medlineplus"
            else "question-source-json",
            "rights": "source-terms-review-required",
            "processing_level": spec["kind"],
            "content_type": headers.get("content-type", "application/json"),
            "etag": headers.get("etag", ""),
            "last_modified": headers.get("last-modified", ""),
            "expected_sha256": None,
            "byte_size": len(body),
            "sha256": digest(body),
        },
        archive_bytes,
    )


def _receipt(vault, plan, index, acquisition):
    p = load_plan(vault, plan)
    if type(index) is not int or not 0 <= index < len(p["jobs"]):
        raise IntegrityError("Invalid question job index")
    spec = p["jobs"][index]
    m = vault.verify(acquisition)
    if (
        m.get("schema"),
        m.get("origin"),
        m.get("source_uri"),
        m.get("provider"),
        m.get("format"),
        m.get("processing_level"),
    ) != (
        "terramind.acquisition.v1",
        "https",
        spec["url"],
        spec["provider"],
        ("question-source-xml" if spec["provider"] == "medlineplus" else "question-source-json"),
        spec["kind"],
    ):
        raise IntegrityError("Question acquisition provenance mismatch")
    content_type = m.get("content_type", "").split(";")[0].strip()
    mime_ok = (
        content_type in ("text/xml", "application/xml")
        if spec["provider"] == "medlineplus"
        else "json" in content_type
    )
    if not mime_ok or m["byte_size"] > MAX_BYTES:
        raise IntegrityError("Question source content mismatch")
    body = vault.get(m["sha256"])
    if m["dataset_version"] == "provider-response-http-404":
        try:
            payload = json.loads(body)
            valid = (
                spec["provider"] == "openfda"
                and isinstance(payload, dict)
                and isinstance(payload.get("error"), dict)
                and payload["error"].get("code") == "NOT_FOUND"
                and "results" not in payload
            )
        except (ValueError, RecursionError):
            valid = False
        if not valid:
            raise IntegrityError("Invalid no-match provenance")
    elif m["dataset_version"] != "provider-response":
        raise IntegrityError("Unknown question response version")
    try:
        records = parse(spec, body)
        error = None
    except (ValueError, RecursionError):
        records, error = [], "source-validation-failed"
    return {
        "schema": RECEIPT_V4
        if spec["provider"] in clinical.PROVIDERS
        else RECEIPT_V3
        if spec["provider"] == DATASET
        else RECEIPT_V2
        if spec["provider"] == NASA
        else RECEIPT,
        "plan": plan,
        "job_index": index,
        "acquisition": acquisition,
        "records": records,
        "error": error,
    }


def replay(vault, ref):
    r = json.loads(vault.get(ref))
    if not isinstance(r, dict) or r.get("schema") not in (
        RECEIPT,
        RECEIPT_V2,
        RECEIPT_V3,
        RECEIPT_V4,
    ):
        raise IntegrityError("Invalid question receipt")
    rebuilt = _receipt(vault, r["plan"], r["job_index"], r["acquisition"])
    if digest(canonical(rebuilt)) != ref:
        raise IntegrityError("Question receipt does not reproduce")
    return rebuilt


def _db(vault):
    db = sqlite3.connect(vault.root / "question-research.sqlite3", timeout=5)
    db.row_factory = sqlite3.Row
    db.executescript("""PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;
      CREATE TABLE IF NOT EXISTS jobs(plan TEXT NOT NULL, idx INTEGER NOT NULL,
          attempts INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0,
          state TEXT NOT NULL DEFAULT 'PENDING', receipt TEXT, error TEXT,
          PRIMARY KEY(plan,idx));
      CREATE TABLE IF NOT EXISTS cooldown(provider TEXT PRIMARY KEY, due REAL NOT NULL);
    """)
    return db


@contextmanager
def _lock(vault):
    if os.name != "posix":
        raise ValueError("Question runner requires POSIX or WSL")
    import fcntl

    fd = os.open(
        vault.root / ".question-research.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
    )
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Question research runner is active") from exc
        yield
    finally:
        os.close(fd)


def _download(spec, timeout, fetcher):
    started = utc()
    return started, *fetcher(spec, timeout)


def run(
    vault,
    ref,
    *,
    limit=MAX_JOBS,
    timeout=15,
    fetcher=fetch,
    clock=time.time,
    archive_bytes=MAX_TOTAL_BYTES,
):
    if (
        type(limit) is not int
        or not 1 <= limit <= MAX_JOBS
        or type(timeout) is not int
        or not 2 <= timeout <= 30
        or type(archive_bytes) is not int
        or archive_bytes <= 0
    ):
        raise ValueError("Invalid question acquisition budget")
    p = load_plan(vault, ref)
    with _lock(vault), closing(_db(vault)) as db:
        with db:
            db.executemany(
                "INSERT OR IGNORE INTO jobs(plan,idx) VALUES(?,?)",
                [(ref, i) for i in range(len(p["jobs"]))],
            )
        # Validate the durable prefix before making new network requests.
        status(vault, ref, db=db)
        # At most one in-flight request per provider; SQLite and Vault writes
        # stay on the runner thread, preserving each completed response.
        with ThreadPoolExecutor(max_workers=len(ALL_PROVIDERS)) as pool:
            remaining = limit
            while remaining > 0:
                available = {}
                for row in db.execute(
                    "SELECT * FROM jobs WHERE plan=? AND state='PENDING' AND due<=? ORDER BY idx",
                    (ref, clock()),
                ):
                    provider = p["jobs"][row["idx"]]["provider"]
                    cd = db.execute(
                        "SELECT due FROM cooldown WHERE provider=?", (provider,)
                    ).fetchone()
                    if provider not in available and (cd is None or cd["due"] <= clock()):
                        available[provider] = row
                if not available:
                    break
                available = dict(list(available.items())[:remaining])
                remaining -= len(available)
                with db:
                    for provider in available:
                        db.execute(
                            "INSERT INTO cooldown VALUES(?,?) ON CONFLICT(provider) DO UPDATE SET due=max(due,excluded.due)",
                            (provider, clock() + 2),
                        )
                futures = {
                    pool.submit(_download, p["jobs"][row["idx"]], timeout, fetcher): row
                    for row in available.values()
                }
                for future in as_completed(futures):
                    row = futures[future]
                    idx, attempts = row["idx"], row["attempts"] + 1
                    spec = p["jobs"][idx]
                    receipt, due, error = None, 0, None
                    try:
                        started, body, headers = future.result()
                        acquisition = _archive(vault, spec, body, headers, started, archive_bytes)
                        rebuilt = _receipt(vault, ref, idx, acquisition)
                        receipt = vault.put(canonical(rebuilt))
                        error = rebuilt["error"]
                        state = "FAILED" if error else "COMPLETE"
                    except FetchError as exc:
                        error = exc.code
                        due = clock() + max(2**attempts, exc.retry_after or 0)
                        state = "PENDING" if exc.retryable and attempts < MAX_ATTEMPTS else "FAILED"
                        if exc.retryable:
                            with db:
                                db.execute(
                                    "INSERT INTO cooldown VALUES(?,?) ON CONFLICT(provider) DO UPDATE SET due=max(due,excluded.due)",
                                    (spec["provider"], due),
                                )
                    except (OSError, ValueError) as exc:
                        # A storage/provenance failure is not a source no-match.
                        # Let independent completed futures checkpoint normally.
                        state, due = (
                            ("PENDING" if attempts < MAX_ATTEMPTS else "FAILED"),
                            clock() + 2**attempts,
                        )
                        error = (
                            "archive-integrity-failed"
                            if isinstance(exc, IntegrityError)
                            else "archive-resource-failed"
                        )
                    with db:
                        db.execute(
                            "UPDATE jobs SET attempts=?,state=?,due=?,receipt=?,error=? WHERE plan=? AND idx=?",
                            (attempts, state, due, receipt, error, ref, idx),
                        )
        return status(vault, ref, db=db)


def status(vault, ref, db=None):
    p = load_plan(vault, ref)
    if db is None:
        with closing(_db(vault)) as own:
            return status(vault, ref, own)
    runs = {r["idx"]: r for r in db.execute("SELECT * FROM jobs WHERE plan=?", (ref,))}
    if any(type(i) is not int or not 0 <= i < len(p["jobs"]) for i in runs):
        raise IntegrityError("Question checkpoint has unexpected job index")
    results = []
    for idx, spec in enumerate(p["jobs"]):
        row = runs.get(idx)
        receipt = row["receipt"] if row else None
        records = []
        if row and (
            row["state"] not in ("PENDING", "COMPLETE", "FAILED")
            or type(row["attempts"]) is not int
            or not 0 <= row["attempts"] <= MAX_ATTEMPTS
            or type(row["due"]) not in (float, int)
            or not math.isfinite(row["due"])
            or row["due"] < 0
            or (row["state"] == "PENDING" and row["attempts"] == MAX_ATTEMPTS)
            or (row["state"] != "PENDING" and row["attempts"] < 1)
            or (row["state"] == "COMPLETE" and (not receipt or row["error"] is not None))
            or (row["state"] == "PENDING" and receipt)
            or (row["state"] == "FAILED" and not row["error"])
        ):
            raise IntegrityError("Invalid question checkpoint")
        if receipt:
            rebuilt = replay(vault, receipt)
            if (rebuilt["plan"], rebuilt["job_index"]) != (ref, idx):
                raise IntegrityError("Question checkpoint points to different job")
            if row["error"] != rebuilt["error"] or row["state"] != (
                "FAILED" if rebuilt["error"] else "COMPLETE"
            ):
                raise IntegrityError("Question checkpoint contradicts replay")
            records = rebuilt["records"]
        cd = db.execute("SELECT due FROM cooldown WHERE provider=?", (spec["provider"],)).fetchone()
        retry_at = max(row["due"] if row else 0, cd["due"] if cd else 0)
        results.append(
            {
                **spec,
                "state": row["state"] if row else "PENDING",
                "attempts": row["attempts"] if row else 0,
                "receipt": receipt,
                "retry_not_before_unix": retry_at
                if (not row or row["state"] == "PENDING")
                else None,
                "records": records,
                "outcome": (
                    ("RECORDS_FOUND" if records else "NO_MATCH")
                    if row and row["state"] == "COMPLETE"
                    else (row["state"] if row else "PENDING")
                ),
                "error": row["error"] if row else None,
            }
        )
    entities = []
    for term in p["candidates"]:
        jobs = [r for r in results if r["term"] == term]
        exact = {
            (r["provider"], rec["identity"])
            for r in jobs
            for rec in r["records"]
            if rec["match"] == "EXACT_NAME"
        }
        nasa_names = {
            (
                rec["match"],
                rec["identity"] if rec["match"] == "EXACT_PLANET_NAME" else rec["host_name"],
            )
            for r in jobs
            if r["provider"] == NASA
            for rec in r["records"]
        }
        pending = any(r["state"] == "PENDING" for r in jobs)
        if len(exact) + len(nasa_names) > 1:
            state = "AMBIGUOUS_REGISTRY_MATCHES"
        elif len(nasa_names) == 1:
            match, _ = next(iter(nasa_names))
            state = match + "_CANDIDATE"
        elif len(exact) == 1:
            state = "EXACT_REGISTRY_NAME_CANDIDATE"
        elif pending:
            state = "UNRESOLVED_PENDING"
        else:
            state = "UNRESOLVED_INSUFFICIENT_EVIDENCE"
        entities.append({"candidate": term, "state": state})
    return {
        "plan": ref,
        "question": p["question"],
        "entities": entities,
        "jobs": results,
        "complete": all(r["state"] != "PENDING" for r in results),
        "scope": SCOPE
        + (
            " NASA default literature-catalogue parameter values are not independent raw observations;"
            " catalogue parameters can be model-derived and are not independent Kepler-law validation."
            if any(j["provider"] == NASA for j in p["jobs"])
            else ""
        ),
        "scientific_verdict": "INSUFFICIENT_EVIDENCE_FOR_RELATIONSHIP",
        **(
            {
                "clinical_search": {
                    "scope": clinical.SCOPE,
                    "jobs": [r for r in results if r["provider"] in clinical.PROVIDERS],
                }
            }
            if p["schema"] == PLAN_V4
            else {}
        ),
        **(
            {
                "dataset_search": {
                    "scope": "Registry metadata leads only; underlying measurements not acquired or validated. DOI versions may refer to the same dataset.",
                    "jobs": [r for r in results if r["provider"] == DATASET],
                }
            }
            if p["schema"] == PLAN_V3
            else {}
        ),
    }
