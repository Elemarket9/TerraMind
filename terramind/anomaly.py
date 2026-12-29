"""BARSACK exploratory anomaly candidates, never scientific laws or alerts.

A deterministic past-only rolling median/MAD baseline. The baseline contains only
earlier eligible observations from the same station, element and unit. Source
flagged/missing/unknown values remain in the immutable input snapshot.
"""

from bisect import bisect_left, insort
from collections import defaultdict, deque
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
import json
import io

from .vault import Vault, canonical, IntegrityError
from .ghcn import DATASET, TRANSFORM

ALGORITHM = "barsack.rolling-median-mad.v1"
MAD_NORMAL_SCALE = Decimal("1.4826")
MAX_DERIVED_BYTES = 128 * 1024 * 1024


def median_sorted(values):
    n = len(values)
    if not n:
        raise ValueError("Empty median")
    return values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) / 2


class RollingRobustBaseline:
    def __init__(self, window):
        self.window = window
        self.history = deque()
        self.sorted = []

    def score(self, value, min_history):
        if len(self.history) < min_history:
            return None
        center = median_sorted(self.sorted)
        deviations = sorted(abs(x - center) for x in self.sorted)
        mad = median_sorted(deviations)
        if mad == 0:
            return center, mad, None
        return center, mad, abs(value - center) / (MAD_NORMAL_SCALE * mad)

    def add(self, value):
        if len(self.history) == self.window:
            removed = self.history.popleft()
            self.sorted.pop(bisect_left(self.sorted, removed))
        self.history.append(value)
        insort(self.sorted, value)


@dataclass(frozen=True)
class Observation:
    station: str
    element: str
    unit: str
    when: str
    value: Decimal
    line: int
    slot: int


def analyze(
    vault: Vault, snapshot: str, window: int = 90, min_history: int = 20, threshold: str = "4"
) -> str:
    if not 3 <= min_history <= window <= 3650:
        raise ValueError("Require 3 <= min_history <= window <= 3650")
    try:
        cutoff = Decimal(threshold)
        if not cutoff.is_finite() or not Decimal("0") < cutoff <= Decimal("1000"):
            raise ValueError("Invalid positive anomaly threshold")
    except InvalidOperation as exc:
        raise ValueError("Invalid anomaly threshold") from exc
    source = vault.verify(snapshot)
    if (
        source["schema"] != "terramind.snapshot.v1"
        or source.get("dataset") != DATASET
        or source.get("transform") != TRANSFORM
    ):
        raise ValueError("This algorithm requires a validated GHCN-Daily observation snapshot")
    # Read only this bounded decoded artifact; do not infer values from raw files.
    blob = vault.get(source["observations"]["sha256"])
    if len(blob) > MAX_DERIVED_BYTES:
        raise ValueError("Observation artifact is too large for this analysis")
    series = defaultdict(list)
    counts = {
        "total": 0,
        "missing": 0,
        "quality_flagged": 0,
        "unknown_unit": 0,
        "eligible": 0,
        "insufficient_history": 0,
        "evaluated": 0,
        "candidates": 0,
        "zero_dispersion": 0,
    }
    for line in io.BytesIO(blob):
        row = json.loads(line)
        counts["total"] += 1
        if row["missing"]:
            counts["missing"] += 1
            continue
        if row["quality_flag"] is not None or row.get("local_quality_flags"):
            counts["quality_flagged"] += 1
            continue
        if row["normalized_value"] is None or row["unit"] is None:
            counts["unknown_unit"] += 1
            continue
        value = Decimal(row["normalized_value"])
        if not value.is_finite():
            raise IntegrityError("Nonfinite normalized observation")
        obs = Observation(
            row["station_id"],
            row["element"],
            row["unit"],
            row["observation_date"],
            value,
            row["source_line"],
            row["source_day_slot"],
        )
        series[(obs.station, obs.element, obs.unit)].append(obs)
        counts["eligible"] += 1
    candidates = bytearray()
    with localcontext() as ctx:
        ctx.prec = 40
        for key in sorted(series):
            ordered = sorted(series[key], key=lambda o: o.when)
            if any(a.when == b.when for a, b in zip(ordered, ordered[1:])):
                raise IntegrityError("Multiple observations for one series date")
            baseline = RollingRobustBaseline(window)
            for obs in ordered:
                scored = baseline.score(obs.value, min_history)
                if scored is None:
                    counts["insufficient_history"] += 1
                else:
                    center, mad, z = scored
                    counts["evaluated"] += 1
                    if mad == 0:
                        counts["zero_dispersion"] += 1
                    # Constant history cannot support a normalised z score.
                    kind = (
                        "zero_dispersion_deviation"
                        if mad == 0 and obs.value != center
                        else "robust_deviation"
                        if z is not None and z >= cutoff
                        else None
                    )
                    if kind:
                        candidates.extend(
                            canonical(
                                {
                                    "station_id": obs.station,
                                    "element": obs.element,
                                    "unit": obs.unit,
                                    "date": obs.when,
                                    "value": str(obs.value),
                                    "median": str(center),
                                    "mad": str(mad),
                                    "robust_score": None if z is None else str(z),
                                    "history_size": len(baseline.history),
                                    "kind": kind,
                                    "source_line": obs.line,
                                    "source_day_slot": obs.slot,
                                }
                            )
                        )
                        counts["candidates"] += 1
                        if len(candidates) > MAX_DERIVED_BYTES:
                            raise ValueError("Candidate memory exceeds safe bound")
                # Strict prequential ordering: score first, then update using
                # all eligible observations, including discovered candidates.
                baseline.add(obs.value)
    if counts["total"] != source["observations"]["count"]:
        raise IntegrityError("Snapshot observation count mismatch")
    manifest = {
        "schema": "terramind.analysis.v1",
        "algorithm": ALGORITHM,
        "input_snapshot": snapshot,
        "parameters": {
            "window_observations": window,
            "min_history": min_history,
            "threshold": str(cutoff),
        },
        "counts": counts,
        "candidates": {
            "sha256": vault.put(bytes(candidates)),
            "format": "canonical-jsonl",
            "count": counts["candidates"],
        },
        "interpretation": "Exploratory candidates only; seasonality, multiple comparisons and causality require independent evaluation",
    }
    return vault.publish_manifest(manifest)


def replay_analysis(vault, address):
    record = vault.verify(address)
    if record["schema"] != "terramind.analysis.v1" or record["algorithm"] != ALGORITHM:
        raise ValueError("Unsupported analysis manifest")
    params = record["parameters"]
    reproduced = analyze(
        vault,
        record["input_snapshot"],
        params["window_observations"],
        params["min_history"],
        params["threshold"],
    )
    if reproduced != address:
        raise IntegrityError("Analysis replay changed its content address")
    return reproduced
