"""DREAM: bounded automatic competing-model experiments on photometry.

This tests mathematical explanations of observations, not physical causation.
The proposal only sees a single training quarter; later observations are
passed to a separately replayable frozen-model challenge.
"""

from math import isfinite
import json
from .astronomy import dependencies, replay_kepler, load_photometry
from .vault import canonical, IntegrityError

PROPOSE = "dream.competing-photometry.v1"
CHALLENGE = "challenger.dream-holdout.v1"
MAX_OUTPUT = 64 * 1024 * 1024


def design(t, model, origin, span, np, shift=0.0):
    family = model["family"]
    if family == "constant":
        return np.ones((len(t), 1))
    if family == "linear":
        return np.column_stack((np.ones(len(t)), (t - origin) / span))
    if family == "harmonic":
        phase = (t - origin) * model["frequency"] + shift
        return np.column_stack(
            [
                np.ones(len(t)),
                *[
                    x
                    for k in range(1, model["order"] + 1)
                    for x in (np.sin(2 * np.pi * k * phase), np.cos(2 * np.pi * k * phase))
                ],
            ]
        )
    if family == "box":
        p = model["period"]
        delta = ((t - model["epoch"] + shift * p + p / 2) % p) - p / 2
        return np.column_stack(
            (np.ones(len(t)), (np.abs(delta) <= model["duration"] / 2).astype(float))
        )
    raise ValueError("Unknown DREAM model family")


def fit(t, y, model, origin, span, np):
    a = design(t, model, origin, span, np)
    beta, _, rank, _ = np.linalg.lstsq(a, y, rcond=None)
    if rank != a.shape[1] or not np.isfinite(beta).all():
        return None
    if model["family"] == "box" and beta[1] >= 0:
        return None
    result = {**model, "coefficients": [float(x) for x in beta]}
    residual = y - a @ beta
    return result, float(np.mean(residual**2))


def predict(t, model, origin, span, np, shift=0.0):
    return design(t, model, origin, span, np, shift) @ np.array(model["coefficients"])


def loss(y, p, np):
    delta = y - p
    rmse = float(np.sqrt(np.mean(delta**2)))
    mae = float(np.mean(np.abs(delta)))
    if not isfinite(rmse) or not isfinite(mae):
        raise ValueError("Nonfinite competing-model score")
    return {"rmse": rmse, "mae": mae}


def distinct_peaks(freq, power, separation, np, count=4):
    chosen = []
    for i in np.argsort(-np.where(np.isfinite(power), power, -np.inf), kind="stable"):
        if not np.isfinite(power[i]):
            break
        f = float(freq[i])
        if all(abs(f - x) > separation for x in chosen):
            chosen.append(f)
        if len(chosen) == count:
            break
    return chosen


def propose(
    vault,
    training,
    min_period=0.2,
    max_period=15.0,
    grid_points=12000,
    fit_fraction=0.7,
    channel="pdc",
):
    np, astro, _, BLS = dependencies()
    from astropy.timeseries import LombScargle

    if (
        not 0.1 <= min_period < max_period <= 30
        or not 2000 <= grid_points <= 20000
        or not 0.55 <= fit_fraction <= 0.85
        or channel not in ("pdc", "sap")
    ):
        raise ValueError("Invalid DREAM search parameters")
    replay_kepler(vault, training)
    m, t, f, e = load_photometry(vault, training, channel)
    if len(t) < 400:
        raise ValueError("Too few quality observations")
    origin = float(t[0])
    split = origin + (t[-1] - origin) * fit_fraction
    mask = t < split
    tr, tf = t[mask], f[mask]
    va, vf = t[~mask], f[~mask]
    if len(tr) < 200 or len(va) < 100:
        raise ValueError("Too few samples in chronological partitions")
    span = float(tr[-1] - tr[0])
    cadence = float(np.median(np.diff(tr)))
    if not 0.015 <= cadence <= 0.03:
        raise ValueError("Not supported Kepler long-cadence sampling")
    # Enforce enough cycles in the fitting window for periodic hypotheses.
    effective_max = min(max_period, span / 3)
    if effective_max <= min_period:
        raise ValueError("Training span cannot support the requested periodic search")
    scale = float(np.median(tf))
    y = tf / scale - 1.0
    vy = vf / scale - 1.0
    freq = np.linspace(1 / effective_max, 1 / min_period, grid_points)
    step = float(freq[1] - freq[0])
    separation = 1 / span
    # LS is used only for proposing frequencies from the fit prefix.
    ls = LombScargle(tr - origin, y, fit_mean=True, center_data=True)
    lp = ls.power(freq, method="fast")
    options = []
    rejected = []

    def add(spec, fit_result):
        if fit_result is None:
            rejected.append(spec)
            return
        model, training_mse = fit_result
        score = loss(vy, predict(va, model, origin, span, np), np)
        options.append({**model, "train_rmse": float(np.sqrt(training_mse)), "validation": score})

    for family in ("constant", "linear"):
        spec = {"family": family}
        add(spec, fit(tr, y, spec, origin, span, np))
    # Refine the frequency for each harmonic family using fitting data ONLY.
    for seed in distinct_peaks(freq, lp, separation, np):
        fine = np.linspace(max(freq[0], seed - 2 * step), min(freq[-1], seed + 2 * step), 81)
        for order in (1, 2, 3):
            best = None
            for q in fine:
                spec = {"family": "harmonic", "frequency": float(q), "order": order}
                result = fit(tr, y, spec, origin, span, np)
                if result is not None and (best is None or result[1] < best[1]):
                    best = result
            add({"family": "harmonic", "seed": seed, "order": order}, best)
    durations = [d for d in (0.03, 0.04, 0.06, 0.08, 0.12) if d < min_period / 2 and d >= cadence]
    if durations:
        bls = BLS(tr - origin, tf / scale, e[mask] / scale)
        powers = bls.power(
            1 / freq, np.array(durations), objective="likelihood", method="fast", oversample=10
        ).power
        for seed in distinct_peaks(freq, powers, separation, np):
            fine = np.linspace(max(freq[0], seed - 2 * step), min(freq[-1], seed + 2 * step), 81)
            peak = bls.power(
                1 / fine, np.array(durations), objective="likelihood", method="fast", oversample=10
            )
            if not np.isfinite(peak.power).any():
                rejected.append({"family": "box", "seed": seed})
                continue
            i = int(np.argmax(np.where(np.isfinite(peak.power), peak.power, -np.inf)))
            model = {
                "family": "box",
                "period": float(peak.period[i]),
                "epoch": float(peak.transit_time[i]) + origin,
                "duration": float(peak.duration[i]),
            }
            add(model, fit(tr, y, model, origin, span, np))
    else:
        powers = np.full(len(freq), np.nan)
        rejected.append({"family": "box", "reason": "no_duration_resolved_by_cadence"})
    if not options:
        raise ValueError("No valid competing hypotheses")
    options.sort(key=lambda m: (m["validation"]["rmse"], len(m["coefficients"]), canonical(m)))
    # Record the search landscape, not only the winner.
    grid = bytearray()
    for f, a, b in zip(freq, lp, powers):
        grid.extend(
            canonical(
                {
                    "frequency_cycles_per_day": float(f),
                    "lomb_scargle_power": float(a) if isfinite(a) else None,
                    "box_likelihood": float(b) if isfinite(b) else None,
                }
            )
        )
    return vault.publish_manifest(
        {
            "schema": "terramind.dream-proposal.v1",
            "algorithm": PROPOSE,
            "training": training,
            "target": m["target"],
            "quarter": m["quarter"],
            "training_interval": [float(t[0]), float(t[-1])],
            "fit_end": float(tr[-1]),
            "validation_start": float(va[0]),
            "fit_samples": len(tr),
            "validation_samples": len(va),
            "origin": origin,
            "span": span,
            "median_fit_flux": scale,
            "cadence_days": cadence,
            "parameters": {
                "min_period": min_period,
                "max_period": max_period,
                "grid_points": grid_points,
                "fit_fraction": fit_fraction,
                "channel": channel,
            },
            "effective_max_period": effective_max,
            "software": {"numpy": np.__version__, "astropy": astro.__version__},
            "models": options,
            "rejected": rejected,
            "periodogram": {"sha256": vault.put(bytes(grid)), "count": len(freq)},
            "interpretation": "Automatic bounded grammar competition. Training-prefix fit and internal later validation choose candidate. No physical classification or causal inference.",
        }
    )


def replay_proposal(vault, address):
    m = vault.verify(address)
    if (
        m["schema"] != "terramind.dream-proposal.v1"
        or propose(vault, m["training"], **m["parameters"]) != address
    ):
        raise IntegrityError("DREAM proposal replay mismatch")
    return address


def challenge(
    vault,
    proposal,
    holdouts,
    calibration_fraction=0.15,
    minimum_improvement=0.05,
    minimum_coverage=0.5,
):
    np, _, _, _ = dependencies()
    if (
        not 1 <= len(holdouts) <= 8
        or len(set(holdouts)) != len(holdouts)
        or not 0.05 <= calibration_fraction <= 0.25
        or not 0 < minimum_improvement <= 0.5
        or not 0.5 <= minimum_coverage <= 1
    ):
        raise ValueError("Invalid DREAM holdout challenge parameters")
    p = vault.verify(proposal)
    if p["schema"] != "terramind.dream-proposal.v1":
        raise ValueError("Expected frozen DREAM proposal")
    replay_proposal(vault, proposal)
    models = p["models"]
    chosen = models[0]
    origin, span = p["origin"], p["span"]
    seen = set()
    intervals = []
    checks = []
    output = bytearray()
    for ref in holdouts:
        replay_kepler(vault, ref)
        m = vault.verify(ref)
        low, high = m["metadata"]["TSTART"], m["metadata"]["TSTOP"]
        if (
            m["target"] != p["target"]
            or m["quarter"] <= p["quarter"]
            or m["quarter"] in seen
            or low <= p["training_interval"][1]
        ):
            raise ValueError("Holdout must be same target in a distinct strictly later quarter")
        seen.add(m["quarter"])
        intervals.append((low, high))
        for channel in ("pdc", "sap"):
            _, t, f, e = load_photometry(vault, ref, channel)
            cutoff = low + (high - low) * calibration_fraction
            a = t < cutoff
            tc, fc = t[a], f[a]
            te, fe = t[~a], f[~a]
            expected = max(1, (high - cutoff) / p["cadence_days"])
            coverage = len(te) / expected
            entry = {
                "holdout": ref,
                "quarter": m["quarter"],
                "channel": channel,
                "calibration_samples": len(tc),
                "evaluation_samples": len(te),
                "coverage": coverage,
            }
            if len(tc) < 30 or len(te) < 100 or coverage < minimum_coverage:
                checks.append(
                    {**entry, "status": "insufficient", "reason": "insufficient_coverage"}
                )
                continue
            # Cross-quarter aperture nuisance normalization: only the earlier
            # calibration prefix is used; never fit period, phase or waveform.
            scale = float(np.median(fc))
            yc = fc / scale - 1.0
            ye = fe / scale - 1.0

            def scoring(model, phase=0.0):
                offset = float(np.median(yc - predict(tc, model, origin, span, np, phase)))
                yhat = predict(te, model, origin, span, np, phase) + offset
                return {**loss(ye, yhat, np), "calibration_offset": offset}, yhat

            scores = []
            for i, model in enumerate(models):
                score, yhat = scoring(model)
                scores.append({"model_index": i, "family": model["family"], **score})
                if i == 0:
                    # Store the chosen prediction, actual and residual for each
                    # evaluation sample; competing model scores all retained.
                    for t0, y0, p0 in zip(te, ye, yhat):
                        output.extend(
                            canonical(
                                {
                                    "holdout": ref,
                                    "channel": channel,
                                    "bkjd": float(t0),
                                    "observed_normalized": float(y0),
                                    "prediction": float(p0),
                                    "residual": float(y0 - p0),
                                }
                            )
                        )
                    if len(output) > MAX_OUTPUT:
                        raise ValueError("DREAM evidence exceeds output bound")
            winner = scores[0]["rmse"]
            simple = min(s["rmse"] for s in scores if s["family"] in ("constant", "linear"))
            alternative = min(scores[1:], key=lambda m: m["rmse"]) if len(scores) > 1 else None
            phase_scores = []
            periodic = chosen["family"] in ("harmonic", "box")
            if periodic:
                period = (
                    1 / chosen["frequency"] if chosen["family"] == "harmonic" else chosen["period"]
                )
                phase_scores = [
                    {"shift": phase, **scoring(chosen, phase)[0]} for phase in (0.25, 0.5, 0.75)
                ]
                control = min(s["rmse"] for s in phase_scores)
                improvement = 1 - winner / simple if simple > 0 else 0.0
                control_improvement = 1 - winner / control if control > 0 else 0.0
                alternative_beats = alternative is not None and alternative["rmse"] < winner * (
                    1 - minimum_improvement
                )
                enough_cycles = (high - cutoff) / period >= 3
                status = (
                    "insufficient"
                    if not enough_cycles
                    else "supports"
                    if improvement >= minimum_improvement
                    and control_improvement >= minimum_improvement
                    and not alternative_beats
                    else "challenges"
                )
            else:
                improvement = 1 - winner / simple if simple > 0 else 0.0
                control_improvement = None
                status = (
                    "challenges_nonperiodic_selection"
                    if alternative is not None
                    and alternative["rmse"] < winner * (1 - minimum_improvement)
                    else "no_periodic_candidate_selected"
                )
            # One-step persistence is a separate diagnostic, NOT the same
            # information set as the frozen multi-step model.
            gaps = np.diff(te)
            adjacent = (gaps > 0) & (gaps <= 1.5 * p["cadence_days"])
            persistence = (
                float(np.sqrt(np.mean(np.diff(ye)[adjacent] ** 2))) if adjacent.any() else None
            )
            checks.append(
                {
                    **entry,
                    "status": status,
                    "scores": scores,
                    "phase_controls": phase_scores,
                    "improvement_vs_best_simple": improvement,
                    "improvement_vs_best_shift": control_improvement,
                    "best_other_model": alternative,
                    "one_step_persistence_rmse_different_information_set": persistence,
                }
            )
    intervals.sort()
    if any(b[0] <= a[1] for a, b in zip(intervals, intervals[1:])):
        raise ValueError("Overlapping DREAM holdouts")
    status = {c["status"] for c in checks}
    verdict = (
        "insufficient_evidence"
        if "insufficient" in status
        else "nonperiodic_selection_challenged"
        if "challenges_nonperiodic_selection" in status
        else "no_periodic_candidate_selected"
        if "no_periodic_candidate_selected" in status
        else "criteria_not_met"
        if "challenges" in status
        else "survives_registered_checks"
    )
    return vault.publish_manifest(
        {
            "schema": "terramind.dream-challenge.v1",
            "algorithm": CHALLENGE,
            "proposal": proposal,
            "holdouts": list(holdouts),
            "parameters": {
                "calibration_fraction": calibration_fraction,
                "minimum_improvement": minimum_improvement,
                "minimum_coverage": minimum_coverage,
            },
            "checks": checks,
            "verdict": verdict,
            "predictions": {"sha256": vault.put(bytes(output)), "count": len(output.splitlines())},
            "interpretation": "Frozen mathematical candidates challenged against later observations, simple alternatives and shifted phase; prefix-only nuisance calibration. No physical causal law or significance claim; red noise, alias, flux calibration and sensor effects remain alternatives.",
        }
    )


def replay_challenge(vault, address):
    m = vault.verify(address)
    if (
        m["schema"] != "terramind.dream-challenge.v1"
        or challenge(vault, m["proposal"], m["holdouts"], **m["parameters"]) != address
    ):
        raise IntegrityError("DREAM challenge replay mismatch")
    return address
