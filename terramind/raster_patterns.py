"""Past-only pixel-wise robust temporal candidates and contiguous spatial groups.

No cloud model, labels, reprojected pixels, or invented calibration. Compare only
exactly aligned native grids of the same platform, channel and radiance units.
"""

from decimal import Decimal, InvalidOperation
import warnings

from .goes import scientific_dependencies, parse_time, put_array
from .vault import Vault, IntegrityError

ALGORITHM = "barsack.pixel-rolling-median-mad.v1"
MAX_HISTORY = 16


def components(candidate, np):
    try:
        import scipy
        from scipy import ndimage
    except ImportError as exc:
        raise ValueError("Spatial grouping requires scipy from requirements-satellite.txt") from exc
    # Four-neighbour adjacency in the native raster, not an estimate of distance or physical area.
    labels, count = ndimage.label(
        candidate.astype(bool),
        structure=np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=np.uint8),
    )
    sizes = np.bincount(labels.ravel(), minlength=count + 1)
    largest = sorted(range(1, count + 1), key=lambda n: (-int(sizes[n]), n))[:20]
    groups = []
    for label in largest:
        yy, xx = np.nonzero(labels == label)
        groups.append(
            {
                "pixels": int(sizes[label]),
                "row_min": int(yy.min()),
                "row_max": int(yy.max()),
                "column_min": int(xx.min()),
                "column_max": int(xx.max()),
            }
        )
    return {
        "connectivity": 4,
        "component_count": int(count),
        "largest_components": groups,
    }, scipy.__version__


def mapped(vault, desc, np):
    # The parent manifests have already verified every content hash and array descriptor.
    return np.memmap(
        vault._path("objects", desc["sha256"]),
        mode="r",
        dtype=np.dtype(desc["dtype"]),
        shape=tuple(desc["shape"]),
        order="C",
    )


def analyze_raster(
    vault: Vault, target: str, history: list[str], min_history: int = 3, threshold: str = "4"
) -> str:
    np, _ = scientific_dependencies()
    if (
        not 2 <= min_history <= len(history) <= MAX_HISTORY
        or len(history) != len(set(history))
        or target in history
    ):
        raise ValueError("Require distinct past frames and 2 <= min_history <= history count <= 16")
    try:
        cutoff = Decimal(threshold)
        if not cutoff.is_finite() or not Decimal("0") < cutoff <= Decimal("1000"):
            raise ValueError("Invalid robust threshold")
    except InvalidOperation as exc:
        raise ValueError("Invalid robust threshold") from exc
    current = vault.verify(target)
    past = [(address, vault.verify(address)) for address in history]
    if current["schema"] != "terramind.raster.v1" or any(
        m["schema"] != "terramind.raster.v1" for _, m in past
    ):
        raise ValueError("Temporal pattern analysis requires decoded native GOES rasters")
    past.sort(key=lambda item: parse_time(item[1]["start"]))
    if any(m["grid_identity"] != current["grid_identity"] for _, m in past):
        raise ValueError("Native grids, band or calibrated unit differ; no implicit resampling")
    if any(parse_time(m["end"]) >= parse_time(current["start"]) for _, m in past):
        raise ValueError(
            "Only completed observations strictly earlier than target may train its baseline"
        )
    if any(parse_time(a[1]["end"]) >= parse_time(b[1]["start"]) for a, b in zip(past, past[1:])):
        raise ValueError("History frames overlap or duplicate time")
    target_data = mapped(vault, current["arrays"]["radiance"], np)
    target_good = mapped(vault, current["arrays"]["usable"], np)
    hdata = [mapped(vault, m["arrays"]["radiance"], np) for _, m in past]
    hgood = [mapped(vault, m["arrays"]["usable"], np) for _, m in past]
    height, width = target_data.shape
    # Bound temporary stack instead of loading all historical images into memory.
    tile = max(1, min(height, (8 * 1024 * 1024) // max(1, width * len(past) * 8 * 4)))
    support = np.zeros((height, width), dtype="u1")
    eligible = np.zeros((height, width), dtype="u1")
    candidate = np.zeros((height, width), dtype="u1")
    median = np.zeros((height, width), dtype="<f8")
    mad = np.zeros((height, width), dtype="<f8")
    deviation = np.zeros((height, width), dtype="<f8")
    zero_dispersion_count = 0
    zero_dispersion_candidates = 0
    cutoff_scale = float(cutoff) * 1.4826
    for begin in range(0, height, tile):
        sl = slice(begin, min(height, begin + tile))
        stack = np.stack([np.where(g[sl] == 1, d[sl], np.nan) for d, g in zip(hdata, hgood)])
        valid_count = np.count_nonzero(np.isfinite(stack), axis=0)
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore", message="All-NaN slice encountered", category=RuntimeWarning
            )
            center = np.nanmedian(stack, axis=0)
            dispersion = np.nanmedian(np.abs(stack - center[None, :, :]), axis=0)
        good = (
            (target_good[sl] == 1)
            & np.isfinite(target_data[sl])
            & (valid_count >= min_history)
            & np.isfinite(center)
            & np.isfinite(dispersion)
        )
        delta = np.where(good, target_data[sl] - center, 0.0)
        if not np.isfinite(delta).all():
            raise IntegrityError("Nonfinite calibrated radiance deviation")
        zeros = good & (dispersion == 0)
        marked = good & (
            ((dispersion > 0) & (np.abs(delta) >= cutoff_scale * dispersion))
            | (zeros & (delta != 0))
        )
        support[sl] = valid_count.astype("u1")
        eligible[sl] = good.astype("u1")
        candidate[sl] = marked.astype("u1")
        median[sl] = np.where(good, center, 0.0)
        mad[sl] = np.where(good, dispersion, 0.0)
        deviation[sl] = delta
        zero_dispersion_count += int(zeros.sum())
        zero_dispersion_candidates += int((zeros & marked).sum())
    grouping, scipy_version = components(candidate, np)
    arrays = {
        key: put_array(vault, value, np)
        for key, value in (
            ("eligible", eligible),
            ("candidate", candidate),
            ("support_count", support),
            ("baseline_median", median),
            ("baseline_mad", mad),
            ("deviation", deviation),
        )
    }
    manifest = {
        "schema": "terramind.raster-analysis.v1",
        "algorithm": ALGORITHM,
        "software": {"numpy": np.__version__, "scipy": scipy_version},
        "target": target,
        "history": [address for address, _ in past],
        "parameters": {"min_history": min_history, "threshold": str(cutoff)},
        "grid_identity": current["grid_identity"],
        "unit": current["grid"]["unit"],
        "counts": {
            "total_pixels": height * width,
            "eligible_pixels": int(eligible.sum()),
            "candidate_pixels": int(candidate.sum()),
            "zero_dispersion_pixels": zero_dispersion_count,
            "zero_dispersion_candidates": zero_dispersion_candidates,
        },
        "groups": grouping,
        "arrays": arrays,
        "interpretation": "Quality-aware exploratory radiance-pattern deviations. Native adjacency is not physical area, hazard classification, causality, weather warning or discovery.",
    }
    return vault.publish_manifest(manifest)


def replay_raster_analysis(vault, address):
    record = vault.verify(address)
    if record["schema"] != "terramind.raster-analysis.v1" or record["algorithm"] != ALGORITHM:
        raise ValueError("Unsupported raster analysis")
    params = record["parameters"]
    reproduction = analyze_raster(
        vault, record["target"], record["history"], params["min_history"], params["threshold"]
    )
    if reproduction != address:
        raise IntegrityError("Raster analysis replay differs; verify data and library versions")
    return address
