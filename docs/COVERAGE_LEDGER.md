# Research coverage ledger (v1)

The ledger answers a narrower question than "what does TerraMind know?":
**which selected archived artifacts support research activity, and which gaps
remain?** It freezes a selection of content-addressed evidence, independently
replays it, and archives a reproducible coverage report and investigation queue.

## Use

Inspect the latest recorded service receipts (no scientific network calls):

```sh
python -m terramind.service --vault /path/to/vault --coverage
```

Or freeze an explicit selection of evidence, including world campaign
summaries, online progress checkpoints, empirical reports, biology reports,
EAGLE EYE and later-window reports, supported observational source manifests,
and sky survey reports:

```sh
PLAN=$(python -m terramind --vault /path/to/vault coverage-plan HASH1 HASH2)
REPORT=$(python -m terramind --vault /path/to/vault coverage-run "$PLAN")
python -m terramind --vault /path/to/vault coverage-results "$REPORT"
python -m terramind.private_node --vault /path/to/vault coverage-replay "$REPORT"
```

Use `coverage-plan --latest` instead of explicit addresses to select the
latest service cycle and the follow-up receipts exposed by service status.
This selection does not include other Vaults (for example, a separately
mounted DREAM or sky-watch Vault) or the complete history of older cycles.
Use the explicit commands in each Vault for those artifacts. An empty
selection deliberately reports no selected evidence, not zero scientific
activity globally.

## Evidence and limits

- The immutable v1 domain inventory covers the 25 existing registered model
  domains plus observational meteorology, solar physics, geophysics,
  observational biology and cross-stream research.
- Campaign summaries and online checkpoints expand to distinct leaf addresses.
  The hard maximum is 512 selected leaves, with an 8 MiB report cap. A request
  beyond the cap is rejected, never silently truncated.
- Simulation / first-principles computations, empirical observations and
  metadata leads have distinct lanes. Acquisition failures have their own
  lane. No aggregate confidence score or scientific discovery is assigned.
- Mathematical and computer-science proof coverage has a formal challenge
  gate, not a compulsory physical-measurement gate. Model-relative conclusions
  in physical or biological domains remain separate from observations.
- EAGLE EYE records missing and unassessed ticks per source, with its own
  time axis and bounds. For direct source summaries the denominator is
  the adapter-reported support: a NOAA CO-OPS request window or a reported
  archive span for other sources. Unknown outages outside that support are
  not measured. An observed absence is not an observation of absence.
- Archive provenance includes the content hash and source terms where the
  adapter has an acquisition manifest. Replay checks origin records and
  deterministic computation, not the authenticity of the external instrument.
- A report explicitly distinguishes insufficient observations, unsuccessful
  source acquisitions and missing empirical or formal challenges. Its
  investigation queue ranks known source failures and missing measurements
  before general coverage gaps. That priority is a deterministic operational
  heuristic, not estimated scientific information gain.
- A new report never overwrites an old plan or silently drops failed or
  inconsistent evidence. Unsupported roots, invalid references or replay
  mismatches fail closed. The command can be repeated after more evidence
  arrives to create a new content-addressed ledger.
- This initial ledger does not automatically issue new external queries,
  schedule experiments, claim independent scientific replication, or promote
  a scientific finding. It is a bounded, operator-triggered audit; semantic
  replay may consume significant CPU. No persistent background polling or
  shared peer export is enabled.

## Verification

The report's exact bytes are regenerated from its frozen roots on Vault
verification. Private offline replay is supported. Tests cover empty
selections, metadata/simulation separation, duplicate evidence, provider
failures, missing observations, altered scientific reports, forged ledger
outputs and an actual service checkpoint path.
