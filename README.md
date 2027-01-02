# TerraMind — Genesis

**Optional Gemini Research Studio:** turn a public natural-language observation question into a reviewed, frozen native research plan. Gemini proposes; existing TerraMind validators acquire and independently replay the evidence. An optional second Gemini call reviews the verified evidence with cited facts and advisory follow-up suggestions. [Run the local prototype](docs/GEMINI_RESEARCH.md).

**An open-source intelligence for the unknown.**

TerraMind is an independent scientific discovery project. Its mission is to learn from observations, detect overlooked patterns, formulate falsifiable hypotheses, explore inventions across scientific and engineering domains, and issue evidence-based predictions and warnings. Anyone can challenge its conclusions. Neither human authority nor machine confidence substitutes for evidence.

> No theory is beyond questioning. No discovery is exempt from verification.

## Experimental public alpha 2

TerraMind is Apache-2.0 research software. Install the core from this checkout
with Python 3.10+ using `python -m pip install .`, or start the autonomous
Linux research service with `docker compose up -d`. See
[deployment](docs/AUTONOMOUS_SERVICE.md), [release instructions](docs/RELEASE.md)
and the [changelog](CHANGELOG.md). See the [code-reading guide](docs/CODE_MAP.md) for the source architecture. The alpha can generate and test candidates;
it does not establish novel discoveries without independent validation.

## Research principles

- **BARSACK:** Begin with observations rather than textbook conclusions. Preserve provenance, timestamps, calibration, units, missingness, uncertainty, and unusual readings. Raw observations are not automatically accurate.
- **GENESIS:** Learn structure through self-supervised and unsupervised models. Develop testable candidate explanations without assuming conventional theories are correct.
- **UNLEARN:** Test both existing and new hypotheses against independent observations, strong baselines, negative controls, and alternative explanations. Revise beliefs when evidence warrants it.
- **DREAM:** Explore candidate relationships offline and distinguish speculative hypotheses from observed evidence.
- **VAULT:** Keep lawful, reproducible records of data, anomalous observations, experiments, rejected hypotheses, and model versions for reanalysis.
- **CHALLENGER:** Invite independent reproduction and adversarial scientific review. Evaluate on unseen periods and regions, control for multiple comparisons, and publish failures as well as successes.
- **ORACLE:** Record probabilistic forecasts before the outcome; track calibration, lead time, false alarms, and missed events.

The [Universal Discovery Reach contract](docs/DISCOVERY_REACH.md) defines how BARSACK explores across disciplines, discovers missing research coverage and submits new questions to independent CHALLENGER checks. No fixed list of disciplines is the ceiling.

## Evidence-gated roadmap

| Phase | Mission | Evidence required to advance |
| --- | --- | --- |
| 1 — Barsack Foundation | Raw observations, reproducible ingestion and provenance, anomaly memory. | Independently reproducible data pipeline; quality checks, data rights and deterministic test suite pass. |
| 2 — Genesis Discovery | Hypothesis discovery, isolated research sandbox, Dream and Vault. | A genuinely novel, independently replicated discovery that improves on established baselines; a candidate law requires rigorous scientific validation. |
| 3 — Evolution Engine | Continuous learning, community experiments and model evolution. | Independent evaluation, reproducible versioned updates, rollback and safe isolated experiments. |
| 4 — Human Problems | Investigate unresolved scientific and environmental challenges, including potential health and plant research. | Domain-specific evidence, independently validated results, and appropriate ethical and clinical review before health claims or recommendations. |
| 5 — Beyond Earth | Study space observations and explore hypotheses concerning Mars, exoplanets and other astronomical systems. | Reproducible predictions and validation with independent observations. |

**No deadlines. A phase ends when TerraMind proves it is ready.**

## First implementation target

Build a small, reproducible Earth-observation pipeline and flood-discovery benchmark using public or authorized Earth observations from configurable regions worldwide. Start with immutable observation manifests, quality checks, chronological and geographic holdouts, baseline forecasts, anomaly detection, and a prediction registry. Use CPU-friendly methods before scaling to GPU-intensive training.

Candidate public sources: [NASA Earthdata](https://search.earthdata.nasa.gov/) and [USGS Earthquake Catalog](https://earthquake.usgs.gov/data/catalog/). Preserve dataset license terms; do not redistribute restricted data.

## Research autonomy and accountability

TerraMind is free to investigate scientific hypotheses and challenge its own conclusions. External actions, access permissions and deployments remain governed. Defensive cybersecurity research is limited to owned or explicitly authorized systems, with isolated testing and coordinated vulnerability disclosure. Public-safety concerns are assessed against verified, lawfully obtained evidence for qualified human review and lawful reporting; no mass surveillance or automated accusations. Do not publish personal data, credentials or undisclosed vulnerabilities.

## Getting started

The initial Phase 1 pipeline uses an independently operated local Vault and a worldwide NOAA GHCN-Daily adapter. See [the Phase 1 guide](docs/PHASE1.md) for commands, reproducibility checks and remaining evidence gates. The [C++ Harvester](docs/HARVESTER.md) streams native inputs into the same Vault; Python then derives validated observation snapshots. Durable parallel jobs, verified resume, bounded NASA/CDSE catalog discovery, and the first reproducible past-only anomaly baseline are implemented. [Native satellite decoding and spatial-temporal pattern memory](docs/SATELLITE.md) use real public NOAA ABI Level 1b radiance. [Seasonal and multiscale temporal learning](docs/TEMPORAL.md) adds prior-year analogs, disjoint-window change scores and held-out date-matched station associations. [Native GLM lightning and ABI scene context](docs/LIGHTNING.md) connect two observation modalities with explicit temporal and spatial limitations. [CHALLENGER](docs/CHALLENGER.md) independently replays source data, evaluates fixed chronological, differencing and time-shift controls, and publishes supporting and conflicting evidence. Its first beyond-Earth benchmark uses real optical and radio observations of the Sun. [GENESIS](docs/GENESIS.md) learns repeating dimming hypotheses from native Kepler light curves and tests frozen candidates on later observation quarters. [DREAM](docs/DREAM.md) automatically compares competing constant, trend, harmonic and dimming models and challenges the frozen selection on later data, including an active galaxy benchmark. [ORACLE](docs/ORACLE.md) freezes daily forecasts, compares baselines and uncertainty, retains calibration failures, and scores prospective predictions against later observed outcomes. [Symbolic GENESIS](docs/SYMBOLIC.md) constructs its own empirical equations through bounded expression-tree search, fits coefficients, archives alternative models and challenges the frozen formula on separate dates. [EVOLUTION](docs/EVOLUTION.md) retrains versioned models, compares shared later forecast evidence and records local research promotions, rejections and rollback without modifying executable code. [Wide DREAM and cold CHALLENGER](docs/WIDE_DREAM.md) separate broad speculative hypothesis generation from strict screening and later confirmation, including the option of zero survivors. [Decentralized peer evidence exchange](docs/PEERS.md) lets independent nodes sign selected evidence, verify exact content dependencies, and replay research after the originating peer goes offline.

## Invention research direction

The [Invention Engine specification](docs/INVENTION_ENGINE.md) expands the research contract beyond equations to materials, devices, theories, systems and algorithms, on Earth and beyond. The [first executable milestone](docs/INVENTION_IMPLEMENTATION.md) now archives typed invention proposals, evaluates telemetry system designs using real observations and strong baselines, and replays existing formula/theory assessments. [Conservation-gated rainwater systems](docs/WATER_SYSTEMS.md) add a physical resource-allocation model, sensitivity tests and measured rainfall from multiple regions. Other domain validators remain unimplemented; no novel invention is claimed.

## Dream Worlds research direction

The [DREAM WORLDS specification](docs/DREAM_WORLDS.md) defines counterfactual physical and Earth-model laboratories, mathematical proof checks, and separate empirical, simulation and first-principles evidence lanes. The [first executable physics laboratory](docs/PHYSICS_WORLDS.md) now supports immutable counterfactual worlds, independent numerical/analytic checks and scoped simulation verdicts. The [Counterfactual Earth laboratory](docs/EARTH_WORLDS.md) adds a controlled energy-balance model and explicit reference-world differences. The [Mathematical Universe](docs/MATH_WORLDS.md) establishes or refutes typed rational polynomial identities by exact arithmetic with an independent proof check. [World Evolution](docs/WORLD_EVOLUTION.md) now generates revisions from failed claims, freezes model-relative transfer predictions and selects proven or simulation-supported improvements only within their own evidence lane. The [Anti-Tautology Gate](docs/ANTI_TAUTOLOGY.md) distinguishes exact formal truth from useful independently derived repairs and retains rejected residual-addback attempts. No new physical law, novel theorem or climate forecast is claimed.

## Virtual-to-Real research transfer

The [Virtual-to-Real dossier contract](docs/VIRTUAL_TO_REAL.md) defines human-reviewed candidate transfer, explicit unproven warnings, independent measured evidence and Virtual → Real → Virtual feedback. The [first executable handoff](docs/VIRTUAL_TO_REAL_IMPLEMENTATION.md) adds locally pinned human roles, signed evidence transitions and scoped model feedback. No autonomous physical experiment is authorized.

## Computer Science research direction

The [CS Lab specification](docs/CS_LAB.md) begins with 2-SAT certificates, a precisely restricted black-box lower bound, and evolved exact SAT heuristics. Consequential discoveries require a defensive impact and countermeasures companion. CS-01 is implemented: see [exact 2-SAT evidence and proof scope](docs/CS_01_TWO_SAT.md). The other targets remain proposed benchmarks, not a solution of P versus NP.

The [Virtual Bio Lab specification](docs/BIO_LAB.md) maps a protective, reviewed path for aggregate health surveillance, benign therapeutic research calibration, settler health modeling, **plant intelligence and agriculture**, and **ecosystems and biodiversity**. The [Plant Medicine Lab](docs/PLANT_MEDICINE_LAB.md) separately defines evidence grading for established plant-derived medicines, inert therapeutic selectivity calibration and protective review. The [Plant Water Systems lab](docs/PLANT_WATER_SYSTEMS.md) implements a bounded resource-controller design search on observed rainfall, with hypothetical plant response and conservation checks. The [Virtual Plant Worlds lab](docs/VIRTUAL_PLANT_WORLDS.md) separately tests control-system possibilities wholly inside nine hypothetical environments, without Earth observations. The other scopes remain proposals, not implemented clinical or biological discovery capabilities.

## Cross-domain research

The [EAGLE EYE weak-signal engine](docs/EAGLE_EYE.md) integrates faint readings
over multiple time scales, independently challenges fixed and past-only adaptive
baselines, freezes cross-source lag candidates before later validation, accounts
for blind spots and archives research questions for independent verification.
It runs against existing NOAA coastal acquisitions and supports archived
weather, solar and native Kepler photometry. No novel scientific discovery is claimed.
Later-observation CHALLENGER plans freeze the question, direction and interval,
reject recycled or overlapping measurements, and preserve both confirming and
conflicting results. The existing coastal research service retains a durable
bounded follow-up queue and never silently changes a missed window.


The [autonomous research service](docs/AUTONOMOUS_SERVICE.md) begins research at startup, resumes durable plans after restarts, regulates public-source acquisition and pauses at a configurable disk threshold. Deploy with `docker compose up -d --build` or the supplied systemd unit.

The [discovery extensions](docs/DISCOVERY_EXTENSIONS.md) add training-only comparison of biological trait hypotheses and target-specific NASA KOI catalogue screening for previously challenged periodic dimming. The evidence gate never labels an unmatched signal a confirmed new planet.

The [functional empirical biology lab](docs/FUNCTIONAL_BIO_LAB.md) retrieves real plant and wildlife measurements, audits missingness, freezes train/holdout plans, fits exact statistical models, challenges them against a baseline and replays every source and result offline.

The [biology engines](docs/BIOLOGY_ENGINES.md) add nine independently checked cell, genetics, microbiome-composition, biochemistry, systems, astrobiology, biodiversity, development and neutral evolutionary models. All participate in online discovery and local research cycles. A separate GBIF aggregate adapter archives and replays actual indexed biodiversity record counts; it does not infer abundance or medical efficacy.

The [research cycle coordinator](docs/RESEARCH_CYCLE.md) runs independent internet discovery and local Challenger campaigns under one durable plan, with a DOI candidate catalogue and separate evidence lanes. Resume across interruptions and replay both lanes offline.

The [online research runner](docs/ONLINE_RESEARCH.md) independently queries public scientific publication and dataset metadata for every registered world, checkpoints bounded research plans, archives raw responses and replays evidence offline. Actual NOAA coastal observation retrieval is supported with a selected station and date window. Metadata discovery is not scientific confirmation.

The [dedicated universe engines](docs/DEDICATED_UNIVERSE_ENGINES.md) implement typed general-relativity, quantum, cosmology and abstract marine ecosystem studies with independently checkable results.

The [universe laboratories](docs/UNIVERSE_WORLDS.md) add conservative ocean mixing, inertial spacetime clocks, finite statistical matter and replayable actual NOAA coastal observations.

The [research portfolio engine](docs/RESEARCH_PORTFOLIOS.md) freezes a multi-laboratory research plan, checkpoints every completed campaign, and replays the scoped results. A new natural-orbit space model compares numerical trajectories with the analytic Kepler solution.

The [Mineral & Materials Lab](docs/MINERAL_MATERIALS_LAB.md) adds a broad geological research reach register, established medical-use context and a virtual protective-material design engine with mass-balance and release checks. No clinical efficacy or material validation is claimed.

The [Regeneration & Ocean Lab](docs/REGENERATION_AND_OCEAN_LAB.md) adds an independently checked virtual repair-system analogy and provenance-bound NOAA marine surface temperature observations. The two evidence lanes are deliberately separate; neither establishes a regenerative treatment.

## Local-first operation

For unpublished local experiments, use the [private offline research profile](docs/PRIVATE_RESEARCH.md). It maintains a separate local Vault, blocks external acquisition and sharing in that profile, and preserves independent scientific replay.

Every node runs independently on an ordinary PC without a required cloud provider, account, or centralized server. The content-addressed Vault lives on the operator's filesystem. Future peer sharing must preserve provenance and permit independent verification; a single central brain is not required. Hosting demonstrations is optional.

## Open source and contribution

This is a public research project, currently at the **Phase 1 foundation/development** stage, not a trained model or operational warning system. Research code, reproducible experiments, evaluation results and openly licensed artifacts are intended to be available to the community. Contributions should include evidence, tests, clear limitations and replication instructions. Disagreements are welcome when testable and evidence-based.

Licensed under the [Apache License 2.0](LICENSE).

### Autonomous EAGLE EYE sky survey

Run the bounded, restartable Kepler/TESS archive worker using [the sky-survey deployment guide](docs/SKY_WATCH.md).


### Continuous DREAM (BARSACK research loop)

The [continuous DREAM service](docs/CONTINUOUS_DREAM.md) independently explores
the registered scientific laboratories while acquisition runs separately.
Completed Challenger verdicts seed new, immutable revisions and contrast
experiments; duplicate hypotheses do not count as progress. Each isolated
laboratory has its own durable frontier, replayable evidence and budget.


### Measured environmental factorial lab

The [measured factorial evidence lab](docs/FACTORIAL_EVIDENCE.md) freezes
DREAM hypotheses from a published plant reference experiment, then CHALLENGER
compares measured control, single-factor and combined arms on a disjoint
cross-population holdout. It accounts for repeated readings within each plant,
compares an additive control baseline, corrects multiple comparisons, and
retains failures. Environmental interactions are not therapeutic findings.

### Virtual Preclinical Lab

The [preclinical evidence benchmark](docs/PRECLINICAL_EVIDENCE.md) adds a separate,
replayable measurement-validation lane using an operator-authorized West African
food-composition compilation. It freezes genus-disjoint training and holdout
groups, compares a prespecified model with a training-only baseline, reports
provenance gaps and sensitivity, and **cannot promote virtual lab results into
biological or clinical validation**. Run the local benchmark with
`terramind-preclinical` or `python -m terramind.preclinical_evidence`.


The [reference cohort qualification lab](docs/VIRTUAL_PRECLINICAL_LAB.md)
adds a separately versioned, independently verified experimental lane with
paired control/marker cohorts in human-study and animal-study reference
contexts. It runs with DREAM and clearly distinguishes computational model
verification from external biological or clinical validation.


## Independent observational evidence expansion

The [observational evidence labs](docs/OBSERVATIONAL_EVIDENCE.md) independently analyze public aggregate HIV treatment-access estimates and provenance-qualified edible-leaf mineral reference records. They use frozen held-out observations, alternative baselines, independent calculation, and immutable source/report replay. They do not make biological intervention or clinical claims, and the authorized source files stay local.

### NOAA buoy evidence expansion

The [NDBC EAGLE EYE adapter](docs/EAGLE_EYE.md#noaa-ndbc-buoy-temperature-adapter)
retrieves bounded buoy archives, forms UTC-hourly temperature medians without
imputation, and checks candidates against frozen and adaptive baselines. The
autonomous empirical service screens the pilot buoy in addition to coastal,
seismic and biodiversity sources. Realtime readings and later same-buoy
measurements do not establish independent real-world discovery.

### Research coverage ledger

The [coverage ledger](docs/COVERAGE_LEDGER.md) replays selected research
receipts, separates metadata, formal checks, simulations, and empirical
observations, preserves blind spots, and generates a bounded investigation
queue. Run `python -m terramind.service --vault /path/to/vault --coverage`
to review the latest recorded service receipts.

### BARSACK knowledge and learning

See [persistent knowledge and evidence learning](docs/KNOWLEDGE.md) for local scoped evidence indexing, chronological model fitting, independent replay and gap assessment.

### Sentinel science

See [Sentinel acquisition, measurement adapters and replay](docs/SENTINEL.md).

### BARSACK reference discovery

See [gap-directed public reference discovery](docs/REFERENCE_DISCOVERY.md) for
independent evidence-source search, replayable reference pages and research
coverage gaps. Reference metadata cannot establish clinical or scientific claims.

### Automatic virtual lab verification

Every distinct persistent DREAM assessment now requires a replay-verified lab
receipt. See [automatic lab gate and reference context](docs/AUTOMATIC_LAB_GATE.md).

For an unfamiliar public health topic, `terramind-learn ... ask "malaria and its cure" --reference-vault ./reference-vault` initiates a source lookup instead of requiring a preconfigured disease name.

### Disease evidence profiles

See [malaria's source-grounded profile](docs/DISEASE_PROFILE.md) for explicit disease
research coverage, real aggregate incidence and independently replayable source receipts.
