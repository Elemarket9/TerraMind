"""Cross-telescope checks: frozen Kepler ephemerides on TESS SPOC photometry."""

from io import BytesIO
from math import ceil, floor, isfinite
from urllib.parse import parse_qs, urlsplit

from . import astronomy, eagle_eye_sky
from . import sky_sources as sources
from .invention import address, keys, require

SCHEMA = "terramind.eagle-eye-tess.v1"
SCOPE = (
    "Independent TESS instrument signal check using a catalog crossmatch and frozen Kepler timing; "
    "source blending, stellar variability and timing drift remain possible. Not a confirmed planet."
)
OFFSET = 2457000 - 2454833  # BTJD to BKJD, both barycentric TDB.


def validate(m):
    require(
        keys(m, "schema sky crossmatch tess result scope")
        and m["schema"] == SCHEMA
        and all(address(m[k]) for k in ("sky", "crossmatch", "tess"))
        and isinstance(m["result"], dict)
        and m["scope"] == SCOPE,
        "Invalid TESS follow-up manifest",
    )


def load_tess(vault, ref, tic, *, cadence_mode=False):
    np, _, fits, _ = astronomy.dependencies()
    m = vault.verify(ref)
    require(m["schema"] == "terramind.acquisition.v1", "Expected TESS acquisition")
    query = parse_qs(urlsplit(m["source_uri"]).query)
    uri = query.get("uri", [""])[0]
    name = uri.removeprefix("mast:TESS/product/")
    url = sources.tess_url(name, tic)
    raw = sources.source(vault, ref, "NASA-MAST-TESS", url, sources.FITS_LIMIT)
    with fits.open(BytesIO(raw), mode="readonly", memmap=False, lazy_load_hdus=False) as hdus:
        hdus.verify("exception")
        for h in hdus:
            require(
                "CHECKSUM" in h.header
                and "DATASUM" in h.header
                and h.verify_checksum() == h.verify_datasum() == 1,
                "TESS FITS integrity check failed",
            )
        p = hdus[0].header
        require(
            str(p.get("TELESCOP", "")).strip() == "TESS"
            and p.get("TICID") == tic
            and p.get("SIMDATA") is not True
            and p.get("SECTOR") == int(sources.TESS_FILE.fullmatch(name)[1])
            and "LIGHTCURVE" in hdus,
            "TESS target, instrument or sector mismatch",
        )
        hdu = hdus["LIGHTCURVE"]
        h = hdu.header
        columns = {
            "TIME",
            "CADENCENO",
            "SAP_FLUX",
            "PDCSAP_FLUX",
            "SAP_FLUX_ERR",
            "PDCSAP_FLUX_ERR",
            "QUALITY",
        }
        require(
            isinstance(hdu, fits.BinTableHDU)
            and h.get("TICID") == tic
            and h.get("TIMESYS") == "TDB"
            and h.get("TIMEREF") == "SOLARSYSTEM"
            and h.get("TIMEUNIT") == "d"
            and h.get("BJDREFI") == 2457000
            and h.get("BJDREFF") == 0
            and 1 <= h.get("NAXIS2", 0) <= 100000
            and columns <= set(hdu.columns.names),
            "Unsupported TESS photometry time or schema",
        )
        require(
            hdu.columns["TIME"].unit in ("d", "days", "BJD - 2457000")
            and all(
                hdu.columns[n].unit in ("e-/s", "electron/s")
                for n in ("SAP_FLUX", "PDCSAP_FLUX", "SAP_FLUX_ERR", "PDCSAP_FLUX_ERR")
            ),
            "Unsupported TESS photometry units",
        )
        low, high = float(h["TSTART"]), float(h["TSTOP"])
        require(
            isfinite(low) and isfinite(high) and 0 < high - low <= 180,
            "Invalid TESS observing window",
        )
        table = hdu.data
        times = np.array(table["TIME"], dtype=float)
        cadence = np.array(table["CADENCENO"])
        valid = np.isfinite(times)
        require(
            np.issubdtype(cadence.dtype, np.integer)
            and (cadence >= 0).all()
            and (np.diff(cadence) > 0).all()
            and len(set(cadence.tolist())) == len(cadence)
            and (np.diff(times[valid]) > 0).all()
            and ((times[valid] >= low - 0.1) & (times[valid] <= high + 0.1)).all(),
            "Invalid TESS cadence or time ordering",
        )
        channels = {}
        for channel, field in (("sap", "SAP_FLUX"), ("pdc", "PDCSAP_FLUX")):
            flux = np.array(table[field], dtype=float)
            err = np.array(table[field + "_ERR"], dtype=float)
            ok = (
                valid
                & (np.array(table["QUALITY"]) == 0)
                & np.isfinite(flux)
                & np.isfinite(err)
                & (flux > 0)
                & (err > 0)
            )
            channels[channel] = (
                (cadence[ok], flux[ok]) if cadence_mode else (times[ok] + OFFSET, flux[ok])
            )
        span = (
            (int(cadence.min()), int(cadence.max()) + 1)
            if cadence_mode
            else (low + OFFSET, high + OFFSET)
        )
        return span, channels, p["SECTOR"]


def assess(candidate, interval, channels):
    np, _, _, _ = astronomy.dependencies()
    require(set(channels) == {"sap", "pdc"}, "Both independent processing channels required")
    period, epoch, duration, train_depth = (
        candidate[k] for k in ("period_days", "epoch_bkjd", "duration_days", "depth_fraction")
    )
    require(
        period > 2.1 * duration and duration > 0 and train_depth > 0, "Invalid frozen ephemeris"
    )
    checks = {}
    phases = (0.0, 0.25, 0.5, 0.75)
    for channel, (t, f) in channels.items():
        wing = min(3 * duration, 0.49 * period)
        low, high = interval[0] + wing, interval[1] - wing
        events, expected = {}, {}
        for phase in phases:
            shifted = epoch + phase * period
            expected[phase] = max(
                0, floor((high - shifted) / period) - ceil((low - shifted) / period) + 1
            )
            events[phase] = [
                r
                for r in astronomy.event_depths(t, f, period, shifted, duration)
                if low <= r["center_bkjd"] <= high
            ]
        counts = {str(p): len(events[p]) for p in phases}
        coverage = {str(p): len(events[p]) / expected[p] if expected[p] else 0.0 for p in phases}
        medians = {
            str(p): float(np.median([r["depth_fraction"] for r in events[p]]))
            if len(events[p]) >= 3
            else None
            for p in phases
        }
        sufficient = min(counts.values()) >= 3 and min(coverage.values()) >= 0.5
        depth = medians["0.0"]
        margin = depth - max(abs(medians[str(p)]) for p in phases[1:]) if sufficient else None
        positive = (
            sum(r["depth_fraction"] > 0 for r in events[0.0]) / len(events[0.0])
            if events[0.0]
            else 0.0
        )
        outcome = (
            "INSUFFICIENT_COVERAGE"
            if not sufficient
            else "SUPPORTS"
            if positive >= 0.75
            and margin >= 0.0001
            and 0.1 * train_depth <= depth <= 10 * train_depth
            else "NOT_REPRODUCED_OR_EPHEMERIS_DRIFT"
        )
        checks[channel] = {
            "outcome": outcome,
            "counts": counts,
            "coverage": coverage,
            "median_depths": medians,
            "control_margin": margin,
            "positive_fraction": positive,
        }
    outcomes = [r["outcome"] for r in checks.values()]
    verdict = (
        "CROSS_TELESCOPE_SIGNAL_REPRODUCED"
        if all(r == "SUPPORTS" for r in outcomes)
        else "INSUFFICIENT_COVERAGE"
        if "INSUFFICIENT_COVERAGE" in outcomes
        else "NOT_REPRODUCED_OR_EPHEMERIS_DRIFT"
    )
    return {"outcome": verdict, "checks": checks}


def derive(vault, sky, crossmatch, tess):
    report = eagle_eye_sky.results(vault, sky)
    target = report["target"]
    raw = sources.source(
        vault, crossmatch, "NASA-MAST-TIC", sources.crossmatch_url(target), sources.META_LIMIT
    )
    tic = sources.crossmatch(raw, target)
    require(tic is not None, "No unique verified KIC-to-TIC crossmatch")
    interval, channels, sector = load_tess(vault, tess, tic)
    latest = max(vault.verify(r)["metadata"]["TSTOP"] for r in report["holdouts"])
    require(
        interval[0] > latest, "Independent telescope must observe strictly after Kepler holdouts"
    )
    screened = []
    for row in report["candidates"]:
        result = (
            assess(row["frozen_candidate"], interval, channels)
            if row["verdict"] == "survives_registered_checks"
            else {"outcome": "NOT_ELIGIBLE_FROM_KEPLER", "checks": {}}
        )
        screened.append(
            {"training_rank": row["training_rank"], "kepler_outcome": row["outcome"], **result}
        )
    return {
        "schema": SCHEMA,
        "sky": sky,
        "crossmatch": crossmatch,
        "tess": tess,
        "result": {
            "target": target,
            "tic": tic,
            "sector": sector,
            "interval_bkjd": list(interval),
            "candidates": screened,
            "planet_confirmed": False,
        },
        "scope": SCOPE,
    }


def run(vault, sky, crossmatch, tess):
    return vault.publish_manifest(derive(vault, sky, crossmatch, tess))


def verify_links(vault, m):
    require(
        derive(vault, m["sky"], m["crossmatch"], m["tess"]) == m, "TESS evidence does not reproduce"
    )
