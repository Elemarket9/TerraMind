"""A reproducible TESS all-sky tile sample, not complete sky coverage."""

from decimal import Decimal, localcontext

from . import eagle_eye, eagle_eye_tess
from . import sky_sources as sources
from .invention import address, exact_int, keys, require
from .vault import canonical

SCHEMA = "terramind.eagle-eye-tile.v1"
SCOPE = (
    "One archived TESS target sampled from a sky tile; no exhaustive coverage, "
    "live pointing, or independent planet confirmation. Both photometry channels share an instrument."
)


def validate(m):
    require(
        keys(m, "schema tile catalog tess tic result scope")
        and m["schema"] == SCHEMA
        and exact_int(m["tile"], 0, sources.TILES - 1)
        and exact_int(m["tic"], 1, 2**50 - 1)
        and address(m["catalog"])
        and address(m["tess"])
        and isinstance(m["result"], dict)
        and m["scope"] == SCOPE,
        "Invalid TESS tile report",
    )


def derive(vault, tile, catalog, tess, tic):
    raw = sources.source(
        vault, catalog, "NASA-MAST-TESS-TILE", sources.tile_url(tile), sources.META_LIMIT
    )
    rows = sources.tile_sample(raw, tile)
    require(any(t == tic for t, _, _ in rows), "TESS target not in archived tile sample")
    (lo, hi), channels, sector = eagle_eye_tess.load_tess(vault, tess, tic, cadence_mode=True)
    lo = max(lo, hi - eagle_eye.MAX_POINTS)
    size = hi - lo
    require(size >= 100, "Insufficient TESS cadence span")
    plan = {
        "bounds": [lo, lo + size * 4 // 10, lo + size * 7 // 10, hi],
        "scales": [1, 4, 8],
        "tail_rank": "0.1",
    }
    evidence = {}
    with localcontext() as ctx:
        ctx.prec = 40
        for name, (indices, flux) in sorted(channels.items()):
            points = {int(i): Decimal(str(float(v))) for i, v in zip(indices, flux) if lo <= i < hi}
            stream = eagle_eye.Series(name, "tess-cadence", "electron/s", lo, hi, points)
            evidence[name] = eagle_eye._weak(stream, plan)
    sap = {row["start"]: row for row in evidence["sap"]["holdout"] if row["candidate"]}
    confirmed = []
    for row in evidence["pdc"]["holdout"]:
        other = sap.get(row["start"])
        if (
            row["candidate"]
            and other
            and row["direction"] == other["direction"]
            and (
                max(row["signal_start"], other["signal_start"])
                < min(row["signal_start"] + row["scale"], other["signal_start"] + other["scale"])
            )
        ):
            confirmed.append(
                {
                    "block": [row["start"], row["stop"]],
                    "direction": row["direction"],
                    "pdc": row["candidate"],
                    "sap": other["candidate"],
                }
            )
    manifest = {
        "schema": SCHEMA,
        "tile": tile,
        "catalog": catalog,
        "tess": tess,
        "tic": tic,
        "result": {
            "sector": sector,
            "bounds": plan["bounds"],
            "sample_observations": len(rows),
            "channels": evidence,
            "cross_channel_candidates": confirmed,
            "coverage": "ONE_TARGET_SAMPLE",
        },
        "scope": SCOPE,
    }

    require(len(canonical(manifest)) <= 8 * 1024**2, "Tile report exceeds byte budget")
    return manifest


def run(vault, tile, catalog, tess, tic):
    return vault.publish_manifest(derive(vault, tile, catalog, tess, tic))


def verify_links(vault, m):
    require(
        derive(vault, m["tile"], m["catalog"], m["tess"], m["tic"]) == m,
        "TESS tile report does not reproduce",
    )
