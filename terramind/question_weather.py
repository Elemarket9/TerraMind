"""Question-to-observation handoff for neutral station weather research.

The operator supplies a real station designation and calendar interval. The
method chooses no station, dates or field after seeing measurements. Native
NOAA acquisition, exact raw partition, seasonal residuals and EAGLE EYE
chronological controls are all replayable. A survivor is descriptive only.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from . import eagle_eye, ghcn, native, temporal
from .vault import IntegrityError, canonical, digest

PLAN = "terramind.question-weather-plan.v1"
REPORT = "terramind.question-weather-report.v1"
SCOPE = (
    "Retrospective daily station-summary association, not a causal inference, "
    "operational weather prediction, hazard warning or independent scientific discovery."
)
FIELD_NAMES = {
    "maximum temperature": "TMAX",
    "daily maximum temperature": "TMAX",
    "tmax": "TMAX",
    "minimum temperature": "TMIN",
    "daily minimum temperature": "TMIN",
    "tmin": "TMIN",
    "precipitation": "PRCP",
    "daily precipitation": "PRCP",
    "rainfall": "PRCP",
    "prcp": "PRCP",
    "snowfall": "SNOW",
    "snow": "SNOW",
    "snow depth": "SNWD",
    "snwd": "SNWD",
}
FIELD = "|".join(re.escape(s) for s in sorted(FIELD_NAMES, key=lambda s: (-len(s), s)))
STATION = r"[A-Z]{2}[A-Z0-9]{9}"
# The grammar is an explicit method contract, not a natural-language answer
# dictionary. It rejects unsupported or ambiguous measurements instead of
# laundering arbitrary questions into an unrelated statistical experiment.
PREFIX = r"(?:compare|what is the (?:association|correlation|relationship) between) "
INTERVAL = r" from (?P<start>[0-9]{4}) to (?P<end>[0-9]{4})\??"
SAME_STATION = re.compile(
    PREFIX + rf"(?P<left>{FIELD}) and (?P<right>{FIELD}) at (?P<station>{STATION})" + INTERVAL,
    re.I,
)
CROSS_STATION = re.compile(
    PREFIX
    + rf"(?P<field>{FIELD}) at (?P<left_station>{STATION}) and "
    + rf"(?P<right_station>{STATION})"
    + INTERVAL,
    re.I,
)
BASELINE_YEARS = 5


def plan_value(question):
    if not isinstance(question, str) or len(question) > 200:
        raise ValueError("Use a short public weather association question")
    same = SAME_STATION.fullmatch(question.strip())
    cross = CROSS_STATION.fullmatch(question.strip())
    if not same and not cross:
        raise ValueError(
            "Specify two weather measures at one GHCN station, or one measure at two stations, and years"
        )
    match = same or cross
    first, last = int(match["start"]), int(match["end"])
    if not (1905 <= first <= last <= 2100 and 6 <= last - first + 1 <= 24):
        raise ValueError("Specify 6–24 complete calendar years from 1905 onward")
    if same:
        station = ghcn.validate_station(match["station"].upper())
        streams = [
            {"station": station, "element": FIELD_NAMES[match[field].lower()]}
            for field in ("left", "right")
        ]
    else:
        streams = [
            {
                "station": ghcn.validate_station(match[key].upper()),
                "element": FIELD_NAMES[match["field"].lower()],
            }
            for key in ("left_station", "right_station")
        ]
    if streams[0] == streams[1] or any(not any(c.isdigit() for c in s["station"]) for s in streams):
        raise ValueError("Specify two distinct scientific series with explicit station IDs")
    length = last - first + 1
    # Freeze chronological year partitions without looking at data.
    bounds = [
        date(y, 1, 1).toordinal()
        for y in (first, first + length * 4 // 10, first + length * 7 // 10, last + 1)
    ]
    return {
        "schema": PLAN,
        "question": question,
        "streams": streams,
        "first_year": first,
        "last_year": last,
        "baseline_years": BASELINE_YEARS,
        "bounds": bounds,
        "scope": SCOPE,
    }


def freeze(vault, question):
    return vault.put(canonical(plan_value(question)))


def load_plan(vault, ref):
    payload = vault.get(ref)
    p = json.loads(payload)
    if not isinstance(p, dict) or p.get("schema") != PLAN:
        raise IntegrityError("Invalid weather question plan")
    try:
        expected = plan_value(p["question"])
    except (KeyError, ValueError, TypeError) as exc:
        raise IntegrityError("Invalid weather question") from exc
    if canonical(expected) != payload or digest(payload) != ref:
        raise IntegrityError("Weather question plan does not reproduce")
    return p


def partition(daily, station, elements, first, last):
    """Filter only by preregistered dates and fields, retain entire raw source."""
    picked, seen = [], set()
    for row in daily.splitlines():
        if len(row) != 269 or row[:11] != station.encode("ascii"):
            raise IntegrityError("Malformed native station record")
        try:
            year, month = int(row[11:15]), int(row[15:17])
            date(year, month, 1)
            element = row[17:21].decode("ascii")
        except (UnicodeError, ValueError) as exc:
            raise IntegrityError("Invalid native station month") from exc
        key = year, month, element
        if key in seen or not ghcn.ELEMENT.fullmatch(element):
            raise IntegrityError("Duplicate or invalid native station element/month")
        seen.add(key)
        if first <= year <= last and element in elements:
            picked.append(row)
    return b"\n".join(picked) + (b"\n" if picked else b"")


def _analysis(vault, plan_ref, acquisitions):
    p = load_plan(vault, plan_ref)
    stations = sorted({s["station"] for s in p["streams"]})
    if not isinstance(acquisitions, dict) or sorted(acquisitions) != stations:
        raise IntegrityError("Weather question source set does not match requested stations")
    snapshots, residuals = {}, {}
    report = {
        "schema": REPORT,
        "plan": plan_ref,
        "acquisitions": acquisitions,
        "snapshots": snapshots,
        "residuals": residuals,
        "analysis": None,
        "state": "INSUFFICIENT_MEASUREMENTS",
        "reason": None,
        "scientific_discovery": "NOT_ESTABLISHED",
        "scope": SCOPE,
    }
    for station in stations:
        station_raw, daily, version = ghcn.native_inputs(vault, station, acquisitions[station])
        fields = {s["element"] for s in p["streams"] if s["station"] == station}
        filtered = partition(
            daily, station, fields, p["first_year"] - BASELINE_YEARS, p["last_year"]
        )
        if not filtered:
            report["reason"] = "NO_ROWS_FOR_REQUESTED_STATION_FIELDS_AND_INTERVAL"
            return report
        # Source bytes were archived by the C++ Harvester. This derived slice
        # is local input, not represented as a provider-native file.
        snapshots[station] = ghcn.ingest(vault, station, station_raw, filtered, version)
    for stream in p["streams"]:
        station, element = stream["station"], stream["element"]
        snapshot = snapshots[station]
        try:
            _, _, observed, _ = temporal.read_series(vault, snapshot, element)
        except ValueError as exc:
            if str(exc) != "No eligible observations for requested element":
                raise
            report["reason"] = "NO_QUALITY_ELIGIBLE_MEASUREMENTS_FOR_REQUESTED_FIELD"
            return report
        if not any(p["bounds"][0] <= d.toordinal() < p["bounds"][-1] for d in observed):
            report["reason"] = "NO_QUALITY_ELIGIBLE_MEASUREMENTS_IN_REQUESTED_INTERVAL"
            return report
        residual = temporal.temporal(
            vault,
            snapshot,
            element,
            years=BASELINE_YEARS,
            min_years=3,
            radius=15,
            scales=(7, 30),
            reference_days=90,
        )
        residuals[f"{station}:{element}"] = residual
    series = []
    for ref in residuals.values():
        try:
            series.append(eagle_eye.load(vault, ref))
        except ValueError as exc:
            if str(exc) != "No usable daily observations":
                raise
            report["reason"] = "INSUFFICIENT_SEASONAL_BASELINE"
            return report
    # Comparison is only permitted on the preregistered interval. Do not move
    # dates to the first or last convenient surviving day.
    if any(s.first > p["bounds"][0] or s.stop < p["bounds"][-1] for s in series):
        report["reason"] = "MISSING_PREREGISTERED_BOUNDARY_SUPPORT"
        return report
    screen = eagle_eye.freeze(vault, list(residuals.values()), bounds=p["bounds"])
    result = eagle_eye.run(vault, screen)
    report.update(
        state="OBSERVATIONAL_SCREEN_COMPLETED",
        analysis=result,
        reason=None,
    )
    return report


def run(vault, plan_ref, harvester, quota_bytes):
    p = load_plan(vault, plan_ref)
    stations = sorted({s["station"] for s in p["streams"]})
    refs = dict(native.acquire_ghcn(vault, stations, Path(harvester), quota_bytes, 2))
    return analyze(vault, plan_ref, refs)


def analyze(vault, plan_ref, acquisitions):
    """Process only verified native receipt references; never follow arbitrary URLs."""
    report = _analysis(vault, plan_ref, acquisitions)
    return vault.put(canonical(report)), report


def replay(vault, ref):
    payload = vault.get(ref)
    saved = json.loads(payload)
    if (
        not isinstance(saved, dict)
        or saved.get("schema") != REPORT
        or set(saved)
        != {
            "schema",
            "plan",
            "acquisitions",
            "snapshots",
            "residuals",
            "analysis",
            "state",
            "reason",
            "scientific_discovery",
            "scope",
        }
        or not isinstance(saved["snapshots"], dict)
        or not isinstance(saved["residuals"], dict)
        or not isinstance(saved["acquisitions"], dict)
    ):
        raise IntegrityError("Expected weather question report")
    # Verify the previously published evidence, not only regenerated outputs.
    for snapshot in saved["snapshots"].values():
        ghcn.replay(vault, snapshot)
    for residual in saved["residuals"].values():
        temporal.replay_temporal(vault, residual)
    if saved["analysis"] is not None:
        eagle_eye.replay(vault, saved["analysis"])
    rebuilt = _analysis(vault, saved["plan"], saved["acquisitions"])
    if canonical(rebuilt) != payload:
        raise IntegrityError("Weather question report does not reproduce")
    return rebuilt


def reuse(vault, plan_ref, source_report):
    """Use the entire verified prior native archive for a freshly frozen question.

    This is not an independent observation or replication. Exact station set
    matching prevents a prior question's data from silently answering another.
    """
    old = replay(vault, source_report)
    return analyze(vault, plan_ref, old["acquisitions"])


def result_summary(vault, report):
    evidence = None if report["analysis"] is None else eagle_eye.results(vault, report["analysis"])
    return {
        **report,
        "association": None if evidence is None else evidence["associations"],
        "coverage": None if evidence is None else evidence["coverage"],
        "research_questions": [] if evidence is None else evidence["research_questions"],
    }
