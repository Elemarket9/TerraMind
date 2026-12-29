"""Empirical, non-clinical morphology lab with frozen retrospective holdouts.

Only named public CSV sources and their matching local-file formats are allowed.
There is no experimental intervention, biological sequence processing, or
medical inference. Exact arithmetic makes the statistical benchmark replayable.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from fractions import Fraction
from io import StringIO
import re
import ssl
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPSHandler
from http.client import HTTPException

from . import online_research as online
from .catalog import NoRedirect, utc
from .invention import address, exact_int, keys, require
from .vault import canonical, digest, IntegrityError

DATASET = "terramind.bio-lab-dataset.v1"
PLAN = "terramind.bio-lab-plan.v1"
FIT = "terramind.bio-lab-fit.v1"
REPORT = "terramind.bio-lab-report.v1"
SCHEMAS = (DATASET, PLAN, FIT, REPORT)
MAX_BYTES = 1024 * 1024
MAX_ROWS = 2000
MIN_TRAIN = 20
MIN_HOLDOUT = 10


class InsufficientEvidence(IntegrityError):
    """Valid observations cannot support the registered statistical test."""


SCOPE = "Retrospective morphology benchmark on archived observations; association only, not causation, biological intervention, clinical validity or novel discovery."


@dataclass(frozen=True)
class Source:
    url: str
    provider: str
    citation: str
    rights: str
    header: tuple[str, ...]
    traits: tuple[tuple[str, int], ...]
    labels: tuple[str, ...]
    x: str
    y: str
    split: str


SOURCES = {
    "iris": Source(
        "https://raw.githubusercontent.com/mwaskom/seaborn-data/master/iris.csv",
        "SEABORN-IRIS-MIRROR",
        "Fisher (1936), Iris, UCI DOI 10.24432/C56C76; seaborn example-data mirror.",
        "UCI source CC BY 4.0; mirror provenance and rights review required",
        ("sepal_length", "sepal_width", "petal_length", "petal_width", "species"),
        (("sepal_length", 1), ("sepal_width", 1), ("petal_length", 1), ("petal_width", 1)),
        ("setosa", "versicolor", "virginica"),
        "sepal_length",
        "petal_length",
        "hashed-measurement-group-v1",
    ),
    "penguins": Source(
        "https://raw.githubusercontent.com/allisonhorst/palmerpenguins/master/inst/extdata/penguins.csv",
        "PALMERPENGUINS",
        "Horst, Hill, Gorman (2020), palmerpenguins, DOI 10.5281/zenodo.3960218.",
        "CC0 1.0; retain dataset citation",
        (
            "species",
            "island",
            "bill_length_mm",
            "bill_depth_mm",
            "flipper_length_mm",
            "body_mass_g",
            "sex",
            "year",
        ),
        (("bill_length_mm", 1), ("bill_depth_mm", 1), ("flipper_length_mm", 0), ("body_mass_g", 0)),
        ("Adelie", "Chinstrap", "Gentoo"),
        "flipper_length_mm",
        "body_mass_g",
        "held-out-2009-v1",
    ),
}


def source(name):
    require(
        isinstance(name, str) and name in SOURCES, "Unknown approved biological observation dataset"
    )
    return SOURCES[name]


def measurement(value, places):
    if value in ("", "NA"):
        return None
    require(
        re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,4})?", value) is not None, "Invalid measurement field"
    )
    v = Fraction(value)
    require(
        0 < v <= 100000 and (v * (10**places)).denominator == 1,
        "Invalid measurement precision or bounds",
    )
    return str(v)


def parse(name, raw):
    s = source(name)
    require(
        isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES, "Biological CSV exceeds byte budget"
    )
    try:
        reader = csv.reader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        header = next(reader, [])
        require(tuple(header) == s.header, "Unexpected biological dataset columns")
        rows = []
        for cells in reader:
            require(
                len(rows) < MAX_ROWS and len(cells) == len(header),
                "Malformed or oversized biological dataset",
            )
            r = dict(zip(header, cells))
            require(r["species"] in s.labels, "Unexpected species label")
            values = {k: measurement(r[k], places) for k, places in s.traits}
            year = None
            if name == "penguins":
                require(
                    r["year"] in ("2007", "2008", "2009")
                    and r["island"] in ("Biscoe", "Dream", "Torgersen")
                    and r["sex"] in ("male", "female", "NA", ""),
                    "Unknown penguin record category or study year",
                )
                year = int(r["year"])
            rows.append(
                {"id": len(rows), "species": r["species"], "year": year, "measurements": values}
            )
    except (UnicodeError, csv.Error) as exc:
        raise ValueError("Malformed biological CSV") from exc
    require(rows, "Empty biological dataset")
    missing = {k: sum(r["measurements"][k] is None for r in rows) for k, _ in s.traits}
    signatures = [signature(r) for r in rows]
    qc = {
        "total_rows": len(rows),
        "missing_by_trait": missing,
        "incomplete_target_pairs": sum(
            r["measurements"][s.x] is None or r["measurements"][s.y] is None for r in rows
        ),
        "repeated_measurement_vectors": len(rows) - len(set(signatures)),
    }
    return rows, qc


def signature(row):
    return digest(canonical(row["measurements"]))


def fetch(name, timeout):
    s = source(name)
    request = Request(
        s.url,
        headers={
            "User-Agent": "TerraMind/1.0 (https://github.com/Elemarket9/TerraMind)",
            "Accept": "text/csv,text/plain,application/octet-stream",
            "Accept-Encoding": "identity",
        },
    )
    started = time.monotonic()
    try:
        with build_opener(NoRedirect(), HTTPSHandler(context=ssl.create_default_context())).open(
            request, timeout=timeout
        ) as r:
            if r.status != 200 or r.geturl() != s.url:
                raise online.FetchError("unexpected-response")
            if (
                r.headers.get_content_type()
                not in ("text/csv", "text/plain", "application/octet-stream")
                or r.headers.get("Content-Encoding", "identity") != "identity"
            ):
                raise online.FetchError("unsupported-content")
            size = r.headers.get("Content-Length")
            if size is not None and (not size.isdecimal() or int(size) > MAX_BYTES):
                raise online.FetchError("response-size-limit")
            data = bytearray()
            while True:
                if time.monotonic() - started > timeout:
                    raise online.FetchError("deadline-exceeded", True)
                chunk = r.read1(min(65536, MAX_BYTES - len(data) + 1))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > MAX_BYTES:
                    raise online.FetchError("response-size-limit")
            if not data or (size is not None and len(data) != int(size)):
                raise online.FetchError("incomplete-response", True)
            return bytes(data), {k.lower(): v for k, v in r.headers.items()}
    except HTTPError as exc:
        code = exc.code
        delay = online.retry_seconds(exc.headers.get("Retry-After"))
        exc.close()
        raise online.FetchError(
            f"http-{code}", code in (408, 429, 500, 502, 503, 504), delay
        ) from exc
    except (OSError, URLError, HTTPException) as exc:
        reason = exc.reason if isinstance(exc, URLError) else exc
        if isinstance(reason, ssl.SSLCertVerificationError):
            raise online.FetchError("tls-verification-failed") from exc
        raise online.FetchError("network-error", True) from exc


def _archive(vault, name, body, headers, started, origin):
    s = source(name)
    parse(name, body)  # Reject unexpected columns or categories before archival.
    local = origin == "local_file"
    return vault.publish_manifest(
        {
            "schema": "terramind.acquisition.v1",
            "acquisition_id": uuid.uuid4().hex,
            "started_at": started,
            "acquired_at": utc(),
            "origin": origin,
            "metadata_origin": "operator_supplied",
            "source_uri": "local_file:operator-supplied-bio-csv" if local else s.url,
            "provider": "OPERATOR-BIO-CSV" if local else s.provider,
            "dataset_version": "archived-response",
            "format": "bio-morphology-csv-v1",
            "rights": "operator-supplied; rights review required" if local else s.rights,
            "processing_level": "observational morphology table",
            "content_type": headers.get("content-type", ""),
            "etag": headers.get("etag", ""),
            "last_modified": headers.get("last-modified", ""),
            "expected_sha256": None,
            "byte_size": len(body),
            "sha256": vault.put(body),
        }
    )


def acquire(vault, name, timeout=20, fetcher=fetch):
    s = source(name)
    require(exact_int(timeout, 2, 30), "Invalid lab request timeout")
    with online._run_state(vault) as db:
        # Sources are hosted on the same origin; share cooldown.
        provider = "bio-raw-github"
        delay = online._cooldown(db, provider)
        if delay > 5:
            raise online.FetchError("provider-cooldown", True, int(delay) + 1)
        if delay:
            time.sleep(delay)
        online._pace(db, provider, 2)
        started = utc()
        try:
            body, headers = fetcher(name, timeout)
        except online.FetchError as exc:
            if exc.retryable:
                online._pace(
                    db, provider, max(2, exc.retry_after or (30 if exc.code == "http-429" else 2))
                )
            raise
        try:
            parse(name, body)
        except (ValueError, TypeError, ArithmeticError) as exc:
            raise online.FetchError("source-validation-failed") from exc
        a = _archive(vault, name, body, headers, started, "https")
    return decode(vault, name, a)


def ingest(vault, name, path):
    source(name)
    started = utc()
    with path.open("rb") as f:
        body = f.read(MAX_BYTES + 1)
    return decode(vault, name, _archive(vault, name, body, {}, started, "local_file"))


def _read_source(vault, name, a):
    s = source(name)
    require(
        vault.manifest(a)["schema"] == "terramind.acquisition.v1", "Expected source acquisition"
    )
    m = vault.verify(a)
    require(
        m["format"] == "bio-morphology-csv-v1" and 0 < m["byte_size"] <= MAX_BYTES,
        "Unexpected biological acquisition format",
    )
    if m["origin"] == "https":
        require(
            m["source_uri"] == s.url and m["provider"] == s.provider and m["rights"] == s.rights,
            "Biological source provenance mismatch",
        )
    else:
        require(
            m["origin"] == "local_file"
            and m["provider"] == "OPERATOR-BIO-CSV"
            and m["source_uri"] == "local_file:operator-supplied-bio-csv"
            and m["rights"] == "operator-supplied; rights review required",
            "Unexpected local biological acquisition",
        )
    return m, parse(name, vault.get(m["sha256"]))


def _dataset(vault, name, a, store=False):
    m, (rows, qc) = _read_source(vault, name, a)
    raw = canonical(rows)
    sha = vault.put(raw) if store else digest(raw)
    return {
        "schema": DATASET,
        "name": name,
        "acquisition": a,
        "origin": m["origin"],
        "citation": source(name).citation
        if m["origin"] == "https"
        else "Operator supplied; not authenticated as public dataset.",
        "rows": {"sha256": sha, "count": len(rows)},
        "quality": qc,
    }


def decode(vault, name, acquisition):
    return vault.publish_manifest(_dataset(vault, name, acquisition, True))


def _assert_schema(vault, ref, schema):
    require(vault.manifest(ref)["schema"] == schema, "Biological lab reference schema mismatch")
    return vault.verify(ref)


def _rows(vault, d):
    m = _assert_schema(vault, d, DATASET)
    _, (rows, _) = _read_source(vault, m["name"], m["acquisition"])
    return source(m["name"]), rows


def _plan(vault, dataset):
    s, rows = _rows(vault, dataset)
    train = []
    hold = []
    excluded = []
    for r in rows:
        if r["measurements"][s.x] is None or r["measurements"][s.y] is None:
            excluded.append(r["id"])
            continue
        is_hold = (
            r["year"] == 2009
            if s.split == "held-out-2009-v1"
            else int(signature(r)[:8], 16) % 5 == 0
        )
        (hold if is_hold else train).append(r["id"])
    if len(train) < MIN_TRAIN or len(hold) < MIN_HOLDOUT:
        raise InsufficientEvidence("Insufficient complete observations for frozen split")
    return {
        "schema": PLAN,
        "dataset": dataset,
        "predictor": s.x,
        "target": s.y,
        "split": s.split,
        "train": train,
        "holdout": hold,
        "excluded": excluded,
        "scope": SCOPE,
    }


def plan(vault, dataset):
    return vault.publish_manifest(_plan(vault, dataset))


def _pairs(rows, ids, s):
    return [
        (Fraction(rows[i]["measurements"][s.x]), Fraction(rows[i]["measurements"][s.y]))
        for i in ids
    ]


def mean(xs):
    return sum(xs, Fraction(0)) / len(xs)


def coefficients(pairs, independent=False):
    n = len(pairs)
    xs, ys = zip(*pairs)
    mx, my = mean(xs), mean(ys)
    if independent:
        # Exact normal-equation cross products, separate from centered solver.
        den = n * sum(x * x for x in xs) - sum(xs) ** 2
        num = n * sum(x * y for x, y in pairs) - sum(xs) * sum(ys)
    else:
        den = sum((x - mx) ** 2 for x in xs)
        num = sum((x - mx) * (y - my) for x, y in pairs)
    if den <= 0:
        raise InsufficientEvidence("Training predictor has no variation")
    slope = num / den
    return slope, my - slope * mx, my


def _fit(vault, p):
    m = _assert_schema(vault, p, PLAN)
    s, rows = _rows(vault, m["dataset"])
    slope, intercept, baseline = coefficients(_pairs(rows, m["train"], s))
    return {
        "schema": FIT,
        "plan": p,
        "slope": str(slope),
        "intercept": str(intercept),
        "baseline": str(baseline),
    }


def fit(vault, p):
    return vault.publish_manifest(_fit(vault, p))


def _report(vault, f, store=False):
    m = _assert_schema(vault, f, FIT)
    p = _assert_schema(vault, m["plan"], PLAN)
    s, rows = _rows(vault, p["dataset"])
    a, b, c = coefficients(_pairs(rows, p["train"], s), independent=True)
    require(
        (str(a), str(b), str(c)) == (m["slope"], m["intercept"], m["baseline"]),
        "Independent training coefficient check failed",
    )
    predictions = []
    group = {}
    for i in p["holdout"]:
        r = rows[i]
        x, y = _pairs(rows, [i], s)[0]
        pred = a * x + b
        err, base = abs(pred - y), abs(c - y)
        predictions.append(
            {
                "id": i,
                "species": r["species"],
                "observed": str(y),
                "predicted": str(pred),
                "baseline": str(c),
                "absolute_error": str(err),
                "baseline_error": str(base),
            }
        )
        group.setdefault(r["species"], []).append((err, base))

    def stats(items):
        x, y = zip(*items)
        return {"n": len(items), "mae": str(mean(x)), "baseline_mae": str(mean(y))}

    overall = stats([x for items in group.values() for x in items])
    by_species = {k: stats(items) for k, items in sorted(group.items())}
    raw = canonical(predictions)
    sha = vault.put(raw) if store else digest(raw)
    verdict = (
        "BEATS_BASELINE_ON_HOLDOUT"
        if Fraction(overall["mae"]) < Fraction(overall["baseline_mae"])
        else "DOES_NOT_BEAT_BASELINE"
    )
    return {
        "schema": REPORT,
        "fit": f,
        "overall": overall,
        "by_species": by_species,
        "predictions": {"sha256": sha, "count": len(predictions)},
        "verdict": verdict,
        "scope": SCOPE,
    }


def challenge(vault, f):
    return vault.publish_manifest(_report(vault, f, True))


def run(vault, name, timeout=20):
    dataset = acquire(vault, name, timeout)
    return challenge(vault, fit(vault, plan(vault, dataset)))


def validate(m):
    kind = m.get("schema")
    if kind == DATASET:
        require(
            keys(m, "schema name acquisition origin citation rows quality")
            and address(m["acquisition"])
            and m["origin"] in ("https", "local_file")
            and isinstance(m["citation"], str)
            and keys(m["rows"], "sha256 count")
            and address(m["rows"]["sha256"])
            and exact_int(m["rows"]["count"], 1, MAX_ROWS)
            and isinstance(m["quality"], dict),
            "Invalid biological dataset manifest",
        )
        source(m["name"])
    elif kind == PLAN:
        require(
            keys(m, "schema dataset predictor target split train holdout excluded scope")
            and address(m["dataset"])
            and m["scope"] == SCOPE
            and all(isinstance(m[k], str) for k in ("predictor", "target", "split"))
            and all(
                isinstance(m[k], list)
                and len(m[k]) <= MAX_ROWS
                and all(exact_int(i, 0, MAX_ROWS - 1) for i in m[k])
                for k in ("train", "holdout", "excluded")
            ),
            "Invalid biological split plan",
        )
    elif kind == FIT:
        require(
            keys(m, "schema plan slope intercept baseline")
            and address(m["plan"])
            and all(
                isinstance(m[k], str)
                and re.fullmatch(r"-?[0-9]{1,100}(?:/[1-9][0-9]{0,99})?", m[k])
                for k in ("slope", "intercept", "baseline")
            ),
            "Invalid biological fit",
        )
    else:
        require(
            kind == REPORT
            and keys(m, "schema fit overall by_species predictions verdict scope")
            and address(m["fit"])
            and m["scope"] == SCOPE
            and m["verdict"] in ("BEATS_BASELINE_ON_HOLDOUT", "DOES_NOT_BEAT_BASELINE")
            and isinstance(m["overall"], dict)
            and isinstance(m["by_species"], dict)
            and keys(m["predictions"], "sha256 count")
            and address(m["predictions"]["sha256"])
            and exact_int(m["predictions"]["count"], MIN_HOLDOUT, MAX_ROWS),
            "Invalid biological report",
        )


def blob_refs(m):
    if m["schema"] == DATASET:
        return [m["rows"]["sha256"]]
    if m["schema"] == REPORT:
        return [m["predictions"]["sha256"]]
    return []


def verify_links(vault, m):
    kind = m["schema"]
    if kind == DATASET:
        expected = _dataset(vault, m["name"], m["acquisition"])
    elif kind == PLAN:
        expected = _plan(vault, m["dataset"])
    elif kind == FIT:
        expected = _fit(vault, m["plan"])
    else:
        expected = _report(vault, m["fit"])
    require(m == expected, "Biological lab artifact does not reproduce from archived evidence")


def replay(vault, ref):
    _assert_schema(vault, ref, REPORT)
    return ref


def status(vault, ref):
    report = _assert_schema(vault, ref, REPORT)
    fitted = vault.manifest(report["fit"])
    planned = vault.manifest(fitted["plan"])
    dataset = vault.manifest(planned["dataset"])
    acquisition = vault.manifest(dataset["acquisition"])
    unit = "cm" if dataset["name"] == "iris" else "g"

    def readable(m):
        return {
            **m,
            "mae_decimal": round(float(Fraction(m["mae"])), 6),
            "baseline_mae_decimal": round(float(Fraction(m["baseline_mae"])), 6),
            "unit": unit,
        }

    return {
        "report": ref,
        "dataset": dataset["name"],
        "dataset_ref": planned["dataset"],
        "source": acquisition["source_uri"],
        "retrieved_at": acquisition["acquired_at"],
        "citation": dataset["citation"],
        "origin": dataset["origin"],
        "quality": dataset["quality"],
        "train_rows": len(planned["train"]),
        "holdout_rows": len(planned["holdout"]),
        "excluded_rows": len(planned["excluded"]),
        "split": planned["split"],
        "predictor": planned["predictor"],
        "target": planned["target"],
        "overall": readable(report["overall"]),
        "by_species": {k: readable(v) for k, v in report["by_species"].items()},
        "verdict": report["verdict"],
        "scope": SCOPE,
    }
