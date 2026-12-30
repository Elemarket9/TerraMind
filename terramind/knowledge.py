"""BARSACK local knowledge and learning engine.

Only registered, replayable evidence enters the index. Model training is limited
to explicit environmental time series; no generated programs or interventions.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import time
from contextlib import closing
from datetime import date, datetime, timezone
from decimal import Decimal
from fractions import Fraction
from itertools import islice, pairwise
from pathlib import Path
from statistics import fmean

from . import (
    biodiversity_records,
    earthquakes,
    ghcn,
    live_empirical,
    ocean,
    ocean_observations,
    solar,
    worlds,
)
from .vault import IntegrityError, Vault, canonical

SCHEMA = "terramind.knowledge-receipt.v1"
MODEL_SCHEMA = "terramind.knowledge-forecast.v1"
MAX_ROWS = 20000
MIN_PAIRS = 100
MAX_BATCH = 32
# Coverage is for explicit research competencies, not a count of everything known.
DOMAINS = {
    "astronomy": ("solar_activity", "orbital_model", "cosmic_observations"),
    "earth": ("weather_observations", "earthquake_observations", "earth_energy_model"),
    "ocean": ("coastal_water_level", "ocean_temperature", "ocean_model"),
    "ecology": ("biodiversity_observations", "ecosystem_model", "plant_water_model"),
    "mathematics": ("formal_math", "algorithm_correctness"),
    "physics": ("physical_model", "materials_model", "independent_measurements"),
    "human_health": ("public_health_coverage", "clinical_evidence", "hiv_biology"),
    "biology": ("comparative_observations", "abstract_biology_model", "validated_cell_repair"),
}
COMMON_METHODS = {
    "coastal_water_level": ("time_series", "chronological_holdout", "measurement_quality"),
    "solar_activity": ("time_series", "chronological_holdout", "measurement_quality"),
    "weather_observations": ("time_series", "measurement_quality"),
    "earthquake_observations": ("measurement_quality",),
    "ocean_temperature": ("time_series", "measurement_quality"),
    "biodiversity_observations": ("measurement_quality",),
}
STREAM_TOPICS = {
    "gbif_biodiversity": "biodiversity_observations",
    "noaa_coops_water_level": "coastal_water_level",
    "noaa_ndbc_temperature": "ocean_temperature",
    "usgs_earthquakes": "earthquake_observations",
}
WORLD_TOPICS = {
    "cs.two-sat.v1": "algorithm_correctness",
    "math.rational-polynomial-identity.v1": "formal_math",
    "space.kepler-orbit.v1": "orbital_model",
    "earth.linear-energy-balance.v1": "earth_energy_model",
    "plant.counterfactual-water.v1": "plant_water_model",
    "marine.closed-trophic-cycle.v1": "ecosystem_model",
    "ocean.closed-column-mixing.v1": "ocean_model",
    "materials.virtual-mineral-capture.v1": "materials_model",
}
SCOPE = "Scoped, replay-verified evidence; observation, simulation and formal results are not interchangeable."


def open_db(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.is_symlink():
        raise IntegrityError("Knowledge root cannot be a symlink")
    db = sqlite3.connect(root / "knowledge.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=FULL;
        CREATE TABLE IF NOT EXISTS receipts (
          source_ref TEXT PRIMARY KEY, receipt_ref TEXT NOT NULL, topic TEXT NOT NULL,
          lane TEXT NOT NULL, source_key TEXT NOT NULL, verdict TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS receipts_by_topic ON receipts(topic, lane, source_key);
        CREATE TABLE IF NOT EXISTS models (
          source_ref TEXT PRIMARY KEY, model_ref TEXT NOT NULL,
          series TEXT NOT NULL, test_start INTEGER, test_end INTEGER, verdict TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS model_intervals ON models(series, test_start, test_end);
        CREATE TABLE IF NOT EXISTS scan_failures (
          source_ref TEXT NOT NULL, operation TEXT NOT NULL, attempts INTEGER NOT NULL,
          due REAL NOT NULL, reason TEXT NOT NULL, PRIMARY KEY(source_ref, operation)
        );
    """)
    return db


def _topic(world_name):
    if world_name in WORLD_TOPICS:
        return WORLD_TOPICS[world_name]
    if world_name.startswith(("biology.", "repair.")):
        return "abstract_biology_model"
    if world_name.startswith(
        ("physics.", "matter.", "relativity.", "spacetime.", "quantum.", "cosmology.")
    ):
        return "physical_model"
    raise IntegrityError("Unregistered knowledge topic")


def receipt(source, ref):
    """Derive a receipt from content and replay, never accept self-reported scores."""
    m = source.manifest(ref)
    schema = m["schema"]
    if schema == worlds.REPORT:
        if worlds.replay(source, ref) != ref:
            raise IntegrityError("World report did not reproduce")
        w = source.verify(m["world"])
        topic = _topic(m["model"])
        # A model family, not each random seed, is the evidence group.
        source_key = m["model"]
        lane = "FORMAL" if m["lane"] == "FIRST_PRINCIPLES" else m["lane"]
        verdict = m["verdict"]
        summary = {"model": m["model"], "scope": m["scope"]}
        method = "independent_model_replay"
        # Don't promote abstract biology to a physical or clinical claim.
        if lane not in ("FORMAL", "SIMULATION"):
            raise IntegrityError("Unexpected world report lane")
        if w["model"] != m["model"]:
            raise IntegrityError("Mismatched model")
    elif schema == live_empirical.SCHEMA:
        if live_empirical.replay(source, ref) != ref:
            raise IntegrityError("Empirical report did not reproduce")
        topic = STREAM_TOPICS[m["stream"]]
        dataset_ref = m["dataset"]
        dataset = source.verify(dataset_ref)
        adapters = {
            "gbif_biodiversity": biodiversity_records.replay,
            "noaa_coops_water_level": ocean_observations.replay,
            "noaa_ndbc_temperature": ocean.replay,
            "usgs_earthquakes": earthquakes.replay,
        }
        adapters[m["stream"]](source, dataset_ref)
        acquisition = dataset.get("source_acquisition") or dataset.get("source")
        source_key = source.verify(acquisition)["sha256"] if acquisition else dataset_ref
        lane, verdict = "OBSERVATION", "REPLAYED_OBSERVATIONAL_REPORT"
        summary = {"scope": m["scope"], "stream": topic}
        method = "independent_observational_report_replay"
    elif schema == "terramind.snapshot.v1":
        ghcn.replay(source, ref)
        if m["origin"] not in ("noaa_download", "noaa_harvester"):
            raise IntegrityError("Weather evidence requires provider-attributed GHCN acquisition")
        topic = "weather_observations"
        source_key = m["inputs"]["daily"]["sha256"]
        lane, verdict = "OBSERVATION", "REPLAYED_MEASUREMENTS"
        method = "independent_source_decode_replay"
        summary = {k: v for k, v in m["observations"].items() if k.endswith("count")}
    elif schema in ("terramind.daily-series.v1", ocean_observations.SCHEMA):
        if schema == "terramind.daily-series.v1":
            solar.replay_solar(source, ref)
            topic = "solar_activity"
        else:
            ocean_observations.replay(source, ref)
            topic = "coastal_water_level"
        source_key = source.verify(m["source_acquisition"])["sha256"]
        lane, verdict = "OBSERVATION", "REPLAYED_MEASUREMENTS"
        method = "independent_source_decode_replay"
        summary = {"counts": m["counts"]}
    else:
        raise IntegrityError("Not an approved replayable knowledge source")
    return {
        "schema": SCHEMA,
        "source_ref": ref,
        "source_schema": schema,
        "topic": topic,
        "source_key": source_key,
        "lane": lane,
        "verdict": verdict,
        "method": method,
        "summary": summary,
        "scope": SCOPE,
    }


def learn(db, local, source, ref):
    result = receipt(source, ref)
    addr = local.put(canonical(result))
    with db:
        db.execute(
            "INSERT OR IGNORE INTO receipts VALUES(?,?,?,?,?,?)",
            (ref, addr, result["topic"], result["lane"], result["source_key"], result["verdict"]),
        )
        previous = db.execute(
            "SELECT receipt_ref FROM receipts WHERE source_ref=?", (ref,)
        ).fetchone()
        if previous["receipt_ref"] != addr:
            raise IntegrityError("Indexed receipt differs from independent replay")
    return addr


def _bounded_value(raw):
    if not isinstance(raw, str) or len(raw) > 32:
        raise IntegrityError("Invalid observation number")
    v = Decimal(raw)
    if not v.is_finite() or abs(v) > 10**9 or not -12 <= v.as_tuple().exponent <= 12:
        raise IntegrityError("Observation outside numerical learning bounds")
    return Fraction(v)


def _series(source, ref):
    m = source.manifest(ref)
    if m["schema"] == "terramind.daily-series.v1":
        solar.replay_solar(source, ref)

        def read_time(r):
            return date.fromisoformat(r["date"]).toordinal()

        field, cadence = "value", 1
        series = m["series"]["series_id"]
        unit = m["series"]["unit"]
        records = source.get(m["rows"]["sha256"]).splitlines()
        if len(records) != m["rows"]["count"]:
            raise IntegrityError("Observation count mismatch")
        rows = [
            (read_time(r), _bounded_value(r[field]) if r["usable"] else None)
            for r in map(json.loads, records)
        ]
    elif m["schema"] == ocean_observations.SCHEMA:
        ocean_observations.replay(source, ref)

        def read_time(r):
            return (
                int(
                    datetime.strptime(r["time_utc"], "%Y-%m-%dT%H:%M:%SZ")
                    .replace(tzinfo=timezone.utc)
                    .timestamp()
                )
                // 60
            )

        cadence, series, unit = 6, "coops:" + m["station"]["id"], "m"
        records = source.get(m["rows"]["sha256"]).splitlines()
        if len(records) != m["rows"]["count"]:
            raise IntegrityError("Observation count mismatch")
        rows = [
            (read_time(r), _bounded_value(r["level_m"]) if r["usable"] else None)
            for r in map(json.loads, records)
        ]
    elif m["schema"] == "terramind.snapshot.v1":
        ghcn.replay(source, ref)
        if m["origin"] not in ("noaa_download", "noaa_harvester"):
            raise IntegrityError("Weather series is not provider-attributed")
        cadence, series, unit = 1, "ghcn:" + m["station"]["station_id"] + ":TMAX", "degC"
        records = source.get(m["observations"]["sha256"]).splitlines()
        if len(records) != m["observations"]["count"]:
            raise IntegrityError("Weather observation count mismatch")
        rows = []
        for r in map(json.loads, records):
            if r["element"] == "TMAX":
                usable = (
                    not r["missing"] and r["quality_flag"] is None and not r["local_quality_flags"]
                )
                rows.append(
                    (
                        date.fromisoformat(r["observation_date"]).toordinal(),
                        _bounded_value(r["normalized_value"]) if usable else None,
                    )
                )
    else:
        raise IntegrityError("Forecast accepts only approved environmental series")
    rows.sort(key=lambda r: r[0])
    if not rows or len({t for t, _ in rows}) != len(rows):
        raise IntegrityError("Empty series or duplicate timestamps")
    rows = rows[-MAX_ROWS:]
    pairs = [
        (b[0], a[1], b[1])
        for a, b in pairwise(rows)
        if b[0] - a[0] == cadence and a[1] is not None and b[1] is not None
    ]
    return series, unit, pairs, rows


def _fit(train):
    n = len(train)
    x = [a for _, a, _ in train]
    y = [b for _, _, b in train]
    mx, my = sum(x) / n, sum(y) / n
    variance = sum((a - mx) ** 2 for a in x)
    # Independent covariance formula; exact rational arithmetic.
    if variance:
        slope = sum((a - mx) * (b - my) for a, b in zip(x, y)) / variance
        numerator = n * sum(a * b for a, b in zip(x, y)) - sum(x) * sum(y)
        denominator = n * sum(a * a for a in x) - sum(x) ** 2
        if slope != numerator / denominator:
            raise IntegrityError("Independent model derivations disagree")
    else:
        slope = Fraction(0)
    return {
        "ar1": (my - slope * mx, slope),
        "drift": (sum(b - a for a, b in zip(x, y)) / n, Fraction(1)),
        "mean": (my, Fraction(0)),
        "persistence": (Fraction(0), Fraction(1)),
    }


def _score(pairs, model):
    intercept, slope = model
    errors = [abs(intercept + slope * a - b) for _, a, b in pairs]
    exact = sum(errors) / len(errors)
    other = fmean(abs(float(intercept) + float(slope) * float(a) - float(b)) for _, a, b in pairs)
    if abs(float(exact) - other) > 1e-8 * max(1, abs(float(exact))):
        raise IntegrityError("Independent holdout calculation disagrees")
    return exact


def forecast(source, ref):
    return _forecast(ref, _series(source, ref))


def _forecast(ref, data):
    series, unit, pairs, rows = data
    # Partition by timestamp, NOT by availability of future outcomes.
    start, stop = rows[0][0], rows[-1][0]
    cut1 = start + (stop - start) * 3 // 5
    cut2 = start + (stop - start) * 4 // 5
    partitions = [
        [p for p in pairs if p[0] <= cut1],
        [p for p in pairs if cut1 < p[0] <= cut2],
        [p for p in pairs if p[0] > cut2],
    ]
    counts = list(map(len, partitions))
    base = {
        "schema": MODEL_SCHEMA,
        "source_ref": ref,
        "series": series,
        "unit": unit,
        "counts": counts,
        "total_rows": len(rows),
        "eligible_pairs": len(pairs),
        "test_start": cut2 + 1,
        "test_end": stop,
        "scope": "Retrospective one-step forecast using preceding observed sample; not operational or causal.",
    }
    if counts[0] < MIN_PAIRS or min(counts[1:]) < 20:
        return dict(base, verdict="INSUFFICIENT_EVIDENCE")
    train, validation, test = partitions
    models = _fit(train)
    chosen = min(("ar1", "drift"), key=lambda k: (_score(validation, models[k]), k))
    validation_scores = {k: str(_score(validation, v)) for k, v in models.items()}
    scores = {k: _score(test, models[k]) for k in (chosen, "persistence", "mean")}
    baseline = min(scores["persistence"], scores["mean"])
    # A nonzero benchmark and strict 5% improvement over both baselines.
    passed = baseline > 0 and scores[chosen] < baseline * Fraction(95, 100)
    return dict(
        base,
        chosen=chosen,
        coefficients=[str(v) for v in models[chosen]],
        validation_mae=validation_scores,
        test_mae={k: str(v) for k, v in scores.items()},
        verdict="HOLDOUT_SUPPORTED" if passed else "REJECTED_BY_CHALLENGER",
    )


def train(db, local, source, ref):
    # Persist the evidence even when a fitted candidate cannot pass.
    learn(db, local, source, ref)
    data = _series(source, ref)
    series, _, _, rows = data
    start, stop = rows[0][0], rows[-1][0]
    test_start = start + (stop - start) * 4 // 5 + 1
    with db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT model_ref FROM models WHERE source_ref=?", (ref,)).fetchone()
        if prior:
            if local.get(prior["model_ref"]) != canonical(_forecast(ref, data)):
                raise IntegrityError("Stored fit does not reproduce")
            return prior["model_ref"]
        overlap = db.execute(
            "SELECT 1 FROM models WHERE series=? AND verdict!='INSUFFICIENT_EVIDENCE' AND test_start<=? AND test_end>=?",
            (series, stop, test_start),
        ).fetchone()
        if overlap:
            raise IntegrityError(
                "Holdout interval overlaps prior tested evidence; cannot establish new validation"
            )
        result = _forecast(ref, data)
        addr = local.put(canonical(result))
        db.execute(
            "INSERT INTO models VALUES(?,?,?,?,?,?)",
            (
                ref,
                addr,
                result["series"],
                result["test_start"],
                result["test_end"],
                result["verdict"],
            ),
        )
    return addr


def scan(db, local, source, limit=8, fit=False):
    """Read a bounded batch of previously unindexed local scientific artifacts.

    Each report remains source-replay gated. Failed reports back off independently,
    and no file contents are executed. Operators can explicitly retry a source.
    """
    if type(limit) is not int or not 1 <= limit <= MAX_BATCH:
        raise ValueError("Invalid learning batch")
    supported = {
        worlds.REPORT,
        live_empirical.SCHEMA,
        "terramind.snapshot.v1",
        "terramind.daily-series.v1",
        ocean_observations.SCHEMA,
    }
    trainable = supported - {worlds.REPORT, live_empirical.SCHEMA}
    results = []
    scanned = 0
    for path in sorted(islice(source.root.joinpath("manifests").glob("*/*"), 100001)):
        scanned += 1
        if scanned > 100000 or len(results) >= limit:
            break
        ref = path.parent.name + path.name
        if path.is_symlink() or not path.is_file() or not re.fullmatch(r"[0-9a-f]{64}", ref):
            continue
        if path.stat().st_size > 8 * 1024 * 1024:
            continue
        # Identify schemas without executing or importing content-selected code.
        try:
            raw = json.loads(path.read_bytes())
            schema = raw.get("schema") if isinstance(raw, dict) else None
        except (OSError, ValueError):
            continue
        if not isinstance(schema, str) or schema not in supported:
            continue
        op = "fit" if fit and schema in trainable else "learn"
        lookup = (
            "SELECT 1 FROM models WHERE source_ref=?"
            if op == "fit"
            else "SELECT 1 FROM receipts WHERE source_ref=?"
        )
        if db.execute(lookup, (ref,)).fetchone():
            continue
        failure = db.execute(
            "SELECT * FROM scan_failures WHERE source_ref=? AND operation=?", (ref, op)
        ).fetchone()
        if failure and (failure["attempts"] >= 3 or failure["due"] > time.time()):
            continue
        try:
            addr = (train if op == "fit" else learn)(db, local, source, ref)
            results.append({"source": ref, "operation": op, "address": addr})
            with db:
                db.execute(
                    "DELETE FROM scan_failures WHERE source_ref=? AND operation=?", (ref, op)
                )
        except (OSError, ValueError, KeyError, sqlite3.OperationalError) as exc:
            reason = type(exc).__name__
            attempts = 1 if failure is None else failure["attempts"] + 1
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO scan_failures VALUES(?,?,?,?,?)",
                    (ref, op, attempts, time.time() + 60 * 2**attempts, reason),
                )
            results.append({"source": ref, "operation": op, "error": reason})
    return {"outcomes": results, "paths_examined": min(scanned, 100000), "bounded": True}


def _checked_receipts(db, local):
    for row in db.execute("SELECT * FROM receipts ORDER BY source_ref"):
        raw = local.get(row["receipt_ref"])
        value = json.loads(raw)
        if raw != canonical(value) or any(
            value[k] != row[k] for k in ("source_ref", "topic", "lane", "source_key", "verdict")
        ):
            raise IntegrityError("Knowledge index disagrees with receipt")
        yield value


def coverage(db, local):
    data = list(_checked_receipts(db, local))
    result = {}
    for domain, topics in DOMAINS.items():
        result[domain] = {}
        for topic in topics:
            records = [r for r in data if r["topic"] == topic]
            lanes = {}
            for lane in ("OBSERVATION", "SIMULATION", "FORMAL"):
                group = [r for r in records if r["lane"] == lane]
                if group:
                    lanes[lane] = {
                        "receipts": len(group),
                        "source_groups": len({r["source_key"] for r in group}),
                        "verdicts": sorted({r["verdict"] for r in group}),
                    }
            state = "EVIDENCE_INDEXED" if lanes else "UNKNOWN_NO_VALIDATED_EVIDENCE"
            result[domain][topic] = {"state": state, "lanes": lanes}
    model_counts = {}
    for row in db.execute("SELECT * FROM models"):
        report = json.loads(local.get(row["model_ref"]))
        if any(
            row[k] != report[k]
            for k in ("source_ref", "series", "test_start", "test_end", "verdict")
        ):
            raise IntegrityError("Forecast index disagrees with receipt")
        model_counts[row["verdict"]] = model_counts.get(row["verdict"], 0) + 1
    return {
        "scope": SCOPE,
        "domains": result,
        "receipts": len(data),
        "forecast_models": model_counts,
        "gaps": [
            {"domain": d, "topic": t}
            for d, topics in result.items()
            for t, value in topics.items()
            if value["state"].startswith("UNKNOWN")
        ],
    }


def query(db, local, topic):
    if topic not in {item for items in DOMAINS.values() for item in items}:
        raise ValueError("Unknown competency; no claim of universal knowledge")
    evidence = [r for r in _checked_receipts(db, local) if r["topic"] == topic]
    methods = COMMON_METHODS.get(topic, ())
    links = [
        {
            "topic": other,
            "shared_methods": sorted(set(methods) & set(om)),
            "relationship": "shared_research_method_not_causation",
        }
        for other, om in COMMON_METHODS.items()
        if other != topic and set(methods) & set(om)
    ]
    return {
        "topic": topic,
        "status": "EVIDENCE_INDEXED" if evidence else "UNKNOWN_NO_VALIDATED_EVIDENCE",
        "evidence": evidence[:100],
        "evidence_count": len(evidence),
        "truncated": len(evidence) > 100,
        "related": links,
        "scope": SCOPE,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vault", type=Path, required=True, help="Private persistent knowledge vault")
    sub = p.add_subparsers(dest="command", required=True)
    for cmd in ("learn", "train", "verify"):
        c = sub.add_parser(cmd)
        c.add_argument("--source-vault", type=Path, required=True)
        c.add_argument("reference", nargs="+" if cmd == "learn" else 1)
    c = sub.add_parser("scan", help="Resume bounded local evidence learning")
    c.add_argument("--source-vault", type=Path, required=True)
    c.add_argument("--limit", type=int, default=8)
    c.add_argument("--fit", action="store_true")
    sub.add_parser("coverage")
    q = sub.add_parser("query")
    q.add_argument("topic")
    args = p.parse_args(argv)
    local = Vault(args.vault)
    with closing(open_db(args.vault)) as db:
        if args.command == "coverage":
            result = coverage(db, local)
        elif args.command == "query":
            result = query(db, local, args.topic)
        elif args.command == "scan":
            result = scan(db, local, Vault(args.source_vault), args.limit, args.fit)
        else:
            source = Vault(args.source_vault)
            if len(args.reference) > MAX_BATCH:
                p.error("Batch exceeds evidence limit")
            if args.command == "learn":
                result = []
                for ref in args.reference:
                    try:
                        result.append({"source": ref, "receipt": learn(db, local, source, ref)})
                    except (ValueError, OSError, KeyError) as exc:
                        result.append({"source": ref, "error": str(exc)[:200]})
            elif args.command == "train":
                addr = train(db, local, source, args.reference[0])
                result = {"address": addr, "report": json.loads(local.get(addr))}
            else:
                addr = args.reference[0]
                payload = local.get(addr)
                data = json.loads(payload)
                if data.get("schema") not in (SCHEMA, MODEL_SCHEMA):
                    raise IntegrityError("Unknown knowledge receipt schema")
                recomputed = (forecast if data["schema"] == MODEL_SCHEMA else receipt)(
                    source, data["source_ref"]
                )
                if canonical(recomputed) != payload:
                    raise IntegrityError("Knowledge replay differs")
                result = {"address": addr, "verified": True}
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
