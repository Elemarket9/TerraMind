# TerraMind algorithm inventory and evidence gates

Algorithms are introduced only when wired into an observable workflow. The full
research roadmap is approximately 30–40 core methods, not a hard-coded target
or a claim that they already exist. Infrastructure primitives are distinguished
from scientific learning methods.

## Working foundation algorithms

| Method | Real implementation and entry point |
| --- | --- |
| Content addressing and duplicate suppression (SHA-256) | Native Harvester / Python Vault |
| Durable request idempotency and crash reconciliation | `queue-add`, `queue-run` |
| Bounded round-robin host scheduling | Native multi-transfer batch via `queue-run` |
| Source throttling circuit for the current batch | Native batch scheduling, HTTP 429/503 |
| Version-validated byte-range restart and prefix checks | Native resume through durable jobs |
| Provider cursor pagination, stable-ID deduplication and revision consistency | `discover`, `replay-catalog` |
| Exact unit normalization and calendar/missingness checks | `fetch-ghcn-native`, snapshot replay |
| Past-only rolling median and median absolute deviation | `analyze`, `replay-analysis` |
| Bounded S3 catalog prefix and continuation-token traversal | `discover-goes`, `replay-catalog` |
| Packed radiance calibration, native quality mask and grid identity | `decode-goes`, `replay-raster` |
| Past-only per-pixel robust temporal baseline | `analyze-raster`, `replay-raster-analysis` |
| Four-neighbor connected components and group geometry | Native raster analysis |
| Prior-year seasonal analog median/MAD with leap alignment | `analyze-temporal` |
| Multiscale disjoint-window residual median shifts | `analyze-temporal` |
| Exact calendar-date join, tie-aware Spearman and chronological holdout support | `associate-temporal`, `replay-temporal` |
| GLM native flash quality, interval and centroid decoding | `decode-glm` |
| Geostationary forward projection and bounded native-cell context join | `join-scene`, `replay-lightning` |
| Solar optical and radio daily source quality selection | `decode-solar`, `replay-solar` |
| Fixed hypothesis protocol, independent source replay and common support | `register-challenge`, `challenge` |
| Consecutive-day differencing, fixed shifted-date controls, yearly consistency and evidence verdict | `challenge`, `replay-challenge` |
| Native Kepler FITS source integrity and quality-aware photometry | `decode-kepler` |
| Coarse-to-fine box least squares with distinct peak search | `discover-dimming`, `replay-dimming` |
| Frozen ephemeris holdout, local robust depth, phase controls, coverage and odd/even check | `challenge-dimming` |
| Lomb–Scargle frequency proposals, harmonic regression and bounded model grammar | `dream-propose`, `replay-dream` |
| Chronological model selection, prefix-only nuisance calibration and frozen-model counterevidence | `dream-challenge`, `replay-dream-challenge` |
| Direct ridge forecasting and persistence/median/seasonal comparison | `oracle-fit` |
| Disjoint model selection, residual quantile and rolling resolved-error calibration | `oracle-evaluate` |
| Immutable prospective forecast issuance, interval score and later resolution | `oracle-issue`, `oracle-resolve`, `replay-oracle` |
| Symbolic tree beam search, sparse combinations and complexity-ranked coefficients | `discover-formula`, `replay-formula` |
| Frozen formula shared-support counterevidence against baselines and shifted inputs | `challenge-formula` |
| Matched evidence-gated model version comparison, rejection or research-only promotion | `evolution-retrain`, `evolution-assess`, `evolution-apply` |
| Transactional append-only local registry, spent-evidence fencing and audited rollback | `evolution-status`, `evolution-rollback` |
| Seeded wide nonlinear expression exploration, training-scored mutation and conceptual docket | `wild-dream`, `replay-wild` |
| Exhaustive cold candidate screening and frozen-shortlist later confirmation | `cold-screen`, `cold-confirm` |
| Ed25519 node identity, signed exact transitive content closure and staged peer verification | `peer-export`, `peer-import`, `peer-fetch` |
| Explicit independent local peer replay | `peer-replay` |

These have automated regression evidence; live NOAA and live metadata-catalog
evidence is summarized in PHASE1_VALIDATION.md. Live NOAA ABI radiance decoding and exploratory spatial-temporal analysis are also verified. No trained satellite model, forecast
accuracy, new scientific law or distributed training is claimed.

## Subsequent algorithms (research roadmap, not implemented stubs)

- **BARSACK**: cross-platform footprint and per-pixel time alignment, calibrated change-point
  inference, irregular time-series alignment, spatial neighborhood consistency,
  calibrated missing-data and sensor-quality analysis.
- **GENESIS**: contrastive/self-supervised representation learning, clustering,
  lagged dependency, broader spectral analysis, physically constrained symbolic regression,
  graph-based hypothesis candidate generation, multiple-comparison controls,
  independent external replication, multiplicity correction and causal alternatives.
- **ORACLE**: validated multi-source probabilistic forecasting, independent geographic
  and prospective evaluation, calibrated safety-warning thresholds and drift monitoring.
- **EVOLUTION**: advanced drift detection, prospective version selection, incremental and distributed training, content and
  provenance verification across independently run nodes. Each new method must
  outperform a relevant baseline or explain why it is needed.

Keep the raw lawful observations and rejected hypotheses in the Vault.
Never interpret an anomaly candidate as an established explanation or a public
safety warning without independent validation. No predetermined finish dates.

## Invention research

- `dream.telemetry-policy-grid.v1`: frozen, seeded compositional search over 80 typed system policies.
- `challenger.telemetry-replay.v1`: causal selective relay evaluation, exact comparison with 314 fixed baselines, frozen holdouts and archived negative controls.
- `challenger.legacy-research-adapter.v1`: replay and preserve existing symbolic and astronomical conclusions.
- Unsupported typed proposals remain inconclusive. See [implementation and real evidence](INVENTION_IMPLEMENTATION.md).

- `dream.rainwater-reserve-grid.v1`: 108 typed causal nonpotable water allocation controllers with frozen model assumptions.
- `challenger.rainwater-conservation.v1`: exact integer mass/demand balances, 77 comparators, three sensitivity conditions, disjoint holdouts and replayable daily traces. See [water systems research](WATER_SYSTEMS.md).

## DREAM WORLDS

- `dream.harmonic-world-sweep.v1`: deterministic reference and six counterfactual parameter worlds.
- `challenger.oscillator-refinement.v1`: three Verlet resolutions, independent RK4, analytic trajectory and energy-conservation checks. See [Physics laboratory](PHYSICS_WORLDS.md).

- `dream.earth-energy-world-sweep.v1`: reference energy-balance world and eight declared forcing/feedback/capacity interventions.
- `challenger.earth-energy-refinement.v1`: analytic relaxation, implicit trapezoid, independent RK4, integrated-flux conservation and scoped reference differences. See [Counterfactual Earth](EARTH_WORLDS.md).

- `dream.polynomial-conjecture-sweep.v1`: typed seeded algebraic conjectures and preserved mutations.
- `challenger.exact-polynomial-proof.v1`: exact rational counterexamples, independent sparse polynomial normalization and degree-complete grid proof certificates. See [Mathematical Universe](MATH_WORLDS.md).

- `evolution.world-revisions.v1`: evidence-driven numerical/proof refinement, exact conjecture repair, and bounded sequential model transfer.
- `oracle.local-model-sensitivity.v1`: immutable, model-only prediction issuance and interval/persistence comparison. See [World Evolution](WORLD_EVOLUTION.md).

- Virtual-to-Real transfer: immutable dossier and scoped reviewer attestations, SQLite head fencing, calibration-only effective-oscillator revision; [first handoff implementation](VIRTUAL_TO_REAL_IMPLEMENTATION.md).

- `evolution.world-revisions.v2`: versioned formal-repair usefulness gate, structural tautology/provenance checks and independent algebraic rule generation. See [Anti-Tautology Gate](ANTI_TAUTOLOGY.md).
