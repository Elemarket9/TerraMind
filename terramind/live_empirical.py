"""Autonomous live empirical observation & Challenger anomaly pipeline.

Acquires bounded public Earth/ocean/biodiversity observations into the immutable
Vault, runs deterministic past-only rolling median/MAD anomaly screening and
chronological holdout baseline checks, and supports full offline replay.

Archived anomaly candidates are exploratory signals, never confirmed scientific
discoveries, seismic forecasts, or operational warnings.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, localcontext
import json
import time
import uuid

from . import (
    anomaly,
    biodiversity_records as gbif,
    earthquakes,
    ocean,
    ocean_observations as coops,
    online_research as online,
)
from .catalog import utc
from .invention import address, exact_int, keys, require, text

SCHEMA = "terramind.live-empirical-report.v1"
ALGORITHM = "barsack.live-empirical-challenger.v1"
VERIFIED_ALGORITHM = "barsack.live-empirical-challenger.v2"
STREAMS = (
    "gbif_biodiversity",
    "noaa_coops_water_level",
    "noaa_ndbc_temperature",
    "usgs_earthquakes",
)
COOPS_STATION = "9414290"  # NOAA San Francisco, CA
NDBC_STATION = "46042"  # NOAA Monterey buoy pilot; CLI supports other station IDs
SCOPE = (
    "Bounded empirical observation screening using past-only rolling median/MAD "
    "baselines and chronological holdout error comparison. Exploratory anomaly "
    "candidates only; never a confirmed discovery, forecast, or operational alert."
)


def _fmt_dec(val: Decimal | None) -> str | None:
    if val is None:
        return None
    return format(val.quantize(Decimal("0.0001")), "f")


def _series_analysis(
    values: list[tuple[str, Decimal]], window: int, min_history: int, threshold: Decimal
) -> dict:
    """Deterministic past-only anomaly scoring + chronological holdout Challenger."""
    baseline = anomaly.RollingRobustBaseline(window)
    evaluated = 0
    zero_dispersion = 0
    candidates: list[dict] = []
    holdout_start = max(min_history, int(len(values) * 0.7))
    median_errors: list[Decimal] = []
    persistence_errors: list[Decimal] = []

    with localcontext() as ctx:
        ctx.prec = 40
        for idx, (label, val) in enumerate(values):
            scored = baseline.score(val, min_history)
            if scored is not None:
                center, mad, z = scored
                evaluated += 1
                if mad == 0:
                    zero_dispersion += 1
                elif z is not None and z >= threshold:
                    if len(candidates) < 25:
                        candidates.append(
                            {
                                "label": label[:80],
                                "value": _fmt_dec(val),
                                "baseline_median": _fmt_dec(center),
                                "mad": _fmt_dec(mad),
                                "robust_z": _fmt_dec(z),
                            }
                        )
                if idx >= holdout_start and idx > 0:
                    median_errors.append(abs(val - center))
                    persistence_errors.append(abs(val - values[idx - 1][1]))
            baseline.add(val)

    median_mae = (sum(median_errors) / len(median_errors)) if median_errors else None
    persist_mae = (
        (sum(persistence_errors) / len(persistence_errors)) if persistence_errors else None
    )
    if median_mae is not None and persist_mae is not None:
        if median_mae < persist_mae:
            challenger_winner = "rolling_median"
        elif persist_mae < median_mae:
            challenger_winner = "persistence"
        else:
            challenger_winner = "tie"
    else:
        challenger_winner = "insufficient_holdout"

    return {
        "evaluated": evaluated,
        "zero_dispersion": zero_dispersion,
        "anomaly_count": len(candidates),
        "anomaly_candidates": candidates,
        "holdout_points": len(median_errors),
        "rolling_median_mae": _fmt_dec(median_mae),
        "persistence_mae": _fmt_dec(persist_mae),
        "challenger_winner": challenger_winner,
    }


def _acquire_coops(vault, today: date, timeout: int, fetcher) -> str:
    # Request a 3-day window ~60 days prior so NOAA verification QC (q='v') is settled.
    end_d = today - timedelta(days=60)
    start_d = end_d - timedelta(days=2)
    spec = coops.request(COOPS_STATION, start_d.strftime("%Y%m%d"), end_d.strftime("%Y%m%d"))
    require(exact_int(timeout, 2, 30), "Invalid CO-OPS timeout")
    with online._run_state(vault) as db:
        wait = online._cooldown(db, "coops")
        if wait > 5:
            raise online.FetchError("provider-cooldown", True, int(wait) + 1)
        if wait:
            time.sleep(wait)
        online._pace(db, "coops", 2.0)
        started = utc()
        try:
            raw, headers = fetcher({"provider": "coops", "url": spec.url}, timeout, coops.MAX_INPUT)
        except online.FetchError as exc:
            if exc.retryable:
                online._pace(
                    db, "coops", max(2, exc.retry_after or (30 if exc.code == "http-429" else 2))
                )
            raise
        require(
            isinstance(raw, bytes) and 0 < len(raw) <= coops.MAX_INPUT,
            "CO-OPS response exceeds byte budget",
        )
        acq = vault.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": uuid.uuid4().hex,
                "started_at": started,
                "acquired_at": utc(),
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "source_uri": spec.url,
                "provider": coops.PROVIDER,
                "dataset_version": spec.version,
                "format": spec.format,
                "rights": spec.rights,
                "processing_level": spec.level,
                "content_type": headers.get("content-type", ""),
                "etag": headers.get("etag", ""),
                "last_modified": headers.get("last-modified", ""),
                "expected_sha256": None,
                "byte_size": len(raw),
                "sha256": vault.put(raw),
            }
        )
        return coops.decode(vault, acq)


def acquire(
    vault, name: str, timeout: int = 20, fetcher=online.fetch, today: date | None = None
) -> str:
    """Acquire one bounded live empirical observation snapshot into the Vault."""
    require(name in STREAMS, f"Unknown live empirical stream: {name}")
    ref_date = today or datetime.now(timezone.utc).date()
    if name == "usgs_earthquakes":
        end_d = ref_date - timedelta(days=1)
        start_d = end_d - timedelta(days=14)
        return earthquakes.acquire(
            vault,
            start_d.isoformat(),
            end_d.isoformat(),
            min_magnitude="4.0",
            limit=200,
            timeout=timeout,
            fetcher=fetcher,
        )
    if name == "noaa_coops_water_level":
        return _acquire_coops(vault, ref_date, timeout, fetcher)
    if name == "noaa_ndbc_temperature":
        return ocean.acquire(vault, NDBC_STATION, timeout, fetcher)
    if name == "gbif_biodiversity":
        # Use latest completed calendar year (capped at 2024 for archival stability if clock > 2025).
        target_year = min(ref_date.year - 1, 2024)
        return gbif.acquire(vault, target_year, timeout=timeout, fetcher=fetcher)
    raise ValueError(f"Unhandled live empirical stream: {name}")


def derive(vault, name: str, dataset_ref: str, algorithm=VERIFIED_ALGORITHM) -> dict:
    require(name in STREAMS and address(dataset_ref), "Invalid live empirical report input")
    require(algorithm in (ALGORITHM, VERIFIED_ALGORITHM), "Unsupported live empirical algorithm")
    ds = vault.verify(dataset_ref)

    if name == "usgs_earthquakes":
        require(ds["schema"] == earthquakes.SCHEMA, "Expected USGS earthquakes manifest")
        series = [
            (f"{ev['id']} ({ev['place']})", Decimal(ev["mag"]))
            for ev in ds["events"]
            if ev.get("mag") is not None
        ]
        analysis = _series_analysis(series, window=30, min_history=10, threshold=Decimal("3.5"))
        outcome = (
            "EMPIRICAL_ANOMALY_CANDIDATES"
            if analysis["anomaly_count"] > 0
            else "NO_ANOMALIES_IN_WINDOW"
        )
        summary = {
            "window": f"{ds['start_date']}..{ds['end_date']}",
            "min_magnitude": ds["min_magnitude"],
            "observations_total": ds["event_count"],
            "observations_usable": len(series),
            "max_magnitude": ds["max_magnitude"],
        }
    elif name == "noaa_coops_water_level":
        require(ds["schema"] == coops.SCHEMA, "Expected NOAA CO-OPS water level manifest")
        blob = vault.get(ds["rows"]["sha256"])
        parsed = [json.loads(line) for line in blob.splitlines() if line]
        usable_rows = [r for r in parsed if r.get("usable") and r.get("level_m") is not None]
        if not usable_rows and algorithm == ALGORITHM:
            usable_rows = [r for r in parsed if r.get("level_m") is not None]
        series = [(r["time_utc"], Decimal(r["level_m"])) for r in usable_rows]
        analysis = _series_analysis(series, window=120, min_history=30, threshold=Decimal("3.5"))
        outcome = (
            "EMPIRICAL_ANOMALY_CANDIDATES"
            if analysis["anomaly_count"] > 0
            else "NO_ANOMALIES_IN_WINDOW"
        )
        if algorithm == VERIFIED_ALGORITHM and not analysis["evaluated"]:
            outcome = "INSUFFICIENT_OBSERVATIONS"
        summary = {
            "station": ds["station"]["id"],
            "station_name": ds["station"]["name"],
            "window": f"{ds['selection']['begin_date']}..{ds['selection']['end_date']}",
            "observations_total": ds["counts"]["present"],
            "observations_usable": len(series),
            "verified_usable": ds["counts"]["usable"],
        }
    elif name == "noaa_ndbc_temperature":
        require(
            algorithm == VERIFIED_ALGORITHM
            and ds["schema"] == ocean.SCHEMA
            and ds["station"].lower() == NDBC_STATION,
            "Expected configured NOAA NDBC buoy evidence",
        )
        first, stop, hourly = ocean.hourly_series(vault, dataset_ref)
        # The archival report tracks coverage. EAGLE EYE performs the actual
        # time-grid anomaly screen without bridging gaps; do not use event
        # order as regularly spaced data here.
        analysis = {
            "evaluated": 0,
            "zero_dispersion": 0,
            "anomaly_count": 0,
            "anomaly_candidates": [],
            "holdout_points": 0,
            "rolling_median_mae": None,
            "persistence_mae": None,
            "challenger_winner": "delegated_to_eagle_eye",
        }
        outcome = "ARCHIVE_RECORDED" if hourly else "INSUFFICIENT_OBSERVATIONS"
        summary = {
            "station": ds["station"],
            "observations_total": ds["result"]["counts"]["rows"],
            "observations_usable": ds["result"]["counts"]["eligible"],
            "hourly_expected_within_archive": stop - first,
            "hourly_eligible": len(hourly),
            "quality": "realtime range-filtered; not provider-certified",
        }
    elif name == "gbif_biodiversity":
        require(ds["schema"] == gbif.SCHEMA, "Expected GBIF biodiversity manifest")
        analysis = {
            "evaluated": 1,
            "zero_dispersion": 0,
            "anomaly_count": 0,
            "anomaly_candidates": [],
            "holdout_points": 0,
            "rolling_median_mae": None,
            "persistence_mae": None,
            "challenger_winner": "aggregate_snapshot_only",
        }
        outcome = "ARCHIVE_RECORDED"
        summary = {
            "year": ds["year"],
            "record_count": ds["record_count"],
            "observations_total": 1,
            "observations_usable": 1,
        }
    else:
        raise ValueError(f"Unhandled live empirical stream: {name}")

    return {
        "schema": SCHEMA,
        "algorithm": algorithm,
        "stream": name,
        "dataset": dataset_ref,
        "outcome": outcome,
        "summary": summary,
        "analysis": analysis,
        "scope": SCOPE,
    }


def validate(m: dict) -> None:
    require(
        keys(m, "schema algorithm stream dataset outcome summary analysis scope")
        and m["schema"] == SCHEMA
        and m["algorithm"] in (ALGORITHM, VERIFIED_ALGORITHM)
        and m["stream"] in STREAMS
        and address(m["dataset"])
        and m["outcome"]
        in (
            "EMPIRICAL_ANOMALY_CANDIDATES",
            "NO_ANOMALIES_IN_WINDOW",
            "ARCHIVE_RECORDED",
            "INSUFFICIENT_OBSERVATIONS",
        )
        and isinstance(m["summary"], dict)
        and isinstance(m["analysis"], dict)
        and exact_int(m["analysis"].get("anomaly_count"), 0, 25)
        and m["scope"] == SCOPE,
        "Invalid live empirical report manifest",
    )


def verify_links(vault, m: dict) -> None:
    require(
        derive(vault, m["stream"], m["dataset"], m["algorithm"]) == m,
        "Live empirical report does not reproduce from archived dataset",
    )


def analyze(vault, name: str, dataset_ref: str) -> str:
    return vault.publish_manifest(derive(vault, name, dataset_ref))


def replay(vault, ref: str) -> str:
    require(vault.manifest(ref)["schema"] == SCHEMA, "Expected live empirical report manifest")
    vault.verify(ref)
    return ref
