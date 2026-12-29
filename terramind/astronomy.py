"""Native public Kepler photometry and a constrained, reproducible GENESIS search.

The model is an exploratory periodic box-shaped dimming hypothesis, not an
exoplanet classification, orbit measurement or discovery claim.
"""

from math import isfinite
import json
import re
from urllib.parse import urlsplit
from .vault import canonical, digest, IntegrityError

DECODE = "barsack.kepler-lightcurve.v1"
SEARCH = "genesis.periodic-dimming.v1"
CHALLENGE = "challenger.frozen-ephemeris.v1"
MAX_FILE = 16 * 1024 * 1024
MAX_ROWS = 100_000
MAX_OUTPUT = 64 * 1024 * 1024
FIELDS = (
    "TIME",
    "CADENCENO",
    "SAP_FLUX",
    "SAP_FLUX_ERR",
    "PDCSAP_FLUX",
    "PDCSAP_FLUX_ERR",
    "SAP_QUALITY",
)


def dependencies():
    try:
        import numpy as np
        import astropy
        from astropy.io import fits
        from astropy.timeseries import BoxLeastSquares
    except ImportError as exc:
        raise ValueError("Astronomy requires optional requirements-astronomy.txt") from exc
    return np, astropy, fits, BoxLeastSquares


def decode_kepler(vault, acquisition, mirror=None):
    np, astro, fits, _ = dependencies()
    record = vault.verify(acquisition)
    url = urlsplit(record.get("source_uri", ""))
    match = re.fullmatch(
        r"/pub/kepler/lightcurves/(\d{4})/(\d{9})/kplr(\d{9})-\d{13}_llc\.fits", url.path
    )
    if (
        record["schema"] != "terramind.acquisition.v1"
        or record["provider"] != "NASA-MAST-KEPLER"
        or record["origin"] != "https"
        or url.scheme != "https"
        or url.netloc != "archive.stsci.edu"
        or url.query
        or url.fragment
        or record["byte_size"] > MAX_FILE
        or not match
        or match[1] != match[2][:4]
        or match[2] != match[3]
    ):
        raise ValueError("Expected bounded public nominal MAST Kepler light curve")
    target = int(match[2])
    if mirror is not None:
        copy = vault.verify(mirror)
        mirror_url = (
            "https://stpubdata.s3.amazonaws.com/kepler/public/lightcurves/"
            + match[1]
            + "/"
            + match[2]
            + "/"
            + url.path.rsplit("/", 1)[-1]
        )
        if (
            mirror == acquisition
            or copy["schema"] != "terramind.acquisition.v1"
            or copy["provider"] != "NASA-MAST-KEPLER"
            or copy["origin"] != "https"
            or copy["source_uri"] != mirror_url
            or copy["sha256"] != record["sha256"]
            or copy["byte_size"] != record["byte_size"]
        ):
            raise IntegrityError("Independent public archive copy does not match source bytes")
    if record["dataset_version"].startswith('"') and record["dataset_version"] != record["etag"]:
        raise IntegrityError("Kepler source revision mismatch")
    counts = {"total": 0, "usable_pdc": 0, "usable_sap": 0, "flagged": 0, "invalid_time": 0}
    output = bytearray()
    with fits.open(
        vault._path("objects", record["sha256"]),
        mode="readonly",
        memmap=False,
        lazy_load_hdus=False,
        checksum=False,
    ) as hdus:
        hdus.verify("exception")
        primary = hdus[0].header
        if (
            "LIGHTCURVE" not in hdus
            or primary.get("TELESCOP") != "Kepler"
            or primary.get("KEPLERID") != target
            or str(primary.get("OBSMODE", "")).strip() != "long cadence"
        ):
            raise ValueError("Kepler target or observing mode mismatch")
        integrity = []
        for hdu in hdus:
            c = hdu.verify_checksum() if "CHECKSUM" in hdu.header else None
            d = hdu.verify_datasum() if "DATASUM" in hdu.header else None
            if d is not None and d != 1:
                raise IntegrityError("Kepler FITS DATASUM mismatch")
            if c != 1 and mirror is None:
                raise IntegrityError(
                    "Missing or failed provider CHECKSUM; matching official public archive copy required"
                )
            integrity.append({"hdu": hdu.name, "checksum": c, "datasum": d})
        hdu = hdus["LIGHTCURVE"]
        header = hdu.header
        if (
            not isinstance(hdu, fits.BinTableHDU)
            or header.get("KEPLERID") != target
            or header.get("TIMESYS") != "TDB"
            or header.get("TIMEREF") != "SOLARSYSTEM"
            or header.get("TIMEUNIT") != "d"
            or header.get("BJDREFI") != 2454833
            or float(header.get("BJDREFF", 1)) != 0
            or not 1 <= header.get("NAXIS2", 0) <= MAX_ROWS
            or not set(FIELDS) <= set(hdu.columns.names)
        ):
            raise ValueError("Unsupported Kepler light-curve time system, columns or bounds")
        if hdu.columns["TIME"].unit != "BJD - 2454833" or any(
            hdu.columns[n].unit != "e-/s" for n in FIELDS[2:6]
        ):
            raise ValueError("Unsupported Kepler photometry units")
        if (
            type(primary.get("QUARTER")) is not int
            or not 0 <= primary["QUARTER"] <= 17
            or type(primary.get("DATA_REL")) is not int
            or not 1 <= primary["DATA_REL"] <= 100
        ):
            raise ValueError("Missing Kepler quarter or data release")
        table = hdu.data
        seen = set()
        previous = None
        low, high = float(header["TSTART"]), float(header["TSTOP"])
        if not isfinite(low) or not isfinite(high) or not 0 < high - low <= 180:
            raise ValueError("Invalid nominal Kepler time bounds")
        for i in range(len(table)):
            row = {"index": i}
            for n in FIELDS:
                v = table[n][i]
                row[n] = (
                    int(v)
                    if n in ("CADENCENO", "SAP_QUALITY")
                    else float(v)
                    if np.isfinite(v)
                    else None
                )
            time = row["TIME"]
            if row["CADENCENO"] in seen:
                raise IntegrityError("Duplicate Kepler cadence")
            seen.add(row["CADENCENO"])
            if time is not None:
                if (
                    previous is not None and time <= previous
                ) or not low - 0.1 <= time <= high + 0.1:
                    raise IntegrityError("Kepler timestamps out of order or outside nominal bounds")
                previous = time
            quality = row["SAP_QUALITY"] == 0 and time is not None
            row["usable_pdc"] = (
                quality
                and row["PDCSAP_FLUX"] is not None
                and row["PDCSAP_FLUX"] > 0
                and row["PDCSAP_FLUX_ERR"] is not None
                and row["PDCSAP_FLUX_ERR"] > 0
            )
            row["usable_sap"] = (
                quality
                and row["SAP_FLUX"] is not None
                and row["SAP_FLUX"] > 0
                and row["SAP_FLUX_ERR"] is not None
                and row["SAP_FLUX_ERR"] > 0
            )
            counts["flagged"] += row["SAP_QUALITY"] != 0
            counts["invalid_time"] += time is None
            counts["total"] += 1
            counts["usable_pdc"] += row["usable_pdc"]
            counts["usable_sap"] += row["usable_sap"]
            output.extend(canonical(row))
            if len(output) > MAX_OUTPUT:
                raise ValueError("Decoded Kepler rows exceed output bound")
        metadata = {
            k: primary.get(k)
            for k in ("KEPLERID", "QUARTER", "DATA_REL", "FILEVER", "OBSMODE", "TELESCOP")
        }
        metadata.update(
            {
                k: header.get(k)
                for k in ("TIMEUNIT", "TIMESYS", "TIMEREF", "BJDREFI", "BJDREFF", "TSTART", "TSTOP")
            }
        )
    return vault.publish_manifest(
        {
            "schema": "terramind.kepler.v1",
            "algorithm": DECODE,
            "source_acquisition": acquisition,
            "mirror_acquisition": mirror,
            "fits_integrity": integrity,
            "target": target,
            "quarter": metadata["QUARTER"],
            "metadata": metadata,
            "software": {"astropy": astro.__version__, "numpy": np.__version__},
            "counts": counts,
            "rows": {"sha256": vault.put(bytes(output)), "count": counts["total"]},
            "source_kind": "Calibrated long cadence aperture photometry and pipeline-corrected photometry, not raw instrument telemetry",
        }
    )


def replay_kepler(vault, address):
    m = vault.verify(address)
    if (
        m["schema"] != "terramind.kepler.v1"
        or decode_kepler(vault, m["source_acquisition"], m.get("mirror_acquisition")) != address
    ):
        raise IntegrityError("Kepler decoding replay mismatch")
    return address


def load_photometry(vault, address, channel):
    np, _, _, _ = dependencies()
    m = vault.verify(address)
    if m["schema"] != "terramind.kepler.v1" or channel not in ("pdc", "sap"):
        raise ValueError("Expected native decoded photometry")
    key = "PDCSAP_FLUX" if channel == "pdc" else "SAP_FLUX"
    rows = map(json.loads, vault.get(m["rows"]["sha256"]).splitlines())
    selected = [(r["TIME"], r[key], r[key + "_ERR"]) for r in rows if r["usable_" + channel]]
    if not selected:
        return m, np.array([]), np.array([]), np.array([])
    t, f, e = np.array(selected, dtype=float).T
    if (
        not np.isfinite(t).all()
        or not np.isfinite(f).all()
        or not np.isfinite(e).all()
        or not (np.diff(t) > 0).all()
        or not (f > 0).all()
        or not (e > 0).all()
    ):
        raise IntegrityError("Invalid photometry series")
    return m, t, f, e


def discover_dimming(
    vault,
    training,
    min_period=0.5,
    max_period=10.0,
    grid_points=12000,
    durations=(0.04, 0.06, 0.08, 0.10, 0.12, 0.16),
):
    np, astro, _, BLS = dependencies()
    if (
        not 0.2 <= min_period < max_period <= 30
        or not 1000 <= grid_points <= 20000
        or not 1 <= len(durations) <= 8
        or tuple(sorted(set(durations))) != tuple(durations)
        or any(not 0.02 <= d < min_period / 2 for d in durations)
    ):
        raise ValueError("Invalid bounded period search parameters")
    replay_kepler(vault, training)
    m, t, f, e = load_photometry(vault, training, "pdc")
    if len(t) < 200 or t[-1] - t[0] < max_period * 3:
        raise ValueError("Insufficient training observation span")
    origin = float(t[0])
    baseline = float(np.median(f))
    model = BLS(t - origin, f / baseline, e / baseline)
    frequencies = np.linspace(1 / max_period, 1 / min_period, grid_points)
    spacing = float(frequencies[1] - frequencies[0])
    periods = 1 / frequencies
    coarse = model.power(
        periods, np.array(durations), objective="likelihood", method="fast", oversample=10
    )
    if not np.isfinite(coarse.power).any():
        raise ValueError("Periodogram has no finite scores")
    # Distinct periodogram peaks, not multiple grid cells from the same peak.
    selected = []
    separation = 1 / (t[-1] - t[0])
    powers = np.asarray(coarse.power)
    for idx in np.argsort(-np.where(np.isfinite(powers), powers, -np.inf), kind="stable"):
        if not np.isfinite(powers[idx]):
            break
        f0 = float(frequencies[idx])
        if all(abs(f0 - other) > separation for other in selected):
            selected.append(f0)
        if len(selected) == 5:
            break
    candidates = []
    for f0 in selected:
        fine = np.linspace(
            max(frequencies[0], f0 - 2 * spacing), min(frequencies[-1], f0 + 2 * spacing), 201
        )
        result = model.power(
            1 / fine, np.array(durations), objective="likelihood", method="fast", oversample=10
        )
        finite = np.isfinite(result.power)
        if not finite.any():
            continue
        i = int(np.argmax(np.where(finite, result.power, -np.inf)))
        entry = {
            "period_days": float(result.period[i]),
            "epoch_bkjd": float(result.transit_time[i]) + origin,
            "duration_days": float(result.duration[i]),
            "depth_fraction": float(result.depth[i]),
            "depth_snr": float(result.depth_snr[i]),
            "power": float(result.power[i]),
        }
        if all(isfinite(x) for x in entry.values()) and entry["depth_fraction"] > 0:
            candidates.append(entry)
    if not candidates:
        raise ValueError("No finite positive box-dimming candidate")
    candidates.sort(key=lambda x: -x["power"])
    grid_blob = bytearray()
    for period, power in zip(periods, powers):
        grid_blob.extend(
            canonical(
                {"period_days": float(period), "power": float(power) if isfinite(power) else None}
            )
        )
    return vault.publish_manifest(
        {
            "schema": "terramind.dimming-hypothesis.v1",
            "algorithm": SEARCH,
            "training": training,
            "target": m["target"],
            "quarter": m["quarter"],
            "training_interval": [float(t[0]), float(t[-1])],
            "samples": len(t),
            "parameters": {
                "min_period": min_period,
                "max_period": max_period,
                "grid_points": grid_points,
                "durations": list(durations),
            },
            "software": {"astropy": astro.__version__, "numpy": np.__version__},
            "candidates": candidates,
            "periodogram": {"sha256": vault.put(bytes(grid_blob)), "count": len(periods)},
            "interpretation": "Train-only box least squares candidate, no external period labels, not an exoplanet classification or formal significance.",
        }
    )


def replay_dimming(vault, address):
    m = vault.verify(address)
    if m["schema"] != "terramind.dimming-hypothesis.v1":
        raise ValueError("Expected GENESIS hypothesis")
    p = dict(m["parameters"])
    p["durations"] = tuple(p["durations"])
    if discover_dimming(vault, m["training"], **p) != address:
        raise IntegrityError("GENESIS period search replay mismatch")
    return address


def event_depths(t, f, period, epoch, duration):
    np, _, _, _ = dependencies()
    if duration <= 0 or period <= 2.1 * duration:
        raise ValueError("No disjoint local baseline around periodic event")
    wing = min(3 * duration, 0.49 * period)
    if len(t) == 0:
        return []
    k0 = int(np.ceil((t[0] - epoch) / period))
    k1 = int(np.floor((t[-1] - epoch) / period))
    results = []
    for k in range(k0, k1 + 1):
        center = epoch + k * period
        if center - wing < t[0] or center + wing > t[-1]:
            continue
        delta = t - center
        inside = f[np.abs(delta) <= duration / 2]
        before = f[(delta >= -wing) & (delta <= -duration)]
        after = f[(delta >= duration) & (delta <= wing)]
        if len(inside) < 2 or len(before) < 2 or len(after) < 2:
            continue
        baseline = float(np.median(np.concatenate((before, after))))
        depth = (baseline - float(np.median(inside))) / baseline
        results.append(
            {
                "cycle": k,
                "center_bkjd": center,
                "in_samples": len(inside),
                "out_samples": len(before) + len(after),
                "depth_fraction": depth,
            }
        )
    return results


def _evaluate_dimming(
    vault,
    hypothesis,
    holdouts,
    minimum_events=5,
    positive_fraction=0.75,
    minimum_margin=0.0001,
    minimum_coverage=0.5,
    *,
    candidate_index=0,
):
    np, _, _, _ = dependencies()
    if (
        not 1 <= len(holdouts) <= 8
        or len(set(holdouts)) != len(holdouts)
        or not 3 <= minimum_events <= 100
        or not 0.5 < positive_fraction <= 1
        or not 0 < minimum_margin <= 0.1
        or not 0.5 <= minimum_coverage <= 1
    ):
        raise ValueError("Invalid dimming challenge parameters")
    h = vault.verify(hypothesis)
    if h["schema"] != "terramind.dimming-hypothesis.v1":
        raise ValueError("Expected frozen dimming hypothesis")
    replay_dimming(vault, hypothesis)
    if type(candidate_index) is not int or not 0 <= candidate_index < len(h["candidates"]):
        raise ValueError("Invalid frozen candidate index")
    candidate = h["candidates"][candidate_index]
    period, epoch, duration, train_depth = [
        candidate[k] for k in ("period_days", "epoch_bkjd", "duration_days", "depth_fraction")
    ]
    checks = []
    seen_quarters = set()
    rows = bytearray()
    intervals = []
    for ref in holdouts:
        replay_kepler(vault, ref)
        m = vault.verify(ref)
        if (
            m["target"] != h["target"]
            or m["quarter"] <= h["quarter"]
            or m["quarter"] in seen_quarters
            or m["metadata"]["TSTART"] <= h["training_interval"][1]
        ):
            raise ValueError("Holdout must be same target and strictly later distinct quarter")
        seen_quarters.add(m["quarter"])
        intervals.append((m["metadata"]["TSTART"], m["metadata"]["TSTOP"]))
        for channel in ("pdc", "sap"):
            _, t, f, e = load_photometry(vault, ref, channel)
            results = {}
            expected = {}
            wing = min(3 * duration, 0.49 * period)
            for phase in (0.0, 0.25, 0.5, 0.75):
                shifted = epoch + phase * period
                # Use full nominal observation span, not only the first and
                # last eligible cadence: gaps cannot reduce the denominator.
                lo, hi = m["metadata"]["TSTART"] + wing, m["metadata"]["TSTOP"] - wing
                expected[phase] = max(
                    0,
                    int(np.floor((hi - shifted) / period))
                    - int(np.ceil((lo - shifted) / period))
                    + 1,
                )
                events = event_depths(t, f, period, shifted, duration)
                events = [event for event in events if lo <= event["center_bkjd"] <= hi]
                results[phase] = events
                for event in events:
                    rows.extend(
                        canonical(
                            {
                                "holdout": ref,
                                "quarter": m["quarter"],
                                "channel": channel,
                                "phase_shift": phase,
                                **event,
                            }
                        )
                    )
            n = len(results[0.0])
            centers = {
                p: float(np.median([e["depth_fraction"] for e in ev]))
                if len(ev) >= minimum_events
                else None
                for p, ev in results.items()
            }
            positive = sum(e["depth_fraction"] > 0 for e in results[0.0]) / n if n else 0.0
            even = [e["depth_fraction"] for e in results[0.0] if e["cycle"] % 2 == 0]
            odd = [e["depth_fraction"] for e in results[0.0] if e["cycle"] % 2 != 0]
            margin = (
                (centers[0.0] - max(abs(centers[p]) for p in (0.25, 0.5, 0.75)))
                if all(x is not None for x in centers.values())
                else None
            )
            odd_even = None
            if len(even) >= 2 and len(odd) >= 2 and centers[0.0] is not None and centers[0.0] != 0:
                odd_even = abs(float(np.median(even) - np.median(odd))) / abs(centers[0.0])
            coverage = {p: len(results[p]) / expected[p] if expected[p] else 0.0 for p in results}
            if margin is None or odd_even is None or min(coverage.values()) < minimum_coverage:
                verdict = "insufficient"
            else:
                verdict = (
                    "supports"
                    if (
                        positive >= positive_fraction
                        and margin >= minimum_margin
                        and 0.25 * train_depth <= centers[0.0] <= 4 * train_depth
                        and odd_even <= 0.5
                    )
                    else "challenges"
                )
            checks.append(
                {
                    "holdout": ref,
                    "quarter": m["quarter"],
                    "channel": channel,
                    "status": verdict,
                    "event_counts": {str(p): len(ev) for p, ev in results.items()},
                    "expected_events": {str(p): n for p, n in expected.items()},
                    "coverage": {str(p): n for p, n in coverage.items()},
                    "median_depths": {str(p): d for p, d in centers.items()},
                    "positive_event_fraction": positive,
                    "control_margin": margin,
                    "odd_even_relative_difference": odd_even,
                }
            )
    intervals.sort()
    if any(b[0] <= a[1] for a, b in zip(intervals, intervals[1:])):
        raise ValueError("Overlapping holdout intervals")
    if len(rows) > MAX_OUTPUT:
        raise ValueError("Dimming evidence exceeds output bound")
    verdict = (
        "insufficient_evidence"
        if any(c["status"] == "insufficient" for c in checks)
        else "criteria_not_met"
        if any(c["status"] == "challenges" for c in checks)
        else "survives_registered_checks"
    )
    return (
        {
            "schema": "terramind.dimming-challenge.v1",
            "algorithm": CHALLENGE,
            "hypothesis": hypothesis,
            "holdouts": list(holdouts),
            "parameters": {
                "minimum_events": minimum_events,
                "positive_fraction": positive_fraction,
                "minimum_margin": minimum_margin,
                "minimum_coverage": minimum_coverage,
            },
            "checks": checks,
            "verdict": verdict,
            "events": {"sha256": digest(bytes(rows)), "count": len(rows.splitlines())},
            "interpretation": "Fixed training period/epoch/duration on later quarters; local depth and phase controls, PDC/SAP processing comparison and odd-even diagnostic. Same instrument, no independent planet confirmation or significance claim.",
        },
        bytes(rows),
    )


def challenge_dimming(
    vault,
    hypothesis,
    holdouts,
    minimum_events=5,
    positive_fraction=0.75,
    minimum_margin=0.0001,
    minimum_coverage=0.5,
):
    manifest, rows = _evaluate_dimming(
        vault,
        hypothesis,
        holdouts,
        minimum_events,
        positive_fraction,
        minimum_margin,
        minimum_coverage,
    )
    vault.put(rows)
    return vault.publish_manifest(manifest)


def replay_dimming_challenge(vault, address):
    m = vault.verify(address)
    if m["schema"] != "terramind.dimming-challenge.v1":
        raise ValueError("Expected frozen-ephemeris challenge")
    if challenge_dimming(vault, m["hypothesis"], m["holdouts"], **m["parameters"]) != address:
        raise IntegrityError("Dimming challenge replay changed address")
    return address
