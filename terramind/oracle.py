"""ORACLE: fixed chronological forecast selection, calibration and scoring.

Observational archives may contain revisions. Historical backtests are not
live forecasts. A separate immutable issuance records prospective targets and
can be scored against a subsequently acquired source snapshot.
"""

from datetime import date, datetime, timedelta, timezone
from bisect import bisect_left, bisect_right
from math import ceil, isfinite, sqrt
from statistics import median
import json
from .solar import SOURCES, replay_solar
from .challenger import series
from .ghcn import replay as replay_ghcn
from .temporal import read_series
from .vault import canonical, IntegrityError

FIT = "oracle.daily-forecast.v1"
EVAL = "oracle.historical-evaluation.v1"
ISSUE = "oracle.forecast-issuance.v1"
RESOLVE = "oracle.forecast-resolution.v1"
DAY = timedelta(days=1)
MODELS = ("persistence", "trailing_median", "seasonal_analog", "ridge")
LAGS = (1, 2, 3, 7, 14, 28)
MAX_OUTPUT = 64 * 1024 * 1024


def np_module():
    try:
        import numpy as np
    except ImportError as exc:
        raise ValueError("ORACLE requires optional NumPy (requirements-astronomy.txt)") from exc
    return np


def read_daily(vault, address, element):
    m = vault.verify(address)
    if m["schema"] == "terramind.daily-series.v1":
        if element is not None:
            raise ValueError("Solar series has fixed element")
        sid, values = series(vault, address)
        unit = m["series"]["unit"]
        acquisition = vault.verify(m["source_acquisition"])["acquired_at"]
    elif m["schema"] == "terramind.snapshot.v1":
        if not element:
            raise ValueError("GHCN forecasts require an explicit element")
        replay_ghcn(vault, address)
        station, unit, observations, _ = read_series(vault, address, element)
        sid = f"ghcn:{station['station_id']}:{element}"
        values = {d: o.value for d, o in observations.items()}
        acquisition = (
            vault.verify(m["acquisitions"]["version_after"])["acquired_at"]
            if m.get("acquisitions")
            else None
        )
    else:
        raise ValueError("Expected native daily observational series")
    values = {d: float(v) for d, v in values.items()}
    if not all(isfinite(v) for v in values.values()):
        raise IntegrityError("Nonfinite daily forecast observations")
    return sid, unit, values, acquisition


def calendar_analog(data, target, origin):
    samples = []
    for years in (1, 2, 3):
        try:
            d = target.replace(year=target.year - years)
        except ValueError:  # leap date absent in analog year
            continue
        if d <= origin and d in data:
            samples.append(data[d])
    return median(samples) if len(samples) >= 2 else None


def features(data, origin, horizon):
    if origin not in data:
        return None
    if not all(origin - k * DAY in data for k in LAGS):
        return None
    current = data[origin]
    history = [data[origin - k * DAY] for k in range(7) if origin - k * DAY in data]
    if len(history) < 5:
        return None
    trail = float(median(history))
    seasonal = calendar_analog(data, origin + horizon * DAY, origin)
    if seasonal is None:
        return None
    return (
        current,
        trail,
        float(seasonal),
        [data[origin - k * DAY] - current for k in LAGS] + [trail - current, seasonal - current],
    )


def predict(feat, model):
    current, trail, seasonal, x = feat
    if model is None:
        raise ValueError("Missing model")
    ridge = (
        current
        + model["intercept"]
        + sum(
            (v - m) / s * b
            for v, m, s, b in zip(x, model["means"], model["scales"], model["coefficients"])
        )
    )
    values = {
        "persistence": current,
        "trailing_median": trail,
        "seasonal_analog": seasonal,
        "ridge": ridge,
    }
    if not all(isfinite(v) for v in values.values()):
        raise ValueError("Nonfinite forecast")
    return values


def origins(data, start, end, horizon):
    # Target must be strictly inside the same partition, and all features
    # are evaluated against observations <= origin only.
    for origin in sorted(d for d in data if start <= d < end):
        target = origin + horizon * DAY
        if target >= end or target not in data:
            continue
        feat = features(data, origin, horizon)
        if feat is not None:
            yield origin, target, feat, data[target]


def train_ridge(rows, regularization, np):
    x = np.asarray([r[2][3] for r in rows], dtype=float)
    y = np.asarray([r[3] - r[2][0] for r in rows], dtype=float)
    mean = x.mean(axis=0)
    scale = x.std(axis=0)
    scale = np.where(scale > 1e-12, scale, 1.0)
    z = (x - mean) / scale
    center = float(y.mean())
    weights = np.linalg.solve(z.T @ z + regularization * np.eye(z.shape[1]), z.T @ (y - center))
    if not np.isfinite(weights).all() or not isfinite(center):
        raise ValueError("Nonfinite trained coefficients")
    return {
        "means": mean.tolist(),
        "scales": scale.tolist(),
        "intercept": center,
        "coefficients": weights.tolist(),
    }


def mae(errors):
    return sum(abs(x) for x in errors) / len(errors)


def quantile_radius(errors, alpha):
    if not errors:
        raise ValueError("Empty calibration scores")
    # Finite-sample split-conformal order statistic. Dependence and
    # nonstationarity invalidate an unconditional coverage guarantee.
    k = ceil((len(errors) + 1) * (1 - alpha))
    if not 1 <= k <= len(errors):
        raise ValueError("Insufficient calibration for requested coverage")
    return sorted(abs(x) for x in errors)[k - 1]


def metrics(actual, pred, radius, alpha):
    if len(actual) != len(pred) or not actual:
        raise ValueError("Need matched forecast/observation pairs")
    error = [y - p for y, p in zip(actual, pred)]
    interval_scores = [2 * radius + (2 / alpha) * max(0.0, abs(e) - radius) for e in error]
    return {
        "count": len(error),
        "mae": mae(error),
        "rmse": sqrt(sum(e * e for e in error) / len(error)),
        "bias_observed_minus_forecast": sum(error) / len(error),
        "empirical_coverage": sum(abs(e) <= radius for e in error) / len(error),
        "mean_interval_width": 2 * radius,
        "mean_interval_score": sum(interval_scores) / len(error),
    }


def parameters(
    fit_start, fit_end, selection_end, calibration_end, horizons, alpha, regularization, minimum
):
    a, b, c, d = map(date.fromisoformat, (fit_start, fit_end, selection_end, calibration_end))
    if not date(1900, 1, 1) <= a < b < c < d <= date(2100, 1, 1) or (d - a).days > 36525:
        raise ValueError("Invalid chronological model boundaries")
    if (
        not 1 <= len(horizons) <= 5
        or sorted(set(horizons)) != list(horizons)
        or any(type(h) is not int or not 1 <= h <= 30 for h in horizons)
        or not 0.01 <= alpha <= 0.4
        or not 0 < regularization <= 10000
        or type(minimum) is not int
        or not 30 <= minimum <= 10000
    ):
        raise ValueError("Invalid forecast settings")
    return a, b, c, d


def fit_oracle(
    vault,
    source,
    fit_start,
    fit_end,
    selection_end,
    calibration_end,
    element=None,
    horizons=(1, 7, 30),
    alpha=0.1,
    regularization=10.0,
    minimum=180,
):
    np = np_module()
    a, b, c, d = parameters(
        fit_start, fit_end, selection_end, calibration_end, horizons, alpha, regularization, minimum
    )
    sid, unit, data, _ = read_daily(vault, source, element)
    results = {}
    audit = bytearray()
    for h in horizons:
        training = list(origins(data, a, b, h))
        selection = list(origins(data, b, c, h))
        calibration = list(origins(data, c, d, h))
        if min(len(training), len(selection), len(calibration)) < minimum:
            raise ValueError(
                f"Insufficient common-support fit/selection/calibration for {h}-day horizon"
            )
        model = train_ridge(training, regularization, np)
        errors = {k: [] for k in MODELS}
        for origin, target, feat, actual in selection:
            preds = predict(feat, model)
            for k in MODELS:
                errors[k].append(actual - preds[k])
            audit.extend(
                canonical(
                    {
                        "horizon": h,
                        "partition": "selection",
                        "origin": origin.isoformat(),
                        "target": target.isoformat(),
                        "actual": actual,
                        "forecasts": preds,
                    }
                )
            )
        scores = {k: mae(errors[k]) for k in MODELS}
        selected = min(MODELS, key=lambda k: (scores[k], MODELS.index(k)))
        errors = {k: [] for k in MODELS}
        for origin, target, feat, actual in calibration:
            preds = predict(feat, model)
            for k in MODELS:
                errors[k].append(actual - preds[k])
            audit.extend(
                canonical(
                    {
                        "horizon": h,
                        "partition": "calibration",
                        "origin": origin.isoformat(),
                        "target": target.isoformat(),
                        "actual": actual,
                        "forecasts": preds,
                    }
                )
            )
        if len(audit) > MAX_OUTPUT:
            raise ValueError("Forecast evidence exceeds bound")
        results[str(h)] = {
            "ridge": model,
            "fit_count": len(training),
            "selection_count": len(selection),
            "calibration_count": len(calibration),
            "selection_mae": scores,
            "selected": selected,
            "radii": {k: quantile_radius(errors[k], alpha) for k in MODELS},
        }
    return vault.publish_manifest(
        {
            "schema": "terramind.oracle-model.v1",
            "algorithm": FIT,
            "source": source,
            "series_id": sid,
            "unit": unit,
            "parameters": {
                "fit_start": fit_start,
                "fit_end": fit_end,
                "selection_end": selection_end,
                "calibration_end": calibration_end,
                "element": element,
                "horizons": list(horizons),
                "alpha": alpha,
                "regularization": regularization,
                "minimum": minimum,
            },
            "software": {"numpy": np.__version__},
            "models": results,
            "audit": {"sha256": vault.put(bytes(audit)), "count": len(audit.splitlines())},
            "interpretation": "Direct ridge and simple baseline comparison; disjoint fit, selection and residual calibration intervals. Retrospective data may contain revisions; coverage not guaranteed.",
        }
    )


def replay_model(vault, address):
    m = vault.verify(address)
    if (
        m["schema"] != "terramind.oracle-model.v1"
        or fit_oracle(vault, m["source"], **m["parameters"]) != address
    ):
        raise IntegrityError("ORACLE model replay mismatch")
    return address


def compatible(vault, model, source):
    sid, unit, data, acquired = read_daily(vault, source, model["parameters"]["element"])
    if sid != model["series_id"] or unit != model["unit"]:
        raise ValueError("Incompatible forecast observation stream")
    return data, acquired


def evaluate(vault, model, source, end):
    m = vault.verify(model)
    if m["schema"] != "terramind.oracle-model.v1":
        raise ValueError("Expected frozen ORACLE model")
    replay_model(vault, model)
    data, _ = compatible(vault, m, source)
    start = date.fromisoformat(m["parameters"]["calibration_end"])
    stop = date.fromisoformat(end)
    if not start < stop or (stop - start).days > 36525:
        raise ValueError("Evaluation must be a bounded later interval")
    out = bytearray()
    reports = {}
    for hs, fit in m["models"].items():
        h = int(hs)
        rows = list(origins(data, start, stop, h))
        observed = []
        predicted = {k: [] for k in MODELS}
        for origin, target, feat, actual in rows:
            p = predict(feat, fit["ridge"])
            observed.append(actual)
            for k in MODELS:
                predicted[k].append(p[k])
            out.extend(
                canonical(
                    {
                        "horizon": h,
                        "origin": origin.isoformat(),
                        "target": target.isoformat(),
                        "actual": actual,
                        "forecasts": p,
                        "selected": fit["selected"],
                    }
                )
            )
        if len(out) > MAX_OUTPUT:
            raise ValueError("Evaluation artifact exceeds bound")
        possible = max(0, (stop - start).days - h)
        scores = (
            {
                k: metrics(observed, predicted[k], fit["radii"][k], m["parameters"]["alpha"])
                for k in MODELS
            }
            if observed
            else {}
        )
        reports[hs] = {
            "selected": fit["selected"],
            "possible_origins": possible,
            "matched": len(rows),
            "coverage_of_origins": len(rows) / possible if possible else 0.0,
            "scores": scores,
            "status": "evaluated" if len(rows) >= m["parameters"]["minimum"] else "insufficient",
        }
    return vault.publish_manifest(
        {
            "schema": "terramind.oracle-evaluation.v1",
            "algorithm": EVAL,
            "model": model,
            "source": source,
            "start": start.isoformat(),
            "end": end,
            "reports": reports,
            "rows": {"sha256": vault.put(bytes(out)), "count": len(out.splitlines())},
            "interpretation": "Rolling-origin historical evaluation with fixed fitted model, selection and interval calibration; no holdout tuning. Historical source may be revised.",
        }
    )


def parse_utc(value):
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("Explicit UTC timestamp required")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def rolling_error_history(data, fit, h, start, end):
    # Store residuals indexed by target, not by originating time.
    dates = []
    errors = {k: [] for k in MODELS}
    for origin, target, feat, actual in origins(data, start, end, h):
        pred = predict(feat, fit["ridge"])
        dates.append(target)
        for k in MODELS:
            errors[k].append(actual - pred[k])
    return dates, errors


def rolling_radii(history, origin, window_days, minimum, alpha):
    dates, errors = history
    left = bisect_left(dates, origin - (window_days - 1) * DAY)
    right = bisect_right(dates, origin)
    # Only already resolved target dates can influence the current interval.
    if right - left < minimum:
        return None, right - left
    return {k: quantile_radius(v[left:right], alpha) for k, v in errors.items()}, right - left


def dynamic_metrics(actual, pred, radii, alpha):
    if not len(actual) == len(pred) == len(radii) or not actual:
        raise ValueError("Need matched adaptive scores")
    err = [y - p for y, p in zip(actual, pred)]
    return {
        "count": len(err),
        "mae": mae(err),
        "rmse": sqrt(sum(e * e for e in err) / len(err)),
        "bias_observed_minus_forecast": sum(err) / len(err),
        "empirical_coverage": sum(abs(e) <= r for e, r in zip(err, radii)) / len(err),
        "mean_interval_width": sum(2 * r for r in radii) / len(err),
        "mean_interval_score": sum(
            2 * r + (2 / alpha) * max(0.0, abs(e) - r) for e, r in zip(err, radii)
        )
        / len(err),
    }


def validate_rolling(window_days, minimum_resolved):
    if (
        type(window_days) is not int
        or type(minimum_resolved) is not int
        or not 90 <= window_days <= 730
        or not 30 <= minimum_resolved <= window_days
    ):
        raise ValueError("Invalid bounded rolling calibration")


def evaluate_adaptive(vault, model, source, end, window_days=365, minimum_resolved=180):
    validate_rolling(window_days, minimum_resolved)
    m = vault.verify(model)
    if m["schema"] != "terramind.oracle-model.v1":
        raise ValueError("Expected frozen ORACLE model")
    replay_model(vault, model)
    data, _ = compatible(vault, m, source)
    start = date.fromisoformat(m["parameters"]["calibration_end"])
    history_start = date.fromisoformat(m["parameters"]["selection_end"])
    stop = date.fromisoformat(end)
    if not start < stop or (stop - start).days > 36525:
        raise ValueError("Evaluation must be a bounded later interval")
    out = bytearray()
    reports = {}
    alpha = m["parameters"]["alpha"]
    for hs, fit in m["models"].items():
        h = int(hs)
        history = rolling_error_history(data, fit, h, history_start, stop)
        observed = []
        predicted = {k: [] for k in MODELS}
        radius = {k: [] for k in MODELS}
        abstentions = 0
        for origin, target, feat, actual in origins(data, start, stop, h):
            radii, support = rolling_radii(history, origin, window_days, minimum_resolved, alpha)
            if radii is None:
                abstentions += 1
                continue
            pred = predict(feat, fit["ridge"])
            observed.append(actual)
            for k in MODELS:
                predicted[k].append(pred[k])
                radius[k].append(radii[k])
            out.extend(
                canonical(
                    {
                        "horizon": h,
                        "origin": origin.isoformat(),
                        "target": target.isoformat(),
                        "actual": actual,
                        "forecasts": pred,
                        "radii": radii,
                        "resolved_error_support": support,
                    }
                )
            )
        if len(out) > MAX_OUTPUT:
            raise ValueError("Adaptive evidence exceeds bound")
        possible = max(0, (stop - start).days - h)
        scores = (
            {k: dynamic_metrics(observed, predicted[k], radius[k], alpha) for k in MODELS}
            if observed
            else {}
        )
        selected = fit["selected"]
        coverage = scores[selected]["empirical_coverage"] if scores else None
        reports[hs] = {
            "selected": selected,
            "matched": len(observed),
            "possible_origins": possible,
            "interval_abstentions": abstentions,
            "coverage_of_origins": len(observed) / possible if possible else 0.0,
            "scores": scores,
            "coverage_diagnostic": "insufficient"
            if len(observed) < m["parameters"]["minimum"]
            else "below_nominal"
            if coverage is not None and coverage < 1 - alpha - 0.05
            else "within_five_percentage_points_or_above",
        }
    return vault.publish_manifest(
        {
            "schema": "terramind.oracle-evaluation.v1",
            "algorithm": EVAL,
            "model": model,
            "source": source,
            "start": start.isoformat(),
            "end": end,
            "interval_method": "rolling-resolved-errors",
            "window_days": window_days,
            "minimum_resolved": minimum_resolved,
            "reports": reports,
            "rows": {"sha256": vault.put(bytes(out)), "count": len(out.splitlines())},
            "interpretation": "Exploratory adaptive calibration after fixed-interval undercoverage; per-origin only already resolved targets. Same historical evaluation cannot independently certify a method adapted after reviewing it.",
        }
    )


def _issue(vault, model, source, issued_at, window_days=None, minimum_resolved=None):
    m = vault.verify(model)
    if m["schema"] != "terramind.oracle-model.v1":
        raise ValueError("Expected frozen ORACLE model")
    replay_model(vault, model)
    data, acquired = compatible(vault, m, source)
    issued = parse_utc(issued_at)
    if acquired is None or parse_utc(acquired) > issued:
        raise ValueError("Prospective forecast requires previously acquired native source data")
    _, model_acquired = compatible(vault, m, m["source"])
    if model_acquired is None or parse_utc(model_acquired) > issued:
        raise ValueError("Training archive was unavailable at issuance")
    if window_days is not None:
        validate_rolling(window_days, minimum_resolved)
    prior = [d for d in data if d < issued.date()]
    if not prior:
        raise ValueError("No previously reported daily observation")
    origin = max(prior)
    if (issued.date() - origin).days > 3 or origin < date.fromisoformat(
        m["parameters"]["calibration_end"]
    ):
        raise ValueError("No recent post-calibration observation for prospective issuance")
    rows = []
    for hs, fit in m["models"].items():
        h = int(hs)
        target = origin + h * DAY
        if target < issued.date() or target in data:
            continue
        feat = features(data, origin, h)
        if feat is None:
            rows.append(
                {"horizon": h, "target": target.isoformat(), "status": "insufficient_input"}
            )
            continue
        preds = predict(feat, fit["ridge"])
        selected = fit["selected"]
        point = preds[selected]
        radii = fit["radii"]
        support = None
        if window_days is not None:
            history = rolling_error_history(
                data, fit, h, date.fromisoformat(m["parameters"]["selection_end"]), origin + DAY
            )
            radii, support = rolling_radii(
                history, origin, window_days, minimum_resolved, m["parameters"]["alpha"]
            )
            if radii is None:
                rows.append(
                    {
                        "horizon": h,
                        "target": target.isoformat(),
                        "status": "insufficient_resolved_errors",
                    }
                )
                continue
        radius = radii[selected]
        # Daily value may already partly exist on the issuance day. For
        # prospective solar 20 UTC measurements require issuance before 20 UTC.
        if target == issued.date() and (
            m["series_id"] != "penticton-adjusted-f107-2000utc" or issued.hour >= 20
        ):
            continue
        rows.append(
            {
                "horizon": h,
                "target": target.isoformat(),
                "status": "forecast",
                "selected": selected,
                "point": point,
                "lower": point - radius,
                "upper": point + radius,
                "alternative_points": preds,
                "radii": radii,
                **({"resolved_error_support": support} if window_days is not None else {}),
            }
        )
    if not any(r["status"] == "forecast" for r in rows):
        raise ValueError("No eligible prospective target")
    return vault.publish_manifest(
        {
            "schema": "terramind.oracle-issuance.v1",
            "algorithm": ISSUE,
            "model": model,
            "source": source,
            "issued_at": issued_at,
            "origin": origin.isoformat(),
            "series_id": m["series_id"],
            "unit": m["unit"],
            "alpha": m["parameters"]["alpha"],
            "forecasts": rows,
            **(
                {
                    "interval_method": "rolling-resolved-errors",
                    "window_days": window_days,
                    "minimum_resolved": minimum_resolved,
                    "calibration_status": "experimental; prospective coverage unverified",
                }
                if window_days is not None
                else {}
            ),
            "interpretation": "Recorded prospective research forecast. Local clock is not independent timestamp authentication; intervals are nominal and not safety warnings.",
        }
    )


def issue(vault, model, source, window_days=None, minimum_resolved=None):
    issued = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    return _issue(vault, model, source, issued, window_days, minimum_resolved)


def resolve(vault, issuance, source):
    f = vault.verify(issuance)
    if f["schema"] != "terramind.oracle-issuance.v1":
        raise ValueError("Expected forecast issuance")
    if (
        _issue(
            vault,
            f["model"],
            f["source"],
            f["issued_at"],
            f.get("window_days"),
            f.get("minimum_resolved"),
        )
        != issuance
    ):
        raise IntegrityError("Forecast issuance replay mismatch")
    m = vault.verify(f["model"])
    data, acquired = compatible(vault, m, source)
    if acquired is None or parse_utc(acquired) <= parse_utc(f["issued_at"]):
        raise ValueError("Resolution requires a later native source acquisition")
    observed = []
    for row in f["forecasts"]:
        target = date.fromisoformat(row["target"])
        if row["status"] != "forecast" or target not in data or target > parse_utc(acquired).date():
            observed.append(
                {"target": row["target"], "horizon": row["horizon"], "status": "not_observed"}
            )
            continue
        if target == parse_utc(acquired).date() and (
            m["series_id"] != "penticton-adjusted-f107-2000utc" or parse_utc(acquired).hour < 20
        ):
            observed.append(
                {"target": row["target"], "horizon": row["horizon"], "status": "not_observed"}
            )
            continue
        y = data[target]
        scores = {
            k: metrics([y], [p], row["radii"][k], f["alpha"])
            for k, p in row["alternative_points"].items()
        }
        observed.append(
            {
                "target": row["target"],
                "horizon": row["horizon"],
                "status": "observed",
                "actual": y,
                "selected": row["selected"],
                "scores": scores,
            }
        )
    return vault.publish_manifest(
        {
            "schema": "terramind.oracle-resolution.v1",
            "algorithm": RESOLVE,
            "issuance": issuance,
            "source": source,
            "acquired_at": acquired,
            "results": observed,
            "interpretation": "Scores fixed previously issued forecasts using later archived observations. A report does not overwrite issuance or previous resolutions.",
        }
    )


def replay_oracle(vault, address):
    m = vault.verify(address)
    schema = m["schema"]
    if schema == "terramind.oracle-model.v1":
        return replay_model(vault, address)
    if schema == "terramind.oracle-evaluation.v1":
        result = (
            evaluate_adaptive(
                vault, m["model"], m["source"], m["end"], m["window_days"], m["minimum_resolved"]
            )
            if m.get("interval_method") == "rolling-resolved-errors"
            else evaluate(vault, m["model"], m["source"], m["end"])
        )
    elif schema == "terramind.oracle-issuance.v1":
        result = _issue(
            vault,
            m["model"],
            m["source"],
            m["issued_at"],
            m.get("window_days"),
            m.get("minimum_resolved"),
        )
    elif schema == "terramind.oracle-resolution.v1":
        result = resolve(vault, m["issuance"], m["source"])
    else:
        raise ValueError("Unknown ORACLE artifact")
    if result != address:
        raise IntegrityError("ORACLE replay changed its address")
    return result
