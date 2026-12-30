"""Question-triggered consumer health reference discovery, not clinical advice.

An unfamiliar health topic triggers a bounded official-source lookup instead of
pretending it is already in BARSACK's measured-evidence inventory. Only neutral
health-topic keywords reach NLM; remote content is inert data.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener
from xml.etree import ElementTree

from . import catalog, research_discovery
from .online_research import FetchError, retry_seconds
from .vault import IntegrityError, Vault, canonical, digest

ENDPOINT = "https://wsearch.nlm.nih.gov/ws/query"
LIMIT = 512 * 1024
SCHEMA = "terramind.health-question-reference.v1"
SCOPE = "MedlinePlus consumer health reference material; not independent clinical evidence, medical advice, or a TerraMind cure discovery."
TTL = 86400
STOP = {
    "what",
    "is",
    "about",
    "the",
    "and",
    "its",
    "it",
    "s",
    "cure",
    "cures",
    "curable",
    "cured",
    "treatment",
    "treat",
    "treating",
    "how",
    "can",
    "be",
    "are",
    "do",
    "does",
    "did",
    "you",
    "your",
    "know",
    "tell",
    "me",
    "find",
    "look",
    "up",
    "information",
    "on",
    "please",
    "explain",
    "ask",
    "for",
    "of",
    "a",
    "an",
    "to",
}
BLOCK = {
    "make",
    "build",
    "weapon",
    "synthesize",
    "modify",
    "engineer",
    "exploit",
    "evade",
    "bypass",
    "increase",
    "optimize",
    "infect",
    "poison",
    "lethal",
    "kill",
    "dosing",
    "dose",
    "dosage",
    "protocol",
}


def keywords(question):
    if (
        not isinstance(question, str)
        or len(question) > 160
        or any(x in question for x in ("@", "://", "\n", "\r"))
    ):
        raise ValueError(
            "Ask using public health-topic keywords, not private or identifying information"
        )
    words = re.findall(r"[a-z]+(?:-[a-z0-9]+)?|[0-9]+", question.lower())
    if any(w in BLOCK for w in words) or any(w.isdigit() and len(w) > 2 for w in words):
        raise ValueError("Use a non-operational public health topic or general disease question")
    words = [w for w in words if w not in STOP]
    if not 1 <= len(words) <= 6:
        raise ValueError("Select one short public health topic")
    return " ".join(words)


def spec_for(term, mode="all"):
    if mode not in ("brief", "all") or keywords(term) != term:
        raise ValueError("Unnormalized health topic")
    return {
        "term": term,
        "url": ENDPOINT
        + "?"
        + urlencode(
            {
                "db": "healthTopics",
                "term": term,
                "retmax": "3",
                "rettype": mode,
                "tool": "TerraMind",
            }
        ),
        "provider": "MedlinePlus-NLM",
    }


def approved_spec(spec):
    return spec in (spec_for(spec["term"], "brief"), spec_for(spec["term"], "all"))


def official_resources(doc):
    out = []
    allowed = {
        "www.cdc.gov",
        "cdc.gov",
        "www.who.int",
        "who.int",
        "medlineplus.gov",
        "www.nih.gov",
        "www.niaid.nih.gov",
        "www.cancer.gov",
        "hivinfo.nih.gov",
    }
    categories = {
        "Treatments and Therapies",
        "Diagnosis and Tests",
        "Prevention and Risk Factors",
        "Statistics and Research",
    }
    for site in doc.findall("./content[@name='healthTopic']/health-topic/site"):
        category = site.findtext("information-category") or ""
        url = site.get("url", "")
        u = urlsplit(url)
        title = plain(site.get("title"), 240)
        if (
            category not in categories
            or not title
            or not 0 < len(url) <= 500
            or u.scheme != "https"
            or u.netloc not in allowed
            or u.query
            or u.fragment
            or not u.path
            or ".." in u.path
        ):
            continue
        out.append({"title": title, "url": url, "category": category})
    out.sort(key=lambda x: (x["category"] != "Treatments and Therapies", x["category"], x["url"]))
    return out[:8]


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skipped = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skipped += 1
        elif tag in ("p", "li", "br", "div"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skipped:
            self.skipped -= 1
        elif tag in ("p", "li", "div"):
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.skipped:
            self.parts.append(data)


def plain(text, limit):
    parser = PlainText()
    parser.feed(text or "")
    return " ".join("".join(parser.parts).split())[:limit]


def parse(spec, body):
    if (
        not isinstance(body, bytes)
        or not 0 < len(body) <= LIMIT
        or re.search(rb"<!\s*(DOCTYPE|ENTITY)", body, re.IGNORECASE)
        or b"\x00" in body
    ):
        raise IntegrityError("Unsafe or oversized health reference XML")
    root = ElementTree.fromstring(body)
    if root.tag != "nlmSearchResult" or root.findtext("term") != spec["term"]:
        raise IntegrityError("Response is not bound to the requested health topic")
    try:
        count = int(root.findtext("count"))
    except (ValueError, TypeError) as exc:
        raise IntegrityError("Malformed health reference result count") from exc
    docs = root.findall("./list/document")
    if count < 0 or len(docs) > 3 or count < len(docs):
        raise IntegrityError("Invalid health reference page bounds")
    records = []
    seen = set()
    for doc in docs:
        url = doc.get("url", "")
        u = urlsplit(url)
        if (
            u.scheme != "https"
            or u.netloc != "medlineplus.gov"
            or u.query
            or u.fragment
            or not re.fullmatch(r"/[a-z0-9-]+\.html", u.path)
        ):
            raise IntegrityError("Health reference has unexpected publisher")
        if url in seen:
            raise IntegrityError("Duplicate health reference")
        seen.add(url)
        fields = {}
        for c in doc.findall("content"):
            fields.setdefault(c.get("name", ""), []).append(plain(c.text, 2500))
        title = (fields.get("title") or [""])[0]
        summary = (fields.get("FullSummary") or [""])[0]
        if not title:
            raise IntegrityError("Health reference has no title")
        aliases = fields.get("mesh", []) + fields.get("altTitle", [])
        exact = spec["term"].casefold() in {title.casefold(), *(x.casefold() for x in aliases)}
        record = {
            "title": title,
            "url": url,
            "summary": summary,
            "exact_topic_match": exact,
            "attribution": "MedlinePlus, National Library of Medicine",
        }
        if spec == spec_for(spec["term"], "all"):
            record["official_resources"] = official_resources(doc)
        records.append(record)
    return {"count": count, "more": count > len(records), "records": records}


def fetch(spec, timeout=15):
    if not approved_spec(spec) or not 1 <= timeout <= 60:
        raise ValueError("Unapproved public health request")
    req = Request(
        spec["url"],
        headers={
            "User-Agent": "TerraMind/0.2 health reference",
            "Accept": "text/xml, application/xml",
            "Accept-Encoding": "identity",
        },
    )
    try:
        with build_opener(catalog.NoRedirect()).open(req, timeout=timeout) as r:
            if (
                r.status != 200
                or r.geturl() != spec["url"]
                or r.headers.get_content_type() not in ("text/xml", "application/xml")
                or r.headers.get("Content-Encoding", "identity") != "identity"
            ):
                raise FetchError("unexpected-response")
            b = r.read(LIMIT + 1)
            if not 0 < len(b) <= LIMIT:
                raise FetchError("response-size")
            return b, r.headers.get_content_type()
    except HTTPError as exc:
        raise FetchError(
            f"http-{exc.code}",
            exc.code in (408, 429, 500, 502, 503, 504),
            retry_seconds(exc.headers.get("Retry-After")),
        ) from exc
    except (URLError, OSError, TimeoutError) as exc:
        raise FetchError("transport", True) from exc


def retain(vault, spec, body, mime, max_bytes):
    if not approved_spec(spec) or mime not in ("text/xml", "application/xml"):
        raise IntegrityError("Invalid health reference source")
    parsed = parse(spec, body)
    stamp = catalog.utc()
    m = {
        "schema": "terramind.acquisition.v1",
        "acquisition_id": uuid.uuid4().hex,
        "started_at": stamp,
        "acquired_at": stamp,
        "origin": "https",
        "metadata_origin": "operator_supplied",
        "source_uri": spec["url"],
        "provider": spec["provider"],
        "dataset_version": "unknown",
        "format": "health-topic-xml",
        "rights": "source-terms-review-required",
        "processing_level": "reference-discovery-only",
        "content_type": mime,
        "etag": "",
        "last_modified": "",
        "expected_sha256": None,
        "byte_size": len(body),
        "sha256": digest(body),
    }
    page = vault.publish_bounded_acquisition(body, m, max_bytes - LIMIT)
    result = {"schema": SCHEMA, "spec": spec, "page": page, "result": parsed, "scope": SCOPE}
    ref = vault.put(canonical(result))
    if replay(vault, ref) != result:
        raise IntegrityError("Health reference replay rejects receipt")
    return ref, result


def replay(vault, ref):
    r = json.loads(vault.get(ref))
    if not isinstance(r, dict) or r.get("schema") != SCHEMA or not approved_spec(r["spec"]):
        raise IntegrityError("Invalid health question receipt")
    s = r["spec"]
    m = vault.verify(r["page"])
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
        s["url"],
        s["provider"],
        "health-topic-xml",
        "reference-discovery-only",
    ) or m.get("content_type") not in ("text/xml", "application/xml"):
        raise IntegrityError("Health source identity mismatch")
    rebuilt = {
        "schema": SCHEMA,
        "spec": s,
        "page": r["page"],
        "result": parse(s, vault.get(m["sha256"])),
        "scope": SCOPE,
    }
    if digest(canonical(rebuilt)) != ref:
        raise IntegrityError("Health question replay differs")
    return rebuilt


def db_open(root):
    db = sqlite3.connect(root / "health-questions.sqlite3", timeout=5)
    db.row_factory = sqlite3.Row
    db.executescript("""PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;
    CREATE TABLE IF NOT EXISTS requests(term TEXT PRIMARY KEY,receipt TEXT,due REAL NOT NULL DEFAULT 0,attempts INT NOT NULL DEFAULT 0,error TEXT);
    CREATE TABLE IF NOT EXISTS provider(id INT PRIMARY KEY CHECK(id=1),due REAL NOT NULL);
    INSERT OR IGNORE INTO provider VALUES(1,0);""")
    return db


def answer(term, ref, record):
    matches = [r for r in record["result"]["records"] if r["exact_topic_match"]]
    summaries = []
    for row in matches:
        # Report brief and clearly attributed source background, not medical
        # instructions or a generated treatment plan. Keep the complete source
        # response separately in the private archive for review.
        sentences = re.split(r"(?<=[.!?])\s+", row["summary"])
        definition = " ".join(sentences[:2])[:300]
        relevant = next(
            (
                s
                for s in sentences
                if re.search(
                    r"\b(treat|treated|treatable|curable|cure|treatment)\b", s, re.IGNORECASE
                )
                and not re.search(r"\b\d+\s*(?:mg|milligram|dose|ml)\b", s, re.IGNORECASE)
            ),
            "",
        )
        summaries.append(
            {
                "title": row["title"],
                "url": row["url"],
                "source_background": definition,
                "source_treatment_context": relevant[:300],
                "attribution": row["attribution"],
                "official_resources": row.get("official_resources", []),
            }
        )
    return {
        "topic": term,
        "status": "PUBLIC_HEALTH_REFERENCE_FOUND" if matches else "NO_EXACT_HEALTH_TOPIC_MATCH",
        "clinical_evidence": "NOT_ESTABLISHED_BY_REFERENCE_LOOKUP",
        "reference_receipt": ref,
        "source_matches": summaries,
        "related_titles": [
            r["title"] for r in record["result"]["records"] if not r["exact_topic_match"]
        ],
        "scope": SCOPE,
    }


def _ask_locked(
    root, question, *, fetcher=fetch, clock=time.time, timeout=15, max_bytes=128 * 1024**2
):
    root = Path(root)
    term = keywords(question)
    spec = spec_for(term)
    # Share the archive writer/lock with the reference worker; question traffic
    # gets independent NLM cooldown, rather than blocking other scientific lanes.
    with research_discovery.lock(root), closing(db_open(root)) as db:
        with db:
            db.execute("INSERT OR IGNORE INTO requests(term) VALUES(?)", (term,))
        row = db.execute("SELECT * FROM requests WHERE term=?", (term,)).fetchone()
        now = clock()
        upgrade = False
        if row["receipt"] and row["due"] > now and not row["error"]:
            prior = replay(Vault(root), row["receipt"])
            if prior["spec"] == spec:
                return answer(term, row["receipt"], prior)
            upgrade = True
        if (row["due"] > now and not upgrade) or db.execute(
            "SELECT due FROM provider WHERE id=1"
        ).fetchone()[0] > now:
            return {
                "topic": term,
                "status": "REFERENCE_LOOKUP_DEFERRED",
                "scope": SCOPE,
                "reason": row["error"] or "provider-cooldown",
            }
        try:
            body, mime = fetcher(spec, timeout=timeout)
            ref, result = retain(Vault(root), spec, body, mime, max_bytes)
        except (FetchError, ValueError, OSError, ElementTree.ParseError) as exc:
            code = exc.code if isinstance(exc, FetchError) else "invalid-health-reference"
            at = clock()
            attempts = row["attempts"] + 1
            delay = max(900 * 2 ** min(attempts, 6), getattr(exc, "retry_after", 0))
            with db:
                db.execute(
                    "UPDATE requests SET due=?,attempts=?,error=? WHERE term=?",
                    (at + delay, attempts, code, term),
                )
                if code == "http-429":
                    db.execute("UPDATE provider SET due=max(due,?) WHERE id=1", (at + delay,))
            return {
                "topic": term,
                "status": "REFERENCE_LOOKUP_DEFERRED",
                "reason": code,
                "scope": SCOPE,
            }
        with db:
            db.execute(
                "UPDATE requests SET receipt=?,due=?,attempts=0,error=NULL WHERE term=?",
                (ref, clock() + TTL, term),
            )
        return answer(term, ref, result)


def ask(root, question, *, fetcher=fetch, clock=time.time, timeout=15, max_bytes=128 * 1024**2):
    term = keywords(question)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.is_symlink() or root.stat().st_mode & 0o077:
        raise IntegrityError("Health reference vault must be private")
    # A persistently queued question survives an active reference worker.
    with closing(db_open(root)) as db, db:
        db.execute("INSERT OR IGNORE INTO requests(term) VALUES(?)", (term,))
    try:
        return _ask_locked(
            root, term, fetcher=fetcher, clock=clock, timeout=timeout, max_bytes=max_bytes
        )
    except (BlockingIOError, sqlite3.OperationalError):
        return {
            "topic": term,
            "status": "REFERENCE_LOOKUP_DEFERRED",
            "reason": "local-discovery-busy",
            "scope": SCOPE,
        }


def retry_pending(root, *, budget=1, fetcher=fetch, clock=time.time):
    root = Path(root)
    if not (root / "health-questions.sqlite3").is_file():
        return []
    if root.is_symlink() or root.stat().st_mode & 0o077 or not 1 <= budget <= 3:
        raise IntegrityError("Invalid private question queue or budget")
    with closing(db_open(root)) as db:
        if db.execute("SELECT due FROM provider WHERE id=1").fetchone()[0] > clock():
            return []
        terms = [
            r[0]
            for r in db.execute(
                "SELECT term FROM requests WHERE due<=? AND (receipt IS NULL OR error IS NOT NULL) ORDER BY due,term LIMIT ?",
                (clock(), budget),
            )
        ]
    return [ask(root, t, fetcher=fetcher, clock=clock) for t in terms]
