"""Training data exporter (SFT & RLVR JSONL), live scientific ingestion, and open-license catalog.

Converts verified, content-addressed TerraMind Vault artifacts (formal proofs,
refutations, world-evolution repairs, empirical biology holdouts, live USGS/NOAA/GBIF
Challenger reports, and DOI metadata) into clean JSONL datasets with full SHA-256
provenance and explicit license/scope tags.

Never exports unverified manifests or fabricates scientific claims.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path

from . import live_empirical
from .vault import Vault

SYSTEM_PROMPT = (
    "You are a scientific discovery and verification assistant grounded in TerraMind's "
    "evidence-gated framework. Preserve provenance, distinguish simulation from empirical "
    "evidence, report refutations honestly, and never claim an unverified discovery."
)

OPEN_SCIENCE_CATALOG = [
    {
        "id": "usgs-comcat-earthquakes",
        "domain": "Geophysics & Seismology",
        "license": "Public Domain (US Government / USGS)",
        "endpoint": "https://earthquake.usgs.gov/fdsnws/event/1/query",
        "adapter": "terramind.earthquakes",
        "use_for": "Time-series anomaly detection, chronological holdout forecasting, geophysical event catalogs",
        "commercial_ok": True,
    },
    {
        "id": "noaa-coops-water-levels",
        "domain": "Oceanography & Coastal Physics",
        "license": "Public Domain (US Government / NOAA)",
        "endpoint": "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter",
        "adapter": "terramind.ocean_observations",
        "use_for": "6-minute tidal harmonics, storm surge anomaly screening, QC flag modeling",
        "commercial_ok": True,
    },
    {
        "id": "noaa-ncei-ghcn-daily",
        "domain": "Climate & Meteorology",
        "license": "Public Domain (US Government / NOAA NCEI)",
        "endpoint": "https://www.ncei.noaa.gov/pub/data/ghcn/daily/",
        "adapter": "terramind.ghcn",
        "use_for": "Worldwide daily weather stations, seasonal analogs, Oracle prospective forecasts",
        "commercial_ok": True,
    },
    {
        "id": "nasa-exoplanet-archive-koi",
        "domain": "Astronomy & Exoplanets",
        "license": "Public Domain (NASA / Caltech IPAC)",
        "endpoint": "https://exoplanetarchive.ipac.caltech.edu/TAP/sync",
        "adapter": "terramind.planet_catalog",
        "use_for": "Kepler Objects of Interest periodic dimming screening and harmonic comparison",
        "commercial_ok": True,
    },
    {
        "id": "gbif-occurrence-records",
        "domain": "Biodiversity & Ecology",
        "license": "CC0 / CC-BY (per dataset; preserve attribution)",
        "endpoint": "https://api.gbif.org/v1/occurrence/search",
        "adapter": "terramind.biodiversity_records",
        "use_for": "Aggregate global biodiversity indexing and ecological sampling coverage",
        "commercial_ok": True,
    },
    {
        "id": "openalex-works",
        "domain": "Cross-Domain Scientific Literature Metadata",
        "license": "CC0 1.0 Universal",
        "endpoint": "https://api.openalex.org/works",
        "adapter": "external-json-api",
        "use_for": "Citation graphs, concept taxonomies, cross-disciplinary literature retrieval",
        "commercial_ok": True,
    },
    {
        "id": "crossref-datacite-dois",
        "domain": "Cross-Domain Publication & Dataset Metadata",
        "license": "Public Metadata (CC0 / provider terms)",
        "endpoint": "https://api.crossref.org/works",
        "adapter": "terramind.online_research",
        "use_for": "Provenance-linked DOI discovery and dataset citation indexing",
        "commercial_ok": True,
    },
    {
        "id": "pubmed-central-oa",
        "domain": "Biomedical & Life Sciences Full Text",
        "license": "CC-BY / CC0 (Open Access Subset only)",
        "endpoint": "https://ftp.ncbi.nlm.nih.gov/pub/pmc/oa_bulk/",
        "adapter": "external-bulk-archive",
        "use_for": "Full-text scientific reasoning, experimental methodology extraction, hypothesis grounding",
        "commercial_ok": True,
    },
    {
        "id": "arxiv-open-license-subset",
        "domain": "Physics, Math, CS, Quantitative Biology",
        "license": "CC-BY / CC0 (filter strictly by per-paper license)",
        "endpoint": "https://info.arxiv.org/help/bulk_data/index.html",
        "adapter": "external-bulk-archive",
        "use_for": "Mathematical derivations, physics equations, theorem-proof alignment",
        "commercial_ok": True,
    },
    {
        "id": "lean4-mathlib",
        "domain": "Formal Mathematics & Proof Verification",
        "license": "Apache-2.0",
        "endpoint": "https://github.com/leanprover-community/mathlib4",
        "adapter": "external-git-repo",
        "use_for": "RLVR theorem proving, formal proof synthesis, anti-tautology verification",
        "commercial_ok": True,
    },
]


def _iter_manifests(vault: Vault):
    mdir = vault.root / "manifests"
    if not mdir.exists():
        return
    for path in sorted(mdir.rglob("*")):
        if not path.is_file():
            continue
        address = path.parent.name + path.name
        try:
            manifest = vault.manifest(address)
        except Exception:
            continue
        yield address, manifest


def _sft_record(user_prompt: str, assistant_response: str, meta: dict) -> dict:
    return {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
            {"role": "assistant", "content": assistant_response},
        ],
        "metadata": meta,
    }


def _rlvr_record(
    prompt: str,
    domain: str,
    lane: str,
    expected_verdict: str,
    ground_truth: dict,
    vault_ref: str,
    schema: str,
) -> dict:
    return {
        "prompt": prompt,
        "domain": domain,
        "lane": lane,
        "expected_verdict": expected_verdict,
        "ground_truth": ground_truth,
        "verifier": "terramind.vault.replay",
        "vault_ref": vault_ref,
        "schema": schema,
    }


def extract_examples(vault: Vault, fmt: str = "sft") -> tuple[list[dict], dict]:
    """Extract verified SFT or RLVR training examples from a local TerraMind Vault."""
    if fmt not in ("sft", "rlvr"):
        raise ValueError("Format must be 'sft' or 'rlvr'")

    records: list[dict] = []
    counts: Counter[str] = Counter()

    for addr, m in _iter_manifests(vault):
        schema = m.get("schema", "")

        if schema == "terramind.world-report.v1":
            model = m.get("model", "unknown")
            lane = m.get("lane", "SIMULATION")
            verdict = m.get("verdict", "UNKNOWN")
            scope = m.get("scope", "")
            checks = m.get("checks", {})
            metrics = m.get("metrics", {})
            user_q = (
                f"Evaluate the scientific claim in model `{model}` (evidence lane: `{lane}`). "
                f"Scope: {scope}\n"
                f"Observed verification checks: {json.dumps(checks, sort_keys=True)}\n"
                f"What is the evidence-gated verdict and why?"
            )
            assistant_a = (
                f"Verdict: `{verdict}` (lane: `{lane}`).\n"
                f"Metrics: {json.dumps(metrics, sort_keys=True)}\n"
                f"Scope boundary: {scope}"
            )
            if fmt == "sft":
                records.append(
                    _sft_record(
                        user_q,
                        assistant_a,
                        {
                            "vault_ref": addr,
                            "schema": schema,
                            "model": model,
                            "lane": lane,
                            "verdict": verdict,
                            "license": "Apache-2.0 (TerraMind generated)",
                        },
                    )
                )
            else:
                records.append(
                    _rlvr_record(
                        user_q,
                        model,
                        lane,
                        verdict,
                        {"checks": checks, "metrics": metrics},
                        addr,
                        schema,
                    )
                )
            counts["world_report"] += 1

        elif schema == "terramind.world-evolution-outcome.v1":
            decision = m.get("decision", "UNKNOWN")
            results = m.get("results", [])
            user_q = (
                f"Review these {len(results)} speculative candidate revisions generated from a "
                f"contradicted claim under TerraMind's Anti-Tautology Gate:\n"
                f"{json.dumps(results[:5], sort_keys=True)}\n"
                f"Determine the evolution decision and whether any revision passes."
            )
            assistant_a = (
                f"Decision: `{decision}`.\n"
                f"Selected revision: `{m.get('selected')}`.\n"
                f"Evaluated {len(results)} candidates; rejected revisions remain archived."
            )
            if fmt == "sft":
                records.append(
                    _sft_record(
                        user_q,
                        assistant_a,
                        {
                            "vault_ref": addr,
                            "schema": schema,
                            "lane": "WORLD_EVOLUTION",
                            "verdict": decision,
                            "license": "Apache-2.0 (TerraMind generated)",
                        },
                    )
                )
            else:
                records.append(
                    _rlvr_record(
                        user_q,
                        "world_evolution",
                        "WORLD_EVOLUTION",
                        decision,
                        {"selected": m.get("selected"), "candidate_count": len(results)},
                        addr,
                        schema,
                    )
                )
            counts["world_evolution"] += 1

        elif schema in ("terramind.bio-discovery.v1", "terramind.bio-discovery.v2"):
            target = m.get("target")
            selected = m.get("selected")
            outcome = m.get("outcome")
            base_mae = m.get("baseline_mae")
            hold_mae = m.get("holdout_mae")
            user_q = (
                f"Given a frozen empirical biology holdout split for target `{target}` "
                f"(fit={len(m.get('fit_indices', []))}, holdout={len(m.get('holdout_indices', []))}), "
                f"compare the candidate trait hypotheses against the constant baseline."
            )
            assistant_a = (
                f"Outcome: `{outcome}`.\n"
                f"Selected predictor: `{selected}`.\n"
                f"Baseline MAE: `{base_mae}` vs. Holdout MAE: `{hold_mae}` (exact rational arithmetic). "
                f"This is a follow-up candidate requiring independent replication."
            )
            if fmt == "sft":
                records.append(
                    _sft_record(
                        user_q,
                        assistant_a,
                        {
                            "vault_ref": addr,
                            "schema": schema,
                            "lane": "EMPIRICAL_BIOLOGY",
                            "verdict": outcome,
                            "license": "Public benchmark dataset + Apache-2.0 report",
                        },
                    )
                )
            else:
                records.append(
                    _rlvr_record(
                        user_q,
                        f"biology.{target}",
                        "EMPIRICAL_BIOLOGY",
                        str(outcome),
                        {
                            "selected": selected,
                            "baseline_mae": base_mae,
                            "holdout_mae": hold_mae,
                        },
                        addr,
                        schema,
                    )
                )
            counts["bio_discovery"] += 1

        elif schema == "terramind.live-empirical-report.v1":
            # Verify the report against archived source bytes before deriving
            # labels. Integrity of the manifest hash alone is not enough.
            live_empirical.replay(vault, addr)
            stream = m.get("stream")
            if stream == "noaa_coops_water_level" and m["algorithm"] == live_empirical.ALGORITHM:
                # Do not teach from the historical provisional-data fallback.
                if not m["summary"]["verified_usable"]:
                    continue
            license_text = (
                "NOAA NDBC source terms require review; Apache-2.0 report"
                if stream == "noaa_ndbc_temperature"
                else "Source-specific terms require review; Apache-2.0 report"
            )
            outcome = m.get("outcome")
            summary = m.get("summary", {})
            analysis = m.get("analysis", {})
            user_q = (
                f"Analyze the archived live empirical observation stream `{stream}`.\n"
                f"Summary: {json.dumps(summary, sort_keys=True)}\n"
                f"Report anomaly screening counts, holdout Challenger baseline comparison, "
                f"and proper scientific scope."
            )
            assistant_a = (
                f"Outcome: `{outcome}`.\n"
                f"Evaluated observations: `{analysis.get('evaluated')}`, "
                f"anomaly candidates: `{analysis.get('anomaly_count')}`, "
                f"holdout points: `{analysis.get('holdout_points')}`.\n"
                f"Challenger MAE — rolling_median=`{analysis.get('rolling_median_mae')}` vs. "
                f"persistence=`{analysis.get('persistence_mae')}` "
                f"(winner: `{analysis.get('challenger_winner')}`).\n"
                f"Scope: {m.get('scope')}"
            )
            if fmt == "sft":
                records.append(
                    _sft_record(
                        user_q,
                        assistant_a,
                        {
                            "vault_ref": addr,
                            "schema": schema,
                            "stream": stream,
                            "lane": "LIVE_EMPIRICAL",
                            "verdict": outcome,
                            "license": license_text,
                        },
                    )
                )
            else:
                records.append(
                    _rlvr_record(
                        user_q,
                        str(stream),
                        "LIVE_EMPIRICAL",
                        str(outcome),
                        {
                            "source_terms": license_text,
                            "anomaly_count": analysis.get("anomaly_count"),
                            "challenger_winner": analysis.get("challenger_winner"),
                            "rolling_median_mae": analysis.get("rolling_median_mae"),
                            "persistence_mae": analysis.get("persistence_mae"),
                        },
                        addr,
                        schema,
                    )
                )
            counts["live_empirical"] += 1

        elif schema == "terramind.online-research-step.v1" and m.get("outcome") == "COMPLETED":
            recs = m.get("records") or []
            if not recs:
                continue
            if fmt == "sft":
                dois = [f"{r['doi']} ({r.get('year')}): {r.get('title')}" for r in recs]
                user_q = (
                    f"Summarize the verified bibliographic metadata leads archived in "
                    f"TerraMind online research step `{addr[:12]}`."
                )
                assistant_a = (
                    "Archived metadata leads (not scientific confirmations):\n"
                    + "\n".join(f"- {line}" for line in dois)
                )
                records.append(
                    _sft_record(
                        user_q,
                        assistant_a,
                        {
                            "vault_ref": addr,
                            "schema": schema,
                            "lane": "LITERATURE_METADATA",
                            "verdict": "COMPLETED",
                            "license": "Public metadata (Crossref/DataCite)",
                        },
                    )
                )
                counts["literature_metadata"] += 1

    return records, dict(sorted(counts.items()))


def export_jsonl(vaults: list[Vault], output: Path, fmt: str = "sft") -> dict:
    """Export combined SFT or RLVR JSONL dataset from one or more Vaults."""
    output.parent.mkdir(parents=True, exist_ok=True)
    all_records: list[dict] = []
    totals: Counter[str] = Counter()
    seen_refs: set[str] = set()

    for vault in vaults:
        recs, counts = extract_examples(vault, fmt=fmt)
        for rec in recs:
            ref = rec["metadata"]["vault_ref"] if fmt == "sft" else rec["vault_ref"]
            if ref in seen_refs:
                continue
            seen_refs.add(ref)
            all_records.append(rec)
        for k, v in counts.items():
            totals[k] += v

    with output.open("w", encoding="utf-8") as fh:
        for rec in all_records:
            fh.write(json.dumps(rec, sort_keys=True, ensure_ascii=False) + "\n")

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "format": fmt,
        "output": str(output),
        "total_records": len(all_records),
        "by_category": dict(sorted(totals.items())),
        "vaults": [str(v.root) for v in vaults],
    }


def ingest_live_bundle(vault: Vault, timeout: int = 20) -> dict:
    """Acquire and analyze all live empirical streams into a Vault for training export."""
    vault.root.mkdir(mode=0o700, parents=True, exist_ok=True)
    results = {}
    for stream in live_empirical.STREAMS:
        try:
            ds_ref = live_empirical.acquire(vault, stream, timeout=timeout)
            rep_ref = live_empirical.analyze(vault, stream, ds_ref)
            live_empirical.replay(vault, rep_ref)
            results[stream] = {"state": "COMPLETE", "dataset": ds_ref, "report": rep_ref}
        except Exception as exc:
            results[stream] = {"state": "FAILED", "error": str(exc)}
    return results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="TerraMind training data exporter (SFT/RLVR JSONL), live ingestion, and open-science catalog"
    )
    parser.add_argument("--vault", type=Path, action="append", help="Vault path(s) to export from")
    parser.add_argument("--format", choices=("sft", "rlvr"), default="sft")
    parser.add_argument("--output", type=Path, help="Output JSONL file path")
    parser.add_argument(
        "--ingest-live",
        action="store_true",
        help="Fetch and analyze live USGS, NOAA CO-OPS, and GBIF streams into the first --vault",
    )
    parser.add_argument(
        "--catalog",
        action="store_true",
        help="Print the curated open-license scientific dataset catalog as JSON",
    )
    args = parser.parse_args(argv)

    if args.catalog:
        print(json.dumps(OPEN_SCIENCE_CATALOG, indent=2))
        return 0

    if not args.vault:
        parser.error("Provide at least one --vault path (or use --catalog)")

    vaults = [Vault(p) for p in args.vault]
    if args.ingest_live:
        ingested = ingest_live_bundle(vaults[0])
        print(json.dumps({"ingested": ingested}, indent=2))

    if args.output:
        summary = export_jsonl(vaults, args.output, fmt=args.format)
        print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
