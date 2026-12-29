# Training Data & Open-Science Corpora

TerraMind's content-addressed Vault can export verified, provenance-linked
training datasets for **Supervised Fine-Tuning (SFT)** and **Reinforcement
Learning with Verifiable Rewards (RLVR)**, while preserving exact SHA-256
addresses, evidence lanes, refutations, and license terms.

## 1. Export SFT & RLVR JSONL from TerraMind Vaults

```bash
# Supervised Fine-Tuning (chat messages + metadata/provenance)
python3 -m terramind.training_data \
  --vault ~/.terramind-research \
  --format sft \
  --output ./training_data/sft.jsonl

# RLVR (verifiable prompts + ground truth + deterministic replay verifier)
python3 -m terramind.training_data \
  --vault ~/.terramind-research \
  --format rlvr \
  --output ./training_data/rlvr.jsonl
```

You can pass `--vault` multiple times to merge and deduplicate examples across
multiple Vaults (e.g. autonomous service runs + universe dream evolution runs).

### What gets exported
- **Formal Proofs & Refutations (`terramind.world-report.v1`):** Includes both
  `FORMALLY_ESTABLISHED` and `CONTRADICTED_IN_SCOPE` examples so models learn
  scientific falsification rather than sycophancy.
- **World Evolution & Anti-Tautology (`terramind.world-evolution-outcome.v1`):**
  Structural rewrites vs. rejected candidates.
- **Observational Biology Holdouts (`terramind.bio-discovery.v1`/`v2`):**
  Frozen train/holdout splits and exact rational MAE vs. baseline.
- **Live Real-World Empirical Streams (`terramind.live-empirical-report.v1`):**
  USGS earthquakes, NOAA CO-OPS coastal water levels, and GBIF biodiversity
  Challenger anomaly reports.
- **Public Literature Metadata (`terramind.online-research-step.v1`):**
  Verified Crossref/DataCite DOI leads (SFT only).

## 2. Ingest Fresh Live Empirical Data Before Exporting

```bash
python3 -m terramind.training_data \
  --vault ~/.terramind-live \
  --ingest-live \
  --format rlvr \
  --output ./training_data/live_rlvr.jsonl
```

## 3. Curated Open-License Scientific Dataset Catalog

To print the built-in registry of lawful, open-license scientific datasets
(USGS, NOAA, NASA Exoplanets, GBIF, OpenAlex, Crossref/DataCite, PubMed Central
OA, arXiv open-license subset, and Lean4/Mathlib):

```bash
python3 -m terramind.training_data --catalog
```

Always preserve per-dataset license terms and never mix unverified metadata
with empirical confirmations.
