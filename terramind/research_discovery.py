"""BARSACK's independent, gap-directed public scientific reference discovery.

This worker discovers reference records; it neither executes retrieved content
nor converts search results into demonstrated scientific or clinical facts.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from . import catalog, knowledge
from .online_research import FetchError, retry_seconds
from .vault import IntegrityError, Vault, VaultBusyError, canonical, digest

ENDPOINT = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
SCHEMA = "terramind.reference-discovery.v1"
LIMIT = 1024 * 1024
MAX_PAGES = 6
SCOPE = "Reference discovery only; metadata and educational references are not empirical observations or clinical proof."
# Operator-reviewed search families. No remote text can introduce new queries,
# URLs, experimental commands, credentials, or requests for personal records.
FAMILIES = {
    "hiv_biology": (
        'TITLE_ABS:"HIV education" OR TITLE_ABS:"HIV awareness"',
        'TITLE_ABS:"HIV" AND TITLE_ABS:"public health"',
    ),
    "cancer_biology": (
        'TITLE_ABS:"cancer epidemiology"',
        'TITLE_ABS:"cancer prevention" AND TITLE_ABS:"population"',
    ),
    "clinical_evidence": ('TITLE_ABS:"clinical evidence" AND TITLE_ABS:"systematic review"',),
    "public_health_coverage": ('TITLE_ABS:"HIV treatment coverage"',),
    "comparative_observations": (
        'TITLE_ABS:"comparative longevity" OR TITLE_ABS:"animal longevity"',
    ),
    "validated_cell_repair": ('TITLE_ABS:"tissue regeneration" AND TITLE_ABS:"systematic review"',),
    "independent_measurements": (
        'TITLE_ABS:"measurement uncertainty" AND TITLE_ABS:"reproducibility"',
    ),
    "cosmic_observations": (
        'TITLE_ABS:"astronomical observation" OR TITLE_ABS:"stellar photometry"',
    ),
    "ocean_temperature": ('TITLE_ABS:"sea surface temperature" AND TITLE_ABS:"validation"',),
    "weather_observations": ('TITLE_ABS:"weather observations" AND TITLE_ABS:"validation"',),
    "biodiversity_observations": (
        'TITLE_ABS:"biodiversity monitoring" AND TITLE_ABS:"observations"',
    ),
    "abstract_biology_model": ('TITLE_ABS:"systems biology" AND TITLE_ABS:"model validation"',),
    "formal_math": ('TITLE_ABS:"formal proof" AND TITLE_ABS:"verification"',),
    "algorithm_correctness": ('TITLE_ABS:"algorithm verification" OR TITLE_ABS:"formal methods"',),
    "physical_model": ('TITLE_ABS:"physical model" AND TITLE_ABS:"validation"',),
    "ocean_model": ('TITLE_ABS:"ocean circulation" AND TITLE_ABS:"model validation"',),
    "orbital_model": ('TITLE_ABS:"celestial mechanics" AND TITLE_ABS:"validation"',),
    "earth_energy_model": ('TITLE_ABS:"Earth energy balance" AND TITLE_ABS:"observations"',),
    "plant_water_model": ('TITLE_ABS:"plant water" AND TITLE_ABS:"model validation"',),
    "ecosystem_model": ('TITLE_ABS:"ecosystem model" AND TITLE_ABS:"validation"',),
    "solar_activity": ('TITLE_ABS:"solar activity" AND TITLE_ABS:"observations"',),
    "earthquake_observations": ('TITLE_ABS:"earthquake observations" AND TITLE_ABS:"uncertainty"',),
    "coastal_water_level": ('TITLE_ABS:"coastal water level" AND TITLE_ABS:"observations"',),
    "materials_model": ('TITLE_ABS:"materials discovery" AND TITLE_ABS:"reproducibility"',),
}
REFERENCES = {
    "hiv_biology": "https://hivinfo.nih.gov/understanding-hiv/fact-sheets/hiv-and-aids-basics",
    "cancer_biology": "https://www.cancer.gov/about-cancer/understanding/what-is-cancer",
}


def request_spec(topic, step, anchor_year=None):
    if anchor_year is None:
        anchor_year = datetime.now(timezone.utc).year
    if type(anchor_year) is not int or not 1900 <= anchor_year <= 2200:
        raise ValueError("Invalid search year")
    if topic not in FAMILIES or type(step) is not int or step < 0:
        raise ValueError("Unknown topic or invalid discovery step")
    if topic in REFERENCES and step == 0:
        return {
            "topic": topic,
            "step": step,
            "anchor_year": anchor_year,
            "provider": "NIH-NCI-reference",
            "url": REFERENCES[topic],
            "kind": "reference-html",
        }
    position = step - int(topic in REFERENCES)
    queries = FAMILIES[topic]
    family = queries[position % len(queries)]
    # Rotate a bounded window across years; results are deliberately sampled,
    # never claimed exhaustive. Date and query are encoded, not remote strings.
    year = anchor_year - (position // len(queries)) % 10
    query = f"({family}) AND SRC:MED AND FIRST_PDATE:[{year}-01-01 TO {year}-12-31]"
    url = (
        ENDPOINT
        + "?"
        + urlencode({"query": query, "format": "json", "resultType": "lite", "pageSize": "10"})
    )
    return {
        "topic": topic,
        "step": step,
        "anchor_year": anchor_year,
        "provider": "Europe-PMC",
        "url": url,
        "kind": "catalog-json",
    }


class ReferenceHTML(HTMLParser):
    """Extract a bounded reference outline from the first main element only."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.main = False
        self.finished = False
        self.article_depth = 0
        self.skip_depth = 0
        self.capture = None
        self.parts = []
        self.headings = []
        self.description = ""
        self.paragraphs = []
        self.current_heading = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "main" and not self.finished:
            self.main = True
        if tag == "article" and self.main:
            self.article_depth += 1
        if tag in ("nav", "aside", "footer") and self.main:
            self.skip_depth += 1
        if tag == "meta" and attrs.get("name", "").lower() == "description":
            self.description = attrs.get("content", "")
        if (
            self.main
            and self.article_depth
            and not self.skip_depth
            and self.capture is None
            and tag in ("h1", "h2", "p")
        ):
            self.capture = tag
            self.parts = []

    def handle_endtag(self, tag):
        if tag == self.capture:
            text = clean(" ".join(self.parts), 500)
            if tag in ("h1", "h2") and text:
                self.current_heading = text
                if len(self.headings) < 30:
                    self.headings.append(text)
            elif tag == "p" and text and len(self.paragraphs) < 12 and self.current_heading:
                self.paragraphs.append({"heading": self.current_heading, "text": text})
            self.capture = None
        if tag == "article" and self.article_depth:
            self.article_depth -= 1
        if tag in ("nav", "aside", "footer") and self.skip_depth:
            self.skip_depth -= 1
        if tag == "main":
            self.main = False
            self.finished = True

    def handle_data(self, data):
        if self.capture:
            self.parts.append(data)


def clean(value, size):
    if not isinstance(value, str):
        raise IntegrityError("Malformed reference metadata")
    return " ".join(value.split())[:size]


def parse(spec, body):
    if not isinstance(body, bytes) or not 0 < len(body) <= LIMIT:
        raise IntegrityError("Reference response size out of bounds")
    if spec["kind"] == "reference-html":
        parser = ReferenceHTML()
        parser.feed(body.decode("utf-8", errors="strict"))
        title = parser.headings[0] if parser.headings else ""
        expected_title = "HIV" if spec["topic"] == "hiv_biology" else "cancer"
        if (
            not title
            or not parser.paragraphs
            or not re.search(expected_title, title, re.IGNORECASE)
        ):
            raise IntegrityError("Unexpected reference page")
        return {
            "records": [
                {
                    "identity": spec["url"],
                    "title": title,
                    "kind": "EDUCATIONAL_REFERENCE",
                    "description": clean(parser.description, 500),
                    "headings": parser.headings,
                    "reference_excerpt_count": len(parser.paragraphs),
                }
            ],
            "reference_excerpts": parser.paragraphs,
            "more": False,
        }
    obj = json.loads(body)
    if not isinstance(obj, dict) or type(obj.get("hitCount")) is not int or obj["hitCount"] < 0:
        raise IntegrityError("Invalid reference catalogue")
    block = obj.get("resultList")
    rows = block.get("result") if isinstance(block, dict) else None
    if not isinstance(rows, list) or len(rows) > 10 or obj["hitCount"] < len(rows):
        raise IntegrityError("Malformed result page")
    records = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("source") != "MED":
            raise IntegrityError("Unexpected literature source")
        pmid = row.get("id")
        if not isinstance(pmid, str) or not re.fullmatch(r"[1-9][0-9]{0,11}", pmid):
            raise IntegrityError("Invalid PubMed identity")
        if pmid in seen:
            raise IntegrityError("Duplicate literature identity")
        seen.add(pmid)
        title = clean(row.get("title"), 600)
        if not title:
            raise IntegrityError("Missing reference title")
        records.append(
            {
                "identity": "PMID:" + pmid,
                "title": title,
                "kind": "PUBLICATION_METADATA",
                "year": clean(str(row.get("pubYear", "")), 8),
                "doi": clean(row.get("doi", ""), 250),
            }
        )
    return {
        "records": records,
        "more": obj["hitCount"] > len(records),
        "hit_count": obj["hitCount"],
    }


def fetch(spec, timeout=15):
    # Reconstruct exact approved URL and content type. No redirect, cookies,
    # authentication, external link following, or processing of page instructions.
    if (
        spec != request_spec(spec["topic"], spec["step"], spec["anchor_year"])
        or not 1 <= timeout <= 60
    ):
        raise ValueError("Unapproved source request")
    expected = "text/html" if spec["kind"] == "reference-html" else "application/json"
    req = Request(
        spec["url"],
        headers={
            "User-Agent": "TerraMind/0.2 bounded research discovery",
            "Accept": expected,
            "Accept-Encoding": "identity",
        },
    )
    try:
        with build_opener(catalog.NoRedirect()).open(req, timeout=timeout) as reply:
            if (
                reply.status != 200
                or reply.geturl() != spec["url"]
                or reply.headers.get_content_type() != expected
                or reply.headers.get("Content-Encoding", "identity") != "identity"
            ):
                raise FetchError("unexpected-response")
            body = reply.read(LIMIT + 1)
            if not 0 < len(body) <= LIMIT:
                raise FetchError("response-size")
            return body, expected
    except HTTPError as exc:
        raise FetchError(
            f"http-{exc.code}",
            exc.code in (408, 429, 500, 502, 503, 504),
            retry_seconds(exc.headers.get("Retry-After")),
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise FetchError("transport", True) from exc


def retain(vault, spec, body, content_type, max_bytes):
    parsed = parse(spec, body)
    expected = "text/html" if spec["kind"] == "reference-html" else "application/json"
    if content_type != expected:
        raise IntegrityError("Incorrect reference content type")
    stamp = catalog.utc()
    manifest = {
        "schema": "terramind.acquisition.v1",
        "acquisition_id": uuid.uuid4().hex,
        "started_at": stamp,
        "acquired_at": stamp,
        "origin": "https",
        "metadata_origin": "operator_supplied",
        "source_uri": spec["url"],
        "provider": spec["provider"],
        "dataset_version": "unknown",
        "format": spec["kind"],
        "rights": "source-terms-review-required",
        "processing_level": "reference-discovery-only",
        "content_type": content_type,
        "etag": "",
        "last_modified": "",
        "expected_sha256": None,
        "byte_size": len(body),
        "sha256": digest(body),
    }
    page = vault.publish_bounded_acquisition(body, manifest, max_bytes)
    report = {"schema": SCHEMA, "spec": spec, "page": page, "result": parsed, "scope": SCOPE}
    addr = vault.put(canonical(report))
    if replay(vault, addr) != report:
        raise IntegrityError("Reference replay mismatch")
    return addr, report


def replay(vault, address):
    report = json.loads(vault.get(address))
    if not isinstance(report, dict) or report.get("schema") != SCHEMA:
        raise IntegrityError("Not a reference receipt")
    spec = report["spec"]
    if spec != request_spec(spec["topic"], spec["step"], spec["anchor_year"]):
        raise IntegrityError("Unapproved archived request")
    m = vault.verify(report["page"])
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
        spec["kind"],
        "reference-discovery-only",
    ):
        raise IntegrityError("Reference acquisition identity mismatch")
    expect_type = "text/html" if spec["kind"] == "reference-html" else "application/json"
    if m.get("content_type") != expect_type:
        raise IntegrityError("Reference acquisition media mismatch")
    rebuilt = {
        "schema": SCHEMA,
        "spec": spec,
        "page": report["page"],
        "result": parse(spec, vault.get(m["sha256"])),
        "scope": SCOPE,
    }
    if digest(canonical(rebuilt)) != address:
        raise IntegrityError("Reference report replay differs")
    return rebuilt


def database(root):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.is_symlink() or root.stat().st_mode & 0o077:
        raise IntegrityError("Reference vault must be private")
    db = sqlite3.connect(root / "reference-discovery.sqlite3", timeout=5)
    db.row_factory = sqlite3.Row
    db.executescript("""PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;
    CREATE TABLE IF NOT EXISTS lane(topic TEXT PRIMARY KEY,step INT NOT NULL DEFAULT 0,due REAL NOT NULL DEFAULT 0,attempts INT NOT NULL DEFAULT 0,reason TEXT);
    CREATE TABLE IF NOT EXISTS page(topic TEXT NOT NULL,step INT NOT NULL,address TEXT NOT NULL,PRIMARY KEY(topic,step));
    CREATE TABLE IF NOT EXISTS provider(name TEXT PRIMARY KEY,due REAL NOT NULL);""")
    return db


@contextmanager
def lock(root):
    import fcntl

    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.is_symlink() or root.stat().st_mode & 0o077:
        raise IntegrityError("Reference vault must be private")
    fd = os.open(root / ".discovery.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def gap_topics(knowledge_root):
    if knowledge_root is None:
        return set(FAMILIES)
    with closing(knowledge.open_db(knowledge_root)) as db:
        stats = knowledge.coverage(db, Vault(knowledge_root))
    return {g["topic"] for g in stats["gaps"]} & FAMILIES.keys()


def status(root, topic=None):
    vault = Vault(root)
    with closing(database(root)) as db:
        rows = db.execute("SELECT * FROM page ORDER BY topic,step").fetchall()
        out = {}
        for row in rows:
            if topic is not None and row["topic"] != topic:
                continue
            report = replay(vault, row["address"])
            if (row["topic"], row["step"]) != (report["spec"]["topic"], report["spec"]["step"]):
                raise IntegrityError("Reference index mismatch")
            group = out.setdefault(
                row["topic"], {"pages": 0, "records": {}, "more_pages": 0, "receipt_refs": []}
            )
            group["pages"] += 1
            if len(group["receipt_refs"]) < 20:
                group["receipt_refs"].append(row["address"])
            group["more_pages"] += int(report["result"]["more"])
            for record in report["result"]["records"]:
                group["records"][record["identity"]] = record
        return {
            "scope": SCOPE,
            "topics": {
                t: {
                    "pages": g["pages"],
                    "unique_references": len(g["records"]),
                    "more_pages": g["more_pages"],
                    "receipt_refs": g["receipt_refs"],
                    "references": list(g["records"].values())[:20],
                    "status": "REFERENCES_FOUND_NOT_VALIDATED_EVIDENCE"
                    if g["records"]
                    else "NO_REFERENCE_MATCH_IN_SAMPLED_PAGES",
                }
                for t, g in out.items()
            },
            "lanes": [dict(x) for x in db.execute("SELECT * FROM lane ORDER BY topic")],
        }


def advance(
    root,
    knowledge_root=None,
    *,
    topics=None,
    budget=3,
    timeout=15,
    max_bytes=128 * 1024**2,
    fetcher=fetch,
    clock=time.time,
    stopped=lambda: False,
):
    allowed = set(FAMILIES) if topics is None else set(topics)
    if (
        not allowed <= FAMILIES.keys()
        or not allowed
        or type(budget) is not int
        or not 1 <= budget <= MAX_PAGES
        or max_bytes < 4 * LIMIT
    ):
        raise ValueError("Invalid discovery budget or topics")
    gaps = gap_topics(knowledge_root)
    with lock(root), closing(database(root)) as db:
        with db:
            db.executemany(
                "INSERT OR IGNORE INTO lane(topic) VALUES(?)", [(t,) for t in sorted(allowed)]
            )
        rows = db.execute(
            "SELECT * FROM lane WHERE due<=? ORDER BY due,topic", (clock(),)
        ).fetchall()
        # Gaps before covered topics; all due lanes eventually rotate because
        # successful requests move their next due time forward.
        rows.sort(
            key=lambda r: (
                r["step"] != 0,
                r["topic"] not in gaps,
                r["topic"] not in REFERENCES,
                r["due"],
                r["topic"],
            )
        )
        results = []
        for row in rows:
            if stopped() or len(results) >= budget:
                break
            topic = row["topic"]
            if topic not in allowed:
                continue
            spec = request_spec(
                topic, row["step"], datetime.fromtimestamp(clock(), timezone.utc).year
            )
            provider = db.execute(
                "SELECT due FROM provider WHERE name=?", (spec["provider"],)
            ).fetchone()
            if provider is not None and provider["due"] > clock():
                continue
            # Leave archive capacity for page + receipt + SQLite overhead.
            if (
                sum(p.stat().st_size for p in root.rglob("*") if p.is_file() and not p.is_symlink())
                + 3 * LIMIT
                > max_bytes
            ):
                break
            try:
                body, mime = fetcher(spec, timeout=timeout)
                addr, report = retain(Vault(root), spec, body, mime, max_bytes - LIMIT)
            except VaultBusyError:
                with db:
                    db.execute(
                        "UPDATE lane SET due=?,reason=? WHERE topic=?",
                        (clock() + 60, "vault-busy", topic),
                    )
                results.append({"topic": topic, "error": "vault-busy"})
            except (FetchError, ValueError, OSError, KeyError, TypeError, RecursionError) as exc:
                at = clock()
                attempts = row["attempts"] + 1
                code = exc.code if isinstance(exc, FetchError) else "invalid-reference"
                delay = max(900 * 2 ** min(attempts, 6), getattr(exc, "retry_after", 0))
                with db:
                    db.execute(
                        "UPDATE lane SET due=?,attempts=?,reason=? WHERE topic=?",
                        (at + delay, attempts, code, topic),
                    )
                    if code == "http-429":
                        db.execute(
                            "INSERT INTO provider VALUES(?,?) ON CONFLICT(name) DO UPDATE SET due=max(due,excluded.due)",
                            (spec["provider"], at + delay),
                        )
                results.append({"topic": topic, "error": code})
            else:
                with db:
                    db.execute("INSERT INTO page VALUES(?,?,?)", (topic, row["step"], addr))
                    db.execute(
                        "UPDATE lane SET step=step+1,due=?,attempts=0,reason=NULL WHERE topic=?",
                        (clock() + 3600, topic),
                    )
                results.append(
                    {
                        "topic": topic,
                        "receipt": addr,
                        "references": len(report["result"]["records"]),
                        "more": report["result"]["more"],
                        "status": "REFERENCES_FOUND_NOT_VALIDATED_EVIDENCE"
                        if report["result"]["records"]
                        else "NO_REFERENCE_MATCH_ON_PAGE",
                    }
                )
        return results


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vault", type=Path, required=True)
    p.add_argument("--knowledge-vault", type=Path)
    p.add_argument("--topics", nargs="+", choices=sorted(FAMILIES))
    p.add_argument("--once", action="store_true")
    p.add_argument("--status", action="store_true")
    p.add_argument("--query", choices=sorted(FAMILIES))
    p.add_argument("--replay")
    p.add_argument("--budget", type=int, default=3)
    p.add_argument("--poll", type=int, default=60)
    a = p.parse_args(argv)
    os.umask(0o077)
    if a.replay:
        print(json.dumps(replay(Vault(a.vault), a.replay), indent=2))
        return
    if a.status or a.query:
        print(json.dumps(status(a.vault, a.query), indent=2))
        return
    if not 30 <= a.poll <= 3600:
        p.error("poll must be 30–3600 seconds")
    stop = False

    def halt(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, halt)
    signal.signal(signal.SIGINT, halt)
    while not stop:
        try:
            results = advance(
                a.vault,
                a.knowledge_vault,
                topics=a.topics,
                budget=a.budget,
                stopped=lambda: stop,
            )
            if not stop:
                from .health_question import retry_pending

                results.extend(
                    {"kind": "health-question-retry", **r} for r in retry_pending(a.vault)
                )
            print(json.dumps(results), flush=True)
        except (BlockingIOError, sqlite3.OperationalError):
            print("reference discovery deferred: local worker busy", flush=True)
        if a.once:
            return
        for _ in range(a.poll):
            if stop:
                break
            time.sleep(1)


if __name__ == "__main__":
    main()
