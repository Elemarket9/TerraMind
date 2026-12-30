"""Command-line interface for an independently operated TerraMind node."""

import argparse
import json
import sys
import sqlite3
from pathlib import Path

from .ghcn import fetch, ingest, ingest_native, read_limited, replay
from .vault import Vault
from .native import fetch_native


def main(argv=None, *, private=False) -> int:
    if private:
        from .private_node import default_vault, prepare_vault, require_local_command
    parser = argparse.ArgumentParser(description="TerraMind Barsack Foundation")
    parser.add_argument(
        "--vault", type=Path, default=default_vault() if private else Path(".terramind-vault")
    )
    sub = parser.add_subparsers(dest="command", required=True)
    local = sub.add_parser("ingest-ghcn", help="Ingest existing GHCN-Daily files offline")
    local.add_argument("station")
    for name in ("stations", "daily", "version"):
        local.add_argument("--" + name, required=True, type=Path)
    fetch_cpp = sub.add_parser(
        "fetch-ghcn-native", help="Fetch station(s) through the C++ Harvester"
    )
    fetch_cpp.add_argument("stations", nargs="+")
    fetch_cpp.add_argument(
        "--harvester", type=Path, default=Path("harvester/build/terramind_harvester")
    )
    fetch_cpp.add_argument("--quota-bytes", type=int, default=1024**3)
    fetch_cpp.add_argument("--concurrency", type=int, default=4)
    native = sub.add_parser("ingest-ghcn-harvest", help="Decode verified native NOAA acquisitions")
    native.add_argument("station")
    for name in ("stations", "daily", "version", "version-after"):
        native.add_argument("--" + name, required=True)
    online = sub.add_parser("fetch-ghcn", help="Download a public station from NOAA")
    online.add_argument("station")
    for name in ("verify", "manifest", "observations", "replay"):
        sub.add_parser(name).add_argument("snapshot")
    enqueue = sub.add_parser("queue-add", help="Persist one HTTPS acquisition request")
    enqueue.add_argument("url")
    for name in ("provider", "version", "format", "rights", "level"):
        enqueue.add_argument("--" + name, required=True)
    enqueue.add_argument("--max-bytes", type=int, default=128 * 1024 * 1024)
    enqueue.add_argument("--expected-sha256")
    enqueue.add_argument(
        "--repeat", action="store_true", help="Create a fresh acquisition of the same source"
    )
    run_queue = sub.add_parser(
        "queue-run", help="Recover and execute pending native acquisition jobs"
    )
    run_queue.add_argument(
        "--harvester", type=Path, default=Path("harvester/build/terramind_harvester")
    )
    run_queue.add_argument("--quota-bytes", type=int, default=1024**3)
    run_queue.add_argument("--limit", type=int, default=100)
    run_queue.add_argument("--concurrency", type=int, default=4)
    run_queue.add_argument("--per-host", type=int, default=2)
    run_queue.add_argument("--ca-file", type=Path)
    sub.add_parser("queue-status", help="Inspect durable native acquisition jobs")
    retry_queue = sub.add_parser("queue-retry", help="Explicitly requeue a failed acquisition")
    retry_queue.add_argument("job_id")
    catalog = sub.add_parser(
        "discover", help="Archive and index bounded NASA or Copernicus catalog results"
    )
    catalog.add_argument("provider", choices=("nasa", "copernicus"))
    catalog.add_argument("collection")
    catalog.add_argument("--start", required=True)
    catalog.add_argument("--end", required=True)
    catalog.add_argument("--bbox", help="west,south,east,north")
    catalog.add_argument("--limit", type=int, default=50)
    catalog.add_argument("--page-size", type=int, default=20)
    catalog.add_argument("--max-pages", type=int, default=10)
    catalog.add_argument("--version")
    goes = sub.add_parser(
        "discover-goes", help="Discover public, lower-level NOAA GOES L1b radiance products"
    )
    goes.add_argument("satellite", type=int, choices=(16, 17, 18, 19))
    goes.add_argument("--hour", required=True)
    goes.add_argument("--sector", choices=("M1", "M2", "C", "F"), required=True)
    goes.add_argument("--band", type=int, required=True)
    goes.add_argument("--mode", type=int, default=6)
    goes.add_argument("--limit", type=int, default=10)
    goes.add_argument("--page-size", type=int, default=20)
    goes.add_argument("--max-pages", type=int, default=10)
    glm = sub.add_parser("discover-glm", help="Discover public NOAA GOES GLM L2 lightning products")
    glm.add_argument("satellite", type=int, choices=(16, 17, 18, 19))
    glm.add_argument("--hour", required=True)
    glm.add_argument("--limit", type=int, default=20)
    glm.add_argument("--page-size", type=int, default=20)
    glm.add_argument("--max-pages", type=int, default=10)
    sub.add_parser("decode-glm", help="Decode NOAA GLM native flash observations").add_argument(
        "address"
    )
    match_scene = sub.add_parser(
        "join-scene", help="Match GLM flash intervals and nominal centroids to ABI scenes"
    )
    match_scene.add_argument("--rasters", nargs="+", required=True)
    match_scene.add_argument("--lightning", nargs="+", required=True)
    sub.add_parser(
        "replay-lightning", help="Replay native GLM or heterogeneous scene context"
    ).add_argument("address")
    sub.add_parser("decode-goes", help="Decode verified NOAA GOES native radiance").add_argument(
        "address"
    )
    sub.add_parser(
        "replay-raster", help="Reproduce packed and calibrated raster from original NetCDF"
    ).add_argument("address")
    raster_analysis = sub.add_parser(
        "analyze-raster", help="Find past-only temporal radiance candidates and spatial groups"
    )
    raster_analysis.add_argument("target")
    raster_analysis.add_argument("--history", nargs="+", required=True)
    raster_analysis.add_argument("--min-history", type=int, default=3)
    raster_analysis.add_argument("--threshold", default="4")
    sub.add_parser(
        "replay-raster-analysis", help="Reproduce archived temporal spatial analysis"
    ).add_argument("address")
    catalog_show = sub.add_parser("catalog-entries", help="Inspect archived discovery results")
    catalog_show.add_argument("address")
    sub.add_parser("replay-catalog", help="Rebuild catalog index from archived pages").add_argument(
        "address"
    )
    catalog_queue = sub.add_parser(
        "catalog-queue", help="Queue an explicitly selected catalog download candidate"
    )
    catalog_queue.add_argument("address")
    catalog_queue.add_argument("index", type=int, help="Zero-based catalog entry")
    catalog_queue.add_argument("--candidate", type=int, default=0)
    for name in ("rights", "format", "level"):
        catalog_queue.add_argument("--" + name, required=True)
    catalog_queue.add_argument("--max-bytes", type=int, default=128 * 1024 * 1024)
    catalog_queue.add_argument("--expected-sha256")
    analysis = sub.add_parser(
        "analyze", help="Discover past-only rolling-median/MAD anomaly candidates"
    )
    analysis.add_argument("snapshot")
    analysis.add_argument("--window", type=int, default=90)
    analysis.add_argument("--min-history", type=int, default=20)
    analysis.add_argument("--threshold", default="4")
    sub.add_parser("analysis-results", help="Read archived anomaly candidates").add_argument(
        "address"
    )
    sub.add_parser(
        "replay-analysis", help="Reproduce an analysis from archived input"
    ).add_argument("address")
    temporal = sub.add_parser(
        "analyze-temporal", help="Learn past-year seasonal and multiscale shifts"
    )
    temporal.add_argument("snapshot")
    temporal.add_argument("element")
    temporal.add_argument("--years", type=int, default=10)
    temporal.add_argument("--radius", type=int, default=15)
    temporal.add_argument("--min-years", type=int, default=3)
    temporal.add_argument("--threshold", default="4")
    temporal.add_argument("--scales", type=int, nargs="+", default=[7, 30])
    temporal.add_argument("--reference-days", type=int, default=90)
    association = sub.add_parser(
        "associate-temporal", help="Compare date-matched residuals across distinct stations"
    )
    association.add_argument("left")
    association.add_argument("right")
    for field in ("start", "split", "end"):
        association.add_argument("--" + field, required=True)
    association.add_argument("--minimum", type=int, default=60)
    sub.add_parser("replay-temporal", help="Replay seasonal or association analysis").add_argument(
        "address"
    )
    coverage = sub.add_parser("coverage-plan", help="Freeze selected coverage evidence")
    coverage.add_argument("sources", nargs="*")
    coverage.add_argument("--latest", action="store_true", help="Select latest autonomous receipts")
    for name in ("coverage-run", "coverage-results", "coverage-replay"):
        sub.add_parser(name).add_argument("address")
    eagle = sub.add_parser("eagle-eye-plan", help="Freeze weak-signal and cross-source research")
    eagle.add_argument("sources", nargs="+")
    eagle.add_argument("--scales", nargs="+", type=int, default=[1, 4, 8])
    eagle.add_argument("--max-lag", type=int, default=3)
    eagle.add_argument("--minimum", type=int, default=24)
    eagle.add_argument("--tail-rank", choices=("0.05", "0.1", "0.2"), default="0.1")
    eagle.add_argument("--bounds", nargs=4, type=int, help="Explicit grid boundaries")
    for name in ("eagle-eye-run", "eagle-eye-results", "eagle-eye-replay"):
        sub.add_parser(name).add_argument("address")
    followup = sub.add_parser("eagle-followup-plan", help="Freeze a later-window challenge")
    followup.add_argument("discovery")
    followup.add_argument("question_index", type=int)
    followup.add_argument("start", type=int)
    followup.add_argument("end", type=int)
    followup_run = sub.add_parser("eagle-followup-run")
    followup_run.add_argument("plan")
    followup_run.add_argument("sources", nargs="+")
    for name in ("eagle-followup-results", "eagle-followup-replay"):
        sub.add_parser(name).add_argument("address")
    sky = sub.add_parser("eagle-eye-sky", help="Challenge every frozen Kepler candidate")
    sky.add_argument("hypothesis")
    sky.add_argument("catalog")
    sky.add_argument("holdouts", nargs="+")
    sub.add_parser("eagle-eye-sky-results").add_argument("address")
    tess = sub.add_parser("eagle-eye-tess", help="Verify frozen Kepler signal on TESS photometry")
    tess.add_argument("sky")
    tess.add_argument("crossmatch")
    tess.add_argument("tess")
    sub.add_parser("eagle-eye-tess-results").add_argument("address")
    sub.add_parser("eagle-eye-blindspots").add_argument("address")
    buoy = sub.add_parser("buoy-acquire", help="Acquire bounded NOAA NDBC buoy observations")
    buoy.add_argument("station")
    buoy.add_argument("--timeout", type=int, default=20)
    ocean = sub.add_parser("ocean-queue", help="Queue bounded NOAA CO-OPS water level observations")
    ocean.add_argument("station")
    ocean.add_argument("start")
    ocean.add_argument("end")
    ocean.add_argument(
        "--repeat", action="store_true", help="Acquire a fresh revision of the same interval"
    )
    sub.add_parser(
        "ocean-decode", help="Decode verified source water levels and QC flags"
    ).add_argument("address")
    sub.add_parser(
        "ocean-replay", help="Replay coastal water level or ocean surface temperature evidence"
    ).add_argument("address")
    sub.add_parser(
        "decode-solar", help="Decode optical sunspot or solar radio observations"
    ).add_argument("address")
    sub.add_parser("replay-solar", help="Replay a solar series").add_argument("address")
    sub.add_parser(
        "register-challenge", help="Archive a fixed challenge protocol before evaluation"
    ).add_argument("plan", type=Path)
    challenge = sub.add_parser(
        "challenge", help="Evaluate evidence and counterevidence against a fixed protocol"
    )
    for name in ("plan", "left", "right"):
        challenge.add_argument(name)
    sub.add_parser("replay-challenge", help="Reproduce a challenge report").add_argument("address")
    kep = sub.add_parser("decode-kepler", help="Decode original public Kepler light curve")
    kep.add_argument("address")
    kep.add_argument("--mirror", help="Matching public MAST cloud archive acquisition")
    sub.add_parser("replay-kepler", help="Replay native photometry").add_argument("address")
    dim = sub.add_parser(
        "discover-dimming", help="Search training-only periodic box-dimming hypotheses"
    )
    dim.add_argument("training")
    dim.add_argument("--min-period", type=float, default=0.5)
    dim.add_argument("--max-period", type=float, default=10.0)
    dim.add_argument("--grid-points", type=int, default=12000)
    dim.add_argument(
        "--durations", type=float, nargs="+", default=[0.04, 0.06, 0.08, 0.10, 0.12, 0.16]
    )
    sub.add_parser("replay-dimming", help="Reproduce GENESIS training search").add_argument(
        "address"
    )
    dimcheck = sub.add_parser("challenge-dimming", help="Test frozen ephemeris in later quarters")
    dimcheck.add_argument("hypothesis")
    dimcheck.add_argument("holdouts", nargs="+")
    dimcheck.add_argument("--minimum-events", type=int, default=5)
    dimcheck.add_argument("--positive-fraction", type=float, default=0.75)
    dimcheck.add_argument("--minimum-margin", type=float, default=0.0001)
    dimcheck.add_argument("--minimum-coverage", type=float, default=0.5)
    sub.add_parser(
        "replay-dimming-challenge", help="Replay frozen ephemeris challenge"
    ).add_argument("address")
    dream = sub.add_parser("dream-propose", help="Learn and compare competing photometric models")
    dream.add_argument("training")
    dream.add_argument("--min-period", type=float, default=0.2)
    dream.add_argument("--max-period", type=float, default=15.0)
    dream.add_argument("--grid-points", type=int, default=12000)
    dream.add_argument("--fit-fraction", type=float, default=0.7)
    dream.add_argument("--channel", choices=("pdc", "sap"), default="pdc")
    sub.add_parser("replay-dream", help="Replay automatic candidate generation").add_argument(
        "address"
    )
    dreamcheck = sub.add_parser(
        "dream-challenge", help="Challenge frozen competing models on later observations"
    )
    dreamcheck.add_argument("proposal")
    dreamcheck.add_argument("holdouts", nargs="+")
    dreamcheck.add_argument("--calibration-fraction", type=float, default=0.15)
    dreamcheck.add_argument("--minimum-improvement", type=float, default=0.05)
    dreamcheck.add_argument("--minimum-coverage", type=float, default=0.5)
    sub.add_parser("replay-dream-challenge", help="Replay all DREAM evidence").add_argument(
        "address"
    )
    oracle = sub.add_parser(
        "oracle-fit", help="Fit, select and calibrate daily forecast models in disjoint intervals"
    )
    oracle.add_argument("source")
    for field in ("fit-start", "fit-end", "selection-end", "calibration-end"):
        oracle.add_argument("--" + field, required=True)
    oracle.add_argument("--element")
    oracle.add_argument("--horizons", nargs="+", type=int, default=[1, 7, 30])
    oracle.add_argument("--alpha", type=float, default=0.1)
    oracle.add_argument("--regularization", type=float, default=10.0)
    oracle.add_argument("--minimum", type=int, default=180)
    ev = sub.add_parser(
        "oracle-evaluate", help="Evaluate frozen model on a later historical period"
    )
    ev.add_argument("model")
    ev.add_argument("source")
    ev.add_argument("--end", required=True)
    ev.add_argument("--rolling-days", type=int)
    ev.add_argument("--minimum-resolved", type=int, default=180)
    issue = sub.add_parser("oracle-issue", help="Record prospective forecasts at current UTC time")
    issue.add_argument("model")
    issue.add_argument("source")
    issue.add_argument("--rolling-days", type=int)
    issue.add_argument("--minimum-resolved", type=int, default=180)
    resolve = sub.add_parser(
        "oracle-resolve", help="Score past issuance from a later native acquisition"
    )
    resolve.add_argument("issuance")
    resolve.add_argument("source")
    sub.add_parser("replay-oracle", help="Replay ORACLE artifacts").add_argument("address")
    symbolic = sub.add_parser(
        "discover-formula",
        help="Generate empirical mathematical expression trees from observations",
    )
    symbolic.add_argument("left")
    symbolic.add_argument("right")
    for field in ("fit-start", "fit-end", "selection-end"):
        symbolic.add_argument("--" + field, required=True)
    symbolic.add_argument("--left-element")
    symbolic.add_argument("--right-element")
    symbolic.add_argument("--max-nodes", type=int, default=7)
    symbolic.add_argument("--beam", type=int, default=12)
    symbolic.add_argument("--penalty", type=float, default=0.005)
    symbolic.add_argument("--minimum", type=int, default=180)
    sub.add_parser("replay-formula", help="Replay symbolic search").add_argument("address")
    symcheck = sub.add_parser(
        "challenge-formula", help="Challenge frozen formula on later observations"
    )
    symcheck.add_argument("proposal")
    symcheck.add_argument("--end", required=True)
    symcheck.add_argument("--minimum-improvement", type=float, default=0.05)
    symcheck.add_argument("--minimum-coverage", type=float, default=0.7)
    sub.add_parser("replay-formula-challenge", help="Replay formula challenge").add_argument(
        "address"
    )
    retrain = sub.add_parser("evolution-retrain", help="Create a later research model candidate")
    retrain.add_argument("incumbent")
    retrain.add_argument("source")
    for field in ("fit-start", "fit-end", "selection-end", "calibration-end"):
        retrain.add_argument("--" + field, required=True)
    assess = sub.add_parser(
        "evolution-assess", help="Compare candidate and incumbent on matched later outcomes"
    )
    assess.add_argument("incumbent")
    assess.add_argument("candidate")
    assess.add_argument("source")
    assess.add_argument("--start", required=True)
    assess.add_argument("--end", required=True)
    assess.add_argument("--minimum", type=int, default=90)
    assess.add_argument("--minimum-coverage", type=float, default=0.7)
    assess.add_argument("--minimum-gain", type=float, default=0.02)
    assess.add_argument("--maximum-score-regression", type=float, default=0.05)
    assess.add_argument("--minimum-interval-coverage", type=float, default=0.8)
    sub.add_parser("replay-evolution", help="Replay model assessment").add_argument("address")
    sub.add_parser("evolution-init", help="Initialize local research model registry").add_argument(
        "model"
    )
    ap = sub.add_parser(
        "evolution-apply", help="Record evidence-gated local research promotion or rejection"
    )
    ap.add_argument("assessment")
    ap.add_argument("--expected-head", required=True)
    rb = sub.add_parser("evolution-rollback", help="Append rollback to prior local research model")
    rb.add_argument("--expected-head", required=True)
    rb.add_argument("--reason", required=True)
    sub.add_parser("evolution-status", help="Inspect local versioned research events")
    wild = sub.add_parser(
        "wild-dream", help="Generate a broad population of speculative mathematical hypotheses"
    )
    wild.add_argument("training")
    wild.add_argument("--count", type=int, default=1200)
    wild.add_argument("--seed", type=int, default=1729)
    wild.add_argument("--max-terms", type=int, default=10)
    wild.add_argument("--max-depth", type=int, default=6)
    wild.add_argument("--max-nodes", type=int, default=160)
    wild.add_argument("--channel", choices=("sap", "pdc"), default="sap")
    wild.add_argument("--min-period", type=float, default=0.2)
    wild.add_argument("--max-period", type=float, default=15.0)
    sub.add_parser("replay-wild", help="Replay broad hypothesis generation").add_argument("address")
    cold = sub.add_parser("cold-screen", help="Screen every hypothesis against strong baselines")
    cold.add_argument("proposal")
    cold.add_argument("--min-gain", type=float, default=0.05)
    cold.add_argument("--max-finalists", type=int, default=3)
    sub.add_parser("replay-cold-screen", help="Replay cold screening").add_argument("address")
    confirm = sub.add_parser(
        "cold-confirm", help="Challenge frozen survivors against later quarters"
    )
    confirm.add_argument("screen")
    confirm.add_argument("holdouts", nargs="+")
    confirm.add_argument("--minimum-gain", type=float, default=0.05)
    confirm.add_argument("--minimum-coverage", type=float, default=0.5)
    sub.add_parser("replay-cold-confirm", help="Replay later confirmation").add_argument("address")
    keygen = sub.add_parser(
        "peer-keygen", help="Generate an independent local Ed25519 node identity"
    )
    keygen.add_argument("key", type=Path)
    export = sub.add_parser(
        "peer-export", help="Sign explicitly selected research evidence for sharing"
    )
    export.add_argument("output", type=Path)
    export.add_argument("roots", nargs="+")
    export.add_argument("--key", required=True, type=Path)
    export.add_argument("--acknowledge-rights", action="store_true")
    export.add_argument("--noncommercial", action="store_true")
    export.add_argument("--max-bytes", type=int, default=512 * 1024 * 1024)
    imp = sub.add_parser("peer-import", help="Verify and import a pinned-peer signed bundle")
    imp.add_argument("bundle", type=Path)
    imp.add_argument("--trusted", required=True)
    imp.add_argument("--allow-noncommercial", action="store_true")
    imp.add_argument("--max-bytes", type=int, default=512 * 1024 * 1024)
    pf = sub.add_parser("peer-fetch", help="Pull a signed evidence bundle from an explicit peer")
    pf.add_argument("url")
    pf.add_argument("--trusted", required=True)
    pf.add_argument("--allow-noncommercial", action="store_true")
    pf.add_argument("--max-bytes", type=int, default=512 * 1024 * 1024)
    ps = sub.add_parser("peer-serve", help="Serve one explicitly selected signed evidence bundle")
    ps.add_argument("bundle", type=Path)
    ps.add_argument("--host", default="127.0.0.1")
    ps.add_argument("--port", type=int, default=8765)
    ps.add_argument("--certificate", type=Path)
    ps.add_argument("--tls-key", type=Path)
    sub.add_parser("peer-replay", help="Explicit independent offline research replay").add_argument(
        "address"
    )
    sub.add_parser(
        "invention-capabilities", help="Inspect implemented invention generators and validators"
    )
    inv = sub.add_parser("invention-propose", help="Archive an inert typed invention JSON")
    inv.add_argument("file", type=Path)
    inv_assess = sub.add_parser(
        "invention-assess", help="Record inconclusive status for an unsupported manual invention"
    )
    inv_assess.add_argument("proposal")
    inv_plan = sub.add_parser(
        "invention-generate", help="Freeze an environmental telemetry design campaign"
    )
    inv_plan.add_argument(
        "--training", nargs=3, required=True, metavar=("SNAPSHOT", "START", "END")
    )
    inv_plan.add_argument(
        "--holdout", nargs=3, action="append", required=True, metavar=("SNAPSHOT", "START", "END")
    )
    inv_plan.add_argument("--seed", type=int, default=0)
    inv_plan.add_argument("--minimum-coverage-ppm", type=int, default=800000)
    inv_plan.add_argument("--minimum-savings-ppm", type=int, default=200000)
    inv_plan.add_argument("--minimum-gain-ppm", type=int, default=50000)
    for command in ("invention-screen", "invention-confirm", "invention-replay", "invention-adapt"):
        sub.add_parser(command).add_argument("address")
    water = sub.add_parser(
        "water-generate", help="Freeze nonpotable rainwater system design campaign"
    )
    water.add_argument("--training", nargs=3, required=True, metavar=("SNAPSHOT", "START", "END"))
    water.add_argument(
        "--holdout", nargs=3, action="append", required=True, metavar=("SNAPSHOT", "START", "END")
    )
    water.add_argument("--scenario", type=Path, help="Optional explicit research scenario JSON")
    water.add_argument("--seed", type=int, default=0)
    water.add_argument("--minimum-coverage-ppm", type=int, default=800000)
    water.add_argument("--minimum-gain-ppm", type=int, default=30000)
    water.add_argument("--minimum-segment-days", type=int, default=7)
    for command in ("water-screen", "water-confirm", "water-replay"):
        sub.add_parser(command).add_argument("address")
    plant = sub.add_parser("plant-generate", help="Freeze research plant-water controller campaign")
    plant.add_argument("--training", nargs=3, required=True)
    plant.add_argument("--holdout", nargs=3, action="append", required=True)
    plant.add_argument("--seed", type=int, default=0)
    for command in ("plant-screen", "plant-confirm", "plant-replay"):
        sub.add_parser(command).add_argument("address")
    sub.add_parser(
        "ocean-summarize", help="Archive independently verified ocean surface temperature summary"
    ).add_argument("address")
    sub.add_parser(
        "mineral-atlas", help="List mineral research reach and sourced established medicine context"
    )
    sub.add_parser("world-capabilities", help="List registered counterfactual world laboratories")
    portfolio = sub.add_parser(
        "research-plan", help="Freeze a cross-domain DREAM research portfolio"
    )
    portfolio.add_argument("--models", nargs="+", help="Registered model IDs; defaults to all")
    portfolio.add_argument("--seeds", type=int, nargs="+", default=[0])
    advance = sub.add_parser(
        "research-run", help="Advance a plan or resume a durable research checkpoint"
    )
    advance.add_argument("address")
    advance.add_argument("--limit", type=int, default=1)
    sub.add_parser("research-status", help="Inspect per-domain progress and verdicts").add_argument(
        "address"
    )
    sub.add_parser("research-replay", help="Replay all assessed portfolio campaigns").add_argument(
        "address"
    )
    online_plan = sub.add_parser(
        "online-plan", help="Freeze approved-domain public scientific research searches"
    )
    online_plan.add_argument(
        "--domains", nargs="+", help="Registered research domain names; defaults to all"
    )
    online_plan.add_argument("--providers", nargs="+", choices=("crossref", "datacite"))
    online_plan.add_argument("--rows", type=int, default=5)
    online_plan.add_argument("--ocean-station", nargs=3, metavar=("STATION", "START", "END"))
    online_run = sub.add_parser(
        "online-run", help="Execute bounded public research queries with durable resume"
    )
    online_run.add_argument("address")
    online_run.add_argument("--limit", type=int, default=2)
    online_run.add_argument("--attempts", type=int, default=2)
    online_run.add_argument("--timeout", type=int, default=20)
    online_run.add_argument("--byte-limit", type=int, default=2 * 1024 * 1024)
    sub.add_parser(
        "online-status", help="Inspect archived results and pending public research jobs"
    ).add_argument("address")
    sub.add_parser("online-replay", help="Replay archived online evidence offline").add_argument(
        "address"
    )
    question = sub.add_parser("question-plan", help="Freeze a bounded public scientific question")
    question.add_argument("question")
    question_run = sub.add_parser("question-run", help="Acquire and checkpoint question sources")
    question_run.add_argument("address")
    question_run.add_argument("--limit", type=int, default=16)
    question_run.add_argument("--timeout", type=int, default=15)
    question_run.add_argument("--max-archive-bytes", type=int, default=512 * 1024**2)
    sub.add_parser(
        "question-status", help="Inspect and replay archived question sources"
    ).add_argument("address")
    sub.add_parser(
        "question-replay", help="Replay an individual question source receipt"
    ).add_argument("address")
    weather_plan = sub.add_parser(
        "question-weather-plan", help="Freeze a station weather association question"
    )
    weather_plan.add_argument("question")
    weather_run = sub.add_parser(
        "question-weather-run", help="Acquire real NOAA data and test the frozen question"
    )
    weather_run.add_argument("address")
    weather_run.add_argument(
        "--harvester", type=Path, default=Path("harvester/build/terramind_harvester")
    )
    weather_run.add_argument("--quota-bytes", type=int, default=1024**3)
    weather_reuse = sub.add_parser(
        "question-weather-analyze",
        help="Investigate a new question from a previously verified native archive",
    )
    weather_reuse.add_argument("address")
    weather_reuse.add_argument("source_report")
    sub.add_parser(
        "question-weather-replay", help="Replay the measured weather question report offline"
    ).add_argument("address")
    investigate_question = sub.add_parser(
        "question-investigate", help="Acquire evidence and run registered question-specific tests"
    )
    investigate_question.add_argument("address")
    investigate_question.add_argument("--timeout", type=int, default=15)
    investigate_question.add_argument("--max-archive-bytes", type=int, default=512 * 1024**2)
    investigate_question.add_argument(
        "--follow", action="store_true", help="Resume pending sources until settled or stopped"
    )
    sub.add_parser(
        "question-analyze", help="Screen archived question evidence without network acquisition"
    ).add_argument("address")
    sub.add_parser(
        "question-investigation-replay",
        help="Replay a frozen investigation and every source receipt",
    ).add_argument("address")
    watch_question = sub.add_parser(
        "question-watch", help="Continuously refresh question evidence with durable generations"
    )
    watch_question.add_argument("address")
    watch_question.add_argument("--refresh-seconds", type=int, default=86400)
    watch_question.add_argument("--timeout", type=int, default=15)
    watch_question.add_argument("--max-archive-bytes", type=int, default=512 * 1024**2)
    cycle = sub.add_parser("cycle-plan", help="Freeze independent online and local research lanes")
    cycle.add_argument("--models", nargs="+")
    cycle.add_argument("--seeds", type=int, nargs="+", default=[0])
    cycle.add_argument("--providers", nargs="+", choices=("crossref", "datacite"))
    cycle.add_argument("--rows", type=int, default=5)
    cycle.add_argument("--ocean-station", nargs=3, metavar=("STATION", "START", "END"))
    run_cycle = sub.add_parser(
        "cycle-run", help="Resume both research lanes with durable checkpoints"
    )
    run_cycle.add_argument("address")
    run_cycle.add_argument("--local-limit", type=int, default=2)
    run_cycle.add_argument("--online-limit", type=int, default=4)
    run_cycle.add_argument("--attempts", type=int, default=2)
    run_cycle.add_argument("--timeout", type=int, default=20)
    run_cycle.add_argument("--byte-limit", type=int, default=2 * 1024 * 1024)
    sub.add_parser(
        "cycle-status", help="Retrieve checkpoint and DOI candidate catalogue"
    ).add_argument("address")
    sub.add_parser("cycle-replay", help="Replay both lanes without internet").add_argument(
        "address"
    )
    sub.add_parser(
        "bio-discover", help="Compare competing morphology hypotheses on a frozen split"
    ).add_argument("address")
    sub.add_parser("bio-discovery-replay").add_argument("address")
    koi = sub.add_parser(
        "planet-catalog", help="Retrieve target-specific NASA KOI catalog snapshot"
    )
    koi.add_argument("target", type=int)
    koi.add_argument("--timeout", type=int, default=20)
    screen = sub.add_parser(
        "planet-screen", help="Compare replayed transit signal with known KOI periods"
    )
    screen.add_argument("challenge")
    screen.add_argument("catalog")
    sub.add_parser("planet-replay").add_argument("address")
    for command in ("bio-fetch", "bio-run"):
        bio_cmd = sub.add_parser(command, help="Acquire approved public biological morphology data")
        bio_cmd.add_argument("dataset", choices=("iris", "penguins"))
        bio_cmd.add_argument("--timeout", type=int, default=20)
    bio_ingest = sub.add_parser("bio-ingest", help="Ingest an authorized local morphology CSV")
    bio_ingest.add_argument("dataset", choices=("iris", "penguins"))
    bio_ingest.add_argument("file", type=Path)
    bio_decode = sub.add_parser("bio-decode", help="Decode archived morphology acquisition")
    bio_decode.add_argument("dataset", choices=("iris", "penguins"))
    bio_decode.add_argument("address")
    sub.add_parser(
        "bio-status", help="Inspect provenance, missingness and held-out metrics"
    ).add_argument("address")
    for command in ("bio-plan", "bio-fit", "bio-challenge", "bio-replay"):
        sub.add_parser(command).add_argument("address")
    biodiversity = sub.add_parser(
        "biodiversity-count", help="Retrieve aggregate GBIF indexed occurrence count"
    )
    biodiversity.add_argument("year", type=int)
    biodiversity.add_argument("--timeout", type=int, default=20)
    sub.add_parser(
        "biodiversity-decode", help="Decode archived aggregate GBIF response"
    ).add_argument("address")
    sub.add_parser(
        "biodiversity-replay", help="Replay archived aggregate count offline"
    ).add_argument("address")
    world_create = sub.add_parser("world-create", help="Archive an inert world definition JSON")
    world_create.add_argument("file", type=Path)
    world_gen = sub.add_parser("world-generate", help="Generate a frozen, typed world campaign")
    world_gen.add_argument("model")
    world_gen.add_argument("--seed", type=int, default=0)
    for command in ("world-challenge", "world-replay"):
        sub.add_parser(command).add_argument("address")
    ep = sub.add_parser(
        "world-evolve-plan", help="Freeze failure-driven revisions and model-relative predictions"
    )
    ep.add_argument("report")
    ep.add_argument("--seed", type=int, default=0)
    er = sub.add_parser("world-evolve-run", help="Run sequential bounded world evolution")
    er.add_argument("report")
    er.add_argument("--seed", type=int, default=0)
    er.add_argument("--generations", type=int, default=1)
    for command in ("world-evolve-assess", "world-evolution-replay", "world-repair-audit"):
        sub.add_parser(command).add_argument("address")
    tp = sub.add_parser("transfer-policy", help="Pin a locally reviewed public-key role policy")
    tp.add_argument("file", type=Path)
    tp.add_argument("--acknowledge-local-trust", action="store_true", required=True)
    td = sub.add_parser(
        "transfer-dossier", help="Create and locally register an unproven virtual candidate"
    )
    td.add_argument("report")
    td.add_argument("--policy")
    td.add_argument("--prior")
    te = sub.add_parser("transfer-event", help="Sign and append an authorized human event")
    te.add_argument("dossier")
    te.add_argument("kind", choices=("REVIEW", "MEASURE", "ATTEST", "REVOKE"))
    te.add_argument("payload", type=Path)
    te.add_argument("--key", type=Path, required=True)
    ti = sub.add_parser(
        "transfer-import-event", help="Import signed event JSON from an authorized participant"
    )
    ti.add_argument("file", type=Path)
    for command in (
        "transfer-register",
        "transfer-status",
        "transfer-untrust",
        "transfer-feedback",
        "transfer-replay",
    ):
        sub.add_parser(command).add_argument("address")
    args = parser.parse_args(argv)
    try:
        if private:
            require_local_command(args.command)
            args.vault = args.vault.expanduser()
            prepare_vault(args.vault)
        vault = Vault(args.vault)
        match args.command:
            case "ingest-ghcn":
                address = ingest(
                    vault,
                    args.station,
                    *(read_limited(getattr(args, key)) for key in ("stations", "daily", "version")),
                )
                print(address)
            case "fetch-ghcn-native":
                for station, address in fetch_native(
                    vault, args.stations, args.harvester, args.quota_bytes, args.concurrency
                ):
                    print(station, address)
            case "ingest-ghcn-harvest":
                refs = {
                    name: getattr(args, name)
                    for name in ("stations", "daily", "version", "version_after")
                }
                print(ingest_native(vault, args.station, refs))
            case "fetch-ghcn":
                print(fetch(vault, args.station))
            case "queue-add":
                from .queue import AcquisitionQueue, Request

                spec = Request(
                    args.url,
                    args.provider,
                    args.version,
                    args.format,
                    args.rights,
                    args.level,
                    args.max_bytes,
                    args.expected_sha256,
                )
                print(AcquisitionQueue(vault).enqueue(spec, args.repeat))
            case "queue-run":
                from .queue import AcquisitionQueue

                results = AcquisitionQueue(vault).run(
                    args.harvester,
                    args.quota_bytes,
                    args.limit,
                    args.ca_file,
                    args.concurrency,
                    args.per_host,
                )
                print(json.dumps(results, indent=2))
                return 1 if any(r["state"] == "failed" for r in results) else 0
            case "queue-status":
                from .queue import AcquisitionQueue

                print(json.dumps(AcquisitionQueue(vault).status(), indent=2))
            case "queue-retry":
                from .queue import AcquisitionQueue

                AcquisitionQueue(vault).retry(args.job_id)
            case "discover":
                from .catalog import CatalogQuery, discover

                q = CatalogQuery(
                    args.provider,
                    args.collection,
                    args.start,
                    args.end,
                    tuple(args.bbox.split(",")) if args.bbox else None,
                    args.limit,
                    args.page_size,
                    args.max_pages,
                    args.version,
                )
                print(discover(vault, q))
            case "discover-goes":
                from .goes import GoesQuery, discover_goes

                print(
                    discover_goes(
                        vault,
                        GoesQuery(
                            args.satellite,
                            args.hour,
                            args.sector,
                            args.band,
                            args.mode,
                            args.limit,
                            args.page_size,
                            args.max_pages,
                        ),
                    )
                )
            case "discover-glm":
                from .goes import GoesGlmQuery, discover_goes

                print(
                    discover_goes(
                        vault,
                        GoesGlmQuery(
                            args.satellite, args.hour, args.limit, args.page_size, args.max_pages
                        ),
                    )
                )
            case "decode-glm":
                from .lightning import decode_glm

                print(decode_glm(vault, args.address))
            case "join-scene":
                from .lightning import join_scene

                print(join_scene(vault, args.rasters, args.lightning))
            case "replay-lightning":
                from .lightning import replay_lightning

                print("Reproduced:", replay_lightning(vault, args.address))
            case "decode-goes":
                from .goes import decode_goes

                print(decode_goes(vault, args.address))
            case "replay-raster":
                from .goes import replay_raster

                print("Reproduced:", replay_raster(vault, args.address))
            case "analyze-raster":
                from .raster_patterns import analyze_raster

                print(
                    analyze_raster(
                        vault, args.target, args.history, args.min_history, args.threshold
                    )
                )
            case "replay-raster-analysis":
                from .raster_patterns import replay_raster_analysis

                print("Reproduced:", replay_raster_analysis(vault, args.address))
            case "catalog-entries":
                from .catalog import entries

                print(json.dumps(entries(vault, args.address), indent=2, ensure_ascii=False))
            case "replay-catalog":
                from .catalog import replay_catalog

                print("Reproduced:", replay_catalog(vault, args.address))
            case "catalog-queue":
                from .catalog import entries
                from .queue import AcquisitionQueue, Request

                records = entries(vault, args.address)
                if not 0 <= args.index < len(records):
                    raise ValueError("Catalog entry index out of bounds")
                record = records[args.index]
                candidates = record["download_candidates"]
                if not 0 <= args.candidate < len(candidates):
                    raise ValueError("Download candidate index out of bounds")
                spec = Request(
                    candidates[args.candidate],
                    record["provider"],
                    record.get("revision") or "unknown",
                    args.format,
                    args.rights,
                    args.level,
                    args.max_bytes,
                    args.expected_sha256,
                )
                print(AcquisitionQueue(vault).enqueue(spec))
            case "analyze":
                from .anomaly import analyze

                print(analyze(vault, args.snapshot, args.window, args.min_history, args.threshold))
            case "analyze-temporal":
                from .temporal import temporal

                print(
                    temporal(
                        vault,
                        args.snapshot,
                        args.element,
                        args.years,
                        args.radius,
                        args.min_years,
                        args.threshold,
                        tuple(args.scales),
                        args.reference_days,
                    )
                )
            case "associate-temporal":
                from .temporal import associate

                print(
                    associate(
                        vault, args.left, args.right, args.start, args.split, args.end, args.minimum
                    )
                )
            case "replay-temporal":
                from .temporal import replay_temporal

                print("Reproduced:", replay_temporal(vault, args.address))
            case "coverage-plan":
                from . import coverage

                if args.latest and args.sources:
                    raise ValueError("Choose explicit references or --latest, not both")
                print(
                    coverage.freeze(
                        vault, coverage.latest_roots(vault) if args.latest else args.sources
                    )
                )
            case "coverage-run":
                from . import coverage

                print(coverage.run(vault, args.address))
            case "coverage-results":
                from . import coverage

                print(json.dumps(coverage.results(vault, args.address), indent=2, sort_keys=True))
            case "coverage-replay":
                from . import coverage

                coverage.results(vault, args.address)
                print("Reproduced:", args.address)
            case "eagle-eye-plan":
                from .eagle_eye import freeze

                print(
                    freeze(
                        vault,
                        args.sources,
                        scales=args.scales,
                        max_lag=args.max_lag,
                        minimum=args.minimum,
                        tail_rank=args.tail_rank,
                        bounds=args.bounds,
                    )
                )
            case "eagle-eye-run":
                from .eagle_eye import run

                print(run(vault, args.address))
            case "eagle-eye-results":
                from .eagle_eye import results

                print(json.dumps(results(vault, args.address), indent=2, sort_keys=True))
            case "eagle-eye-replay":
                from .eagle_eye import replay as replay_eagle

                print("Reproduced:", replay_eagle(vault, args.address))
            case "eagle-eye-tess":
                from .eagle_eye_tess import run as tess_run

                print(tess_run(vault, args.sky, args.crossmatch, args.tess))
            case "eagle-eye-tess-results":
                from .eagle_eye_tess import SCHEMA as TESS_SCHEMA

                report = vault.verify(args.address)
                if report["schema"] != TESS_SCHEMA:
                    raise ValueError("Expected TESS follow-up report")
                print(json.dumps(report["result"], indent=2, sort_keys=True))
            case "eagle-eye-blindspots":
                from .eagle_eye import blindspots

                print(json.dumps(blindspots(vault, args.address), indent=2, sort_keys=True))
            case "eagle-eye-sky":
                from .eagle_eye_sky import run as sky_run

                print(sky_run(vault, args.hypothesis, args.holdouts, args.catalog))
            case "eagle-eye-sky-results":
                from .eagle_eye_sky import results as sky_results

                print(json.dumps(sky_results(vault, args.address), indent=2, sort_keys=True))
            case "eagle-followup-plan":
                from .eagle_followup import freeze

                print(freeze(vault, args.discovery, args.question_index, args.start, args.end))
            case "eagle-followup-run":
                from .eagle_followup import run

                print(run(vault, args.plan, args.sources))
            case "eagle-followup-results":
                from .eagle_followup import results

                print(json.dumps(results(vault, args.address), indent=2, sort_keys=True))
            case "eagle-followup-replay":
                from .eagle_followup import replay as replay_followup

                print("Reproduced:", replay_followup(vault, args.address))
            case "analysis-results":
                record = vault.verify(args.address)
                if record["schema"] != "terramind.analysis.v1":
                    raise ValueError("Not an analysis manifest")
                sys.stdout.buffer.write(vault.get(record["candidates"]["sha256"]))
            case "replay-analysis":
                from .anomaly import replay_analysis

                print("Reproduced:", replay_analysis(vault, args.address))
            case "buoy-acquire":
                from .ocean import acquire

                print(acquire(vault, args.station, args.timeout))
            case "ocean-queue":
                from .queue import AcquisitionQueue
                from .ocean_observations import request

                print(
                    AcquisitionQueue(vault).enqueue(
                        request(args.station, args.start, args.end), args.repeat
                    )
                )
            case "ocean-decode":
                from .ocean_observations import decode

                print(decode(vault, args.address))
            case "ocean-replay":
                schema = vault.manifest(args.address)["schema"]
                if schema == "terramind.ocean-water-level.v1":
                    from .ocean_observations import replay
                elif schema == "terramind.ocean-sst-summary.v1":
                    from .ocean import replay
                else:
                    raise ValueError("Expected ocean observation evidence")
                print("Reproduced:", replay(vault, args.address))
            case "decode-solar":
                from .solar import decode_solar

                print(decode_solar(vault, args.address))
            case "replay-solar":
                from .solar import replay_solar

                print("Reproduced:", replay_solar(vault, args.address))
            case "register-challenge":
                from .challenger import register_plan

                with args.plan.open("rb") as file:
                    raw = file.read(16385)
                if len(raw) > 16384:
                    raise ValueError("Challenge plan exceeds size bound")
                print(register_plan(vault, json.loads(raw)))
            case "challenge":
                from .challenger import challenge

                print(challenge(vault, args.plan, args.left, args.right))
            case "replay-challenge":
                from .challenger import replay_challenge

                print("Reproduced:", replay_challenge(vault, args.address))
            case "decode-kepler":
                from .astronomy import decode_kepler

                print(decode_kepler(vault, args.address, args.mirror))
            case "replay-kepler":
                from .astronomy import replay_kepler

                print("Reproduced:", replay_kepler(vault, args.address))
            case "discover-dimming":
                from .astronomy import discover_dimming

                print(
                    discover_dimming(
                        vault,
                        args.training,
                        args.min_period,
                        args.max_period,
                        args.grid_points,
                        tuple(args.durations),
                    )
                )
            case "replay-dimming":
                from .astronomy import replay_dimming

                print("Reproduced:", replay_dimming(vault, args.address))
            case "challenge-dimming":
                from .astronomy import challenge_dimming

                print(
                    challenge_dimming(
                        vault,
                        args.hypothesis,
                        args.holdouts,
                        args.minimum_events,
                        args.positive_fraction,
                        args.minimum_margin,
                        args.minimum_coverage,
                    )
                )
            case "replay-dimming-challenge":
                from .astronomy import replay_dimming_challenge

                print("Reproduced:", replay_dimming_challenge(vault, args.address))
            case "dream-propose":
                from .dream import propose

                print(
                    propose(
                        vault,
                        args.training,
                        args.min_period,
                        args.max_period,
                        args.grid_points,
                        args.fit_fraction,
                        args.channel,
                    )
                )
            case "replay-dream":
                from .dream import replay_proposal

                print("Reproduced:", replay_proposal(vault, args.address))
            case "dream-challenge":
                from .dream import challenge

                print(
                    challenge(
                        vault,
                        args.proposal,
                        args.holdouts,
                        args.calibration_fraction,
                        args.minimum_improvement,
                        args.minimum_coverage,
                    )
                )
            case "replay-dream-challenge":
                from .dream import replay_challenge

                print("Reproduced:", replay_challenge(vault, args.address))
            case "oracle-fit":
                from .oracle import fit_oracle

                print(
                    fit_oracle(
                        vault,
                        args.source,
                        args.fit_start,
                        args.fit_end,
                        args.selection_end,
                        args.calibration_end,
                        args.element,
                        args.horizons,
                        args.alpha,
                        args.regularization,
                        args.minimum,
                    )
                )
            case "oracle-evaluate":
                from .oracle import evaluate, evaluate_adaptive

                print(
                    evaluate_adaptive(
                        vault,
                        args.model,
                        args.source,
                        args.end,
                        args.rolling_days,
                        args.minimum_resolved,
                    )
                    if args.rolling_days is not None
                    else evaluate(vault, args.model, args.source, args.end)
                )
            case "oracle-issue":
                from .oracle import issue

                print(
                    issue(
                        vault,
                        args.model,
                        args.source,
                        args.rolling_days,
                        args.minimum_resolved if args.rolling_days is not None else None,
                    )
                )
            case "oracle-resolve":
                from .oracle import resolve

                print(resolve(vault, args.issuance, args.source))
            case "replay-oracle":
                from .oracle import replay_oracle

                print("Reproduced:", replay_oracle(vault, args.address))
            case "discover-formula":
                from .symbolic import generate

                print(
                    generate(
                        vault,
                        args.left,
                        args.right,
                        args.fit_start,
                        args.fit_end,
                        args.selection_end,
                        args.left_element,
                        args.right_element,
                        args.max_nodes,
                        args.beam,
                        args.penalty,
                        args.minimum,
                    )
                )
            case "replay-formula":
                from .symbolic import replay_symbolic

                print("Reproduced:", replay_symbolic(vault, args.address))
            case "challenge-formula":
                from .symbolic import challenge

                print(
                    challenge(
                        vault,
                        args.proposal,
                        args.end,
                        args.minimum_improvement,
                        args.minimum_coverage,
                    )
                )
            case "replay-formula-challenge":
                from .symbolic import replay_challenge

                print("Reproduced:", replay_challenge(vault, args.address))
            case "evolution-retrain":
                from .evolution import retrain

                print(
                    retrain(
                        vault,
                        args.incumbent,
                        args.source,
                        args.fit_start,
                        args.fit_end,
                        args.selection_end,
                        args.calibration_end,
                    )
                )
            case "evolution-assess":
                from .evolution import assess

                print(
                    assess(
                        vault,
                        args.incumbent,
                        args.candidate,
                        args.source,
                        args.start,
                        args.end,
                        args.minimum,
                        args.minimum_coverage,
                        args.minimum_gain,
                        args.maximum_score_regression,
                        args.minimum_interval_coverage,
                    )
                )
            case "replay-evolution":
                from .evolution import replay_assessment

                print("Reproduced:", replay_assessment(vault, args.address))
            case "evolution-init":
                from .evolution import ResearchRegistry

                print(json.dumps(ResearchRegistry(vault).initialize(args.model), indent=2))
            case "evolution-apply":
                from .evolution import ResearchRegistry

                print(
                    json.dumps(
                        ResearchRegistry(vault).apply(args.expected_head, args.assessment), indent=2
                    )
                )
            case "evolution-rollback":
                from .evolution import ResearchRegistry

                print(
                    json.dumps(
                        ResearchRegistry(vault).rollback(args.expected_head, args.reason), indent=2
                    )
                )
            case "evolution-status":
                from .evolution import ResearchRegistry

                print(json.dumps(ResearchRegistry(vault).status(), indent=2))
            case "wild-dream":
                from .wild_dream import propose

                print(
                    propose(
                        vault,
                        args.training,
                        args.count,
                        args.seed,
                        args.max_terms,
                        args.max_depth,
                        args.max_nodes,
                        min_period=args.min_period,
                        max_period=args.max_period,
                        channel=args.channel,
                    )
                )
            case "replay-wild":
                from .wild_dream import replay_wild

                print("Reproduced:", replay_wild(vault, args.address))
            case "cold-screen":
                from .wild_dream import screen

                print(screen(vault, args.proposal, args.min_gain, args.max_finalists))
            case "replay-cold-screen":
                from .wild_dream import replay_screen

                print("Reproduced:", replay_screen(vault, args.address))
            case "cold-confirm":
                from .wild_dream import confirm

                print(
                    confirm(
                        vault, args.screen, args.holdouts, args.minimum_gain, args.minimum_coverage
                    )
                )
            case "replay-cold-confirm":
                from .wild_dream import replay_confirm

                print("Reproduced:", replay_confirm(vault, args.address))
            case "peer-keygen":
                from .peer import keygen

                print(json.dumps(keygen(args.key), indent=2))
            case "peer-export":
                from .peer import export_bundle

                print(
                    json.dumps(
                        export_bundle(
                            vault,
                            args.roots,
                            args.key,
                            args.output,
                            args.max_bytes,
                            args.acknowledge_rights,
                            args.noncommercial,
                        ),
                        indent=2,
                    )
                )
            case "peer-import":
                from .peer import import_bundle

                print(
                    json.dumps(
                        import_bundle(
                            vault,
                            args.bundle,
                            args.trusted,
                            args.max_bytes,
                            args.allow_noncommercial,
                        ),
                        indent=2,
                    )
                )
            case "peer-fetch":
                from .peer import fetch_bundle

                print(
                    json.dumps(
                        fetch_bundle(
                            vault, args.url, args.trusted, args.max_bytes, args.allow_noncommercial
                        ),
                        indent=2,
                    )
                )
            case "peer-serve":
                from .peer import serve

                serve(args.bundle, args.host, args.port, args.certificate, args.tls_key)
            case "peer-replay":
                from .peer import replay_peer

                print("Reproduced:", replay_peer(vault, args.address))
            case "invention-capabilities":
                from .invention import capabilities

                print(json.dumps(capabilities(), indent=2))
            case "invention-propose":
                from .invention import manual

                if args.file.stat().st_size > 128 * 1024:
                    raise ValueError("Proposal JSON exceeds bound")
                print(manual(vault, json.loads(args.file.read_text(encoding="utf-8"))))
            case "invention-assess":
                from .invention import assess_unregistered

                print(assess_unregistered(vault, args.proposal))
            case "invention-generate":
                from .invention import generate

                part = lambda x: dict(zip(("source", "start", "end"), x))
                print(
                    generate(
                        vault,
                        part(args.training),
                        [part(x) for x in args.holdout],
                        args.seed,
                        minimum_coverage_ppm=args.minimum_coverage_ppm,
                        minimum_savings_ppm=args.minimum_savings_ppm,
                        minimum_gain_ppm=args.minimum_gain_ppm,
                    )
                )
            case "invention-screen":
                from .invention import screen

                print(screen(vault, args.address))
            case "invention-confirm":
                from .invention import confirm

                print(confirm(vault, args.address))
            case "invention-adapt":
                from .invention import adapt

                print(adapt(vault, args.address))
            case "invention-replay":
                from .invention import replay as replay_invention

                print("Reproduced:", replay_invention(vault, args.address))
            case "water-generate":
                from .water import generate

                part = lambda x: dict(zip(("source", "start", "end"), x))
                scenario = None
                if args.scenario:
                    if args.scenario.stat().st_size > 4096:
                        raise ValueError("Water scenario exceeds bound")
                    scenario = json.loads(args.scenario.read_text(encoding="utf-8"))
                print(
                    generate(
                        vault,
                        part(args.training),
                        [part(x) for x in args.holdout],
                        scenario,
                        args.seed,
                        minimum_coverage_ppm=args.minimum_coverage_ppm,
                        minimum_gain_ppm=args.minimum_gain_ppm,
                        minimum_segment_days=args.minimum_segment_days,
                    )
                )
            case "water-screen":
                from .water import screen as water_screen

                print(water_screen(vault, args.address))
            case "water-confirm":
                from .water import confirm as water_confirm

                print(water_confirm(vault, args.address))
            case "water-replay":
                from .water import replay as water_replay

                print("Reproduced:", water_replay(vault, args.address))
            case "plant-generate":
                from .plant import generate

                def part(x):
                    return dict(zip(("source", "start", "end"), x))

                print(
                    generate(vault, part(args.training), [part(h) for h in args.holdout], args.seed)
                )
            case "plant-screen":
                from .plant import screen

                print(screen(vault, args.address))
            case "plant-confirm":
                from .plant import confirm

                print(confirm(vault, args.address))
            case "plant-replay":
                from .plant import replay

                print("Reproduced:", replay(vault, args.address))
            case "bio-discover" | "bio-discovery-replay":
                from . import bio_discovery

                print(
                    (
                        bio_discovery.discover
                        if args.command == "bio-discover"
                        else bio_discovery.replay
                    )(vault, args.address)
                )
            case "planet-catalog":
                from .planet_catalog import acquire

                print(acquire(vault, args.target, args.timeout))
            case "planet-screen":
                from .planet_catalog import screen

                print(screen(vault, args.challenge, args.catalog))
            case "planet-replay":
                from .planet_catalog import replay

                print(replay(vault, args.address))
            case "bio-fetch" | "bio-run":
                from . import bio_lab

                action = bio_lab.acquire if args.command == "bio-fetch" else bio_lab.run
                print(action(vault, args.dataset, args.timeout))
            case "bio-ingest":
                from .bio_lab import ingest

                print(ingest(vault, args.dataset, args.file))
            case "bio-decode":
                from .bio_lab import decode

                print(decode(vault, args.dataset, args.address))
            case "bio-status":
                from .bio_lab import status

                print(json.dumps(status(vault, args.address), indent=2, ensure_ascii=False))
            case "bio-plan" | "bio-fit" | "bio-challenge" | "bio-replay":
                from . import bio_lab

                action = {
                    "bio-plan": bio_lab.plan,
                    "bio-fit": bio_lab.fit,
                    "bio-challenge": bio_lab.challenge,
                    "bio-replay": bio_lab.replay,
                }[args.command]
                print(action(vault, args.address))
            case "biodiversity-count":
                from .biodiversity_records import acquire

                print(acquire(vault, args.year, args.timeout))
            case "biodiversity-decode":
                from .biodiversity_records import decode

                print(decode(vault, args.address))
            case "biodiversity-replay":
                from .biodiversity_records import replay

                print("Reproduced:", replay(vault, args.address))
            case "cycle-plan":
                from .research_cycle import freeze

                ocean = None
                if args.ocean_station:
                    from .ocean_observations import selection

                    ocean = selection(*args.ocean_station)
                print(freeze(vault, args.models, args.seeds, args.providers, args.rows, ocean))
            case "cycle-run":
                from .research_cycle import advance

                for checkpoint in advance(
                    vault,
                    args.address,
                    args.local_limit,
                    args.online_limit,
                    args.attempts,
                    args.timeout,
                    args.byte_limit,
                ):
                    print(checkpoint, flush=True)
            case "cycle-status":
                from .research_cycle import status

                print(json.dumps(status(vault, args.address), indent=2, ensure_ascii=False))
            case "cycle-replay":
                from .research_cycle import replay

                print("Reproduced:", replay(vault, args.address))
            case (
                "question-weather-plan"
                | "question-weather-run"
                | "question-weather-analyze"
                | "question-weather-replay"
            ):
                from . import question_weather as weather_question

                if args.command == "question-weather-plan":
                    print(weather_question.freeze(vault, args.question))
                elif args.command in ("question-weather-run", "question-weather-analyze"):
                    if args.command == "question-weather-run":
                        ref, result = weather_question.run(
                            vault, args.address, args.harvester, args.quota_bytes
                        )
                    else:
                        ref, result = weather_question.reuse(
                            vault, args.address, args.source_report
                        )
                    print(
                        json.dumps(
                            {
                                "report_sha256": ref,
                                "report": weather_question.result_summary(vault, result),
                            },
                            indent=2,
                        )
                    )
                else:
                    result = weather_question.replay(vault, args.address)
                    print(json.dumps(weather_question.result_summary(vault, result), indent=2))
            case "question-plan" | "question-run" | "question-status" | "question-replay":
                from . import question_research as questions

                if args.command == "question-plan":
                    print(questions.freeze(vault, args.question))
                elif args.command == "question-run":
                    print(
                        json.dumps(
                            questions.run(
                                vault,
                                args.address,
                                limit=args.limit,
                                timeout=args.timeout,
                                archive_bytes=args.max_archive_bytes,
                            ),
                            indent=2,
                        )
                    )
                elif args.command == "question-status":
                    print(json.dumps(questions.status(vault, args.address), indent=2))
                else:
                    print(json.dumps(questions.replay(vault, args.address), indent=2))
            case "question-investigate" | "question-analyze" | "question-investigation-replay":
                from . import question_discovery as discovery

                if args.command == "question-investigate":
                    for checkpoint in discovery.run(
                        vault,
                        args.address,
                        follow=args.follow,
                        timeout=args.timeout,
                        archive_bytes=args.max_archive_bytes,
                    ):
                        print(json.dumps(checkpoint), flush=True)
                elif args.command == "question-analyze":
                    ref, report = discovery.investigate(vault, args.address)
                    print(json.dumps({"report_sha256": ref, "report": report}, indent=2))
                else:
                    print(json.dumps(discovery.replay(vault, args.address), indent=2))
            case "question-watch":
                from .question_watch import watch

                stream = watch(
                    vault,
                    args.address,
                    refresh_seconds=args.refresh_seconds,
                    timeout=args.timeout,
                    archive_bytes=args.max_archive_bytes,
                )
                try:
                    for checkpoint in stream:
                        print(json.dumps(checkpoint), flush=True)
                except KeyboardInterrupt:
                    print("Question watch stopped; durable checkpoints retained.", file=sys.stderr)
                finally:
                    stream.close()
            case "online-plan":
                from .online_research import freeze

                ocean = None
                if args.ocean_station:
                    from .ocean_observations import selection

                    ocean = selection(*args.ocean_station)
                print(freeze(vault, args.domains, args.providers, args.rows, ocean))
            case "online-run":
                from .online_research import advance

                for checkpoint in advance(
                    vault, args.address, args.limit, args.attempts, args.timeout, args.byte_limit
                ):
                    print(checkpoint, flush=True)
            case "online-status":
                from .online_research import status

                print(json.dumps(status(vault, args.address), indent=2, ensure_ascii=False))
            case "online-replay":
                from .online_research import replay

                print("Reproduced:", replay(vault, args.address))
            case "research-plan":
                from .research_portfolio import freeze

                print(freeze(vault, args.models, args.seeds))
            case "research-run":
                from .research_portfolio import advance

                for checkpoint in advance(vault, args.address, args.limit):
                    print(checkpoint, flush=True)
            case "research-status":
                from .research_portfolio import status

                print(json.dumps(status(vault, args.address), indent=2))
            case "research-replay":
                from .research_portfolio import replay

                print("Reproduced:", replay(vault, args.address))
            case "ocean-summarize":
                from .ocean import summarize

                print(summarize(vault, args.address))
            case "mineral-atlas":
                from .minerals import atlas

                print(json.dumps(atlas(), indent=2))
            case "world-capabilities":
                from .worlds import capabilities

                print(json.dumps(capabilities(), indent=2))
            case "world-create":
                from .worlds import create

                if args.file.stat().st_size > 128 * 1024:
                    raise ValueError("World definition exceeds bound")
                print(create(vault, json.loads(args.file.read_text(encoding="utf-8"))))
            case "world-generate":
                from .worlds import generate

                print(generate(vault, args.model, args.seed))
            case "world-challenge":
                from .worlds import challenge

                print(challenge(vault, args.address))
            case "world-replay":
                from .worlds import replay as world_replay

                print("Reproduced:", world_replay(vault, args.address))
            case "world-evolve-plan":
                from .world_evolution import plan as evolve_plan

                print(evolve_plan(vault, args.report, args.seed))
            case "world-evolve-assess":
                from .world_evolution import assess as evolve_assess

                print(evolve_assess(vault, args.address))
            case "world-evolve-run":
                from .world_evolution import run as evolve_run

                print(evolve_run(vault, args.report, args.generations, args.seed))
            case "world-repair-audit":
                from .world_evolution import audit as repair_audit

                print(repair_audit(vault, args.address))
            case "world-evolution-replay":
                from .world_evolution import replay as evolve_replay

                print("Reproduced:", evolve_replay(vault, args.address))
            case "transfer-policy":
                from .transfer import create_policy, TransferBook

                if args.file.stat().st_size > 32768:
                    raise ValueError("Trust policy file exceeds bound")
                print(
                    TransferBook(vault).trust(
                        create_policy(vault, json.loads(args.file.read_text(encoding="utf-8")))
                    )
                )
            case "transfer-dossier":
                from .transfer import create_dossier, TransferBook

                a = create_dossier(vault, args.report, args.policy, args.prior)
                print(json.dumps(TransferBook(vault).register(a), indent=2))
            case "transfer-event":
                from .transfer import sign_event, TransferBook

                if args.payload.stat().st_size > 32768:
                    raise ValueError("Transfer event payload exceeds bound")
                book = TransferBook(vault)
                state = book.status(args.dossier)
                a = sign_event(
                    vault,
                    args.dossier,
                    state["head"],
                    args.kind,
                    json.loads(args.payload.read_text(encoding="utf-8")),
                    args.key,
                )
                print(json.dumps(book.append(a), indent=2))
            case "transfer-import-event":
                from .transfer import (
                    TransferBook,
                    validate as validate_transfer,
                    verify_links as verify_transfer,
                    EVENT,
                )

                if args.file.stat().st_size > 65536:
                    raise ValueError("Transfer event exceeds bound")
                event = json.loads(args.file.read_text(encoding="utf-8"))
                if not isinstance(event, dict) or event.get("schema") != EVENT:
                    raise ValueError("Expected signed transfer event")
                validate_transfer(event)
                verify_transfer(vault, event)
                print(
                    json.dumps(TransferBook(vault).append(vault.publish_manifest(event)), indent=2)
                )
            case "transfer-register":
                from .transfer import TransferBook

                print(json.dumps(TransferBook(vault).register(args.address), indent=2))
            case "transfer-status":
                from .transfer import TransferBook

                print(json.dumps(TransferBook(vault).status(args.address), indent=2))
            case "transfer-untrust":
                from .transfer import TransferBook

                TransferBook(vault).untrust(args.address)
                print("Local trust removed:", args.address)
            case "transfer-feedback":
                from .transfer import TransferBook

                print(TransferBook(vault).feedback(args.address))
            case "transfer-replay":
                from .transfer import replay as transfer_replay

                print("Reproduced:", transfer_replay(vault, args.address))
            case "verify":
                vault.verify(args.snapshot)
                print("Verified:", args.snapshot)
            case "replay":
                print("Reproduced:", replay(vault, args.snapshot))
            case "manifest":
                print(json.dumps(vault.manifest(args.snapshot), indent=2, ensure_ascii=False))
            case "observations":
                manifest = vault.verify(args.snapshot)
                if manifest["schema"] != "terramind.snapshot.v1":
                    raise ValueError("Native acquisition is not a decoded observation snapshot")
                sys.stdout.buffer.write(vault.get(manifest["observations"]["sha256"]))
    except (ValueError, OSError, ArithmeticError, sqlite3.Error) as error:
        print(f"TerraMind: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
