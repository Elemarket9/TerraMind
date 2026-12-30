# Scientific-system audit and phased engineering plan

**Audited baseline:** `c4024caf86bb7e2040068228c9eb1801362a14f8` (main).
**Scope:** source-code review, not scientific certification. The baseline supports
several real, narrow analyses; a test-suite pass does not establish general
scientific competence.

## Findings

| Priority | Actual implementation | Evidence and limitation |
|---|---|---|
| P0 | Health question lookup | `health_question.py:97–132,376–416,476+` reduces a question to one NLM topic phrase. Multi-entity questions and unknown terms cannot reliably resolve independently. Other official resource links are returned as metadata. |
| P0 | BARSACK / online acquisition | `knowledge.py:44–73,683–721` and `online_research.py:42–121` use defined domain/topics. Crossref/DataCite responses are bibliography, not full papers or measured data. `research_discovery.py:77–112` searches fixed query families. |
| P0 | Question-conditioned lifecycle | `research_cycle.py:64–71,175–201` freezes separate model and retrieval lanes; they share domain labels and timestamps, not claim-specific evidence. Local experiments precede online retrieval; neither consumes results of the other. |
| P0 | Provider failure isolation | `online_research.py:611–713` stops the ordered checkpoint on long provider cooldown; later jobs from other providers can starve. |
| P0 | Scientific evidence boundaries | `lab_gate.py:25–63,210–232` explicitly records evidence as unbound. A replay is a software integrity check, not independent empirical replication. |
| P1 | DREAM | `dream.py:83–104,141–176` provides scoped fixed-grammar orbital fitting with chronological split. `dream_loop.py:325–365` generates seeded candidates in registered worlds. Neither is a general evidence-conditioned hypothesis engine. |
| P1 | CHALLENGER | `challenger.py:93–124` covers narrow time-series models. `worlds.py:329–385` invokes the registered backend and replays it: a valuable check, but not an independent scientific reviewer. |
| P1 | Virtual labs | `biology_worlds.py:19–135` uses dimensionless occupancy models; `plant_world.py:69–104` uses seeded scenarios; `preclinical_world.py:246–326` explicitly reports zero real subjects and no external species validation. These cannot substantiate real therapeutic claims. |
| P1 | Measured interaction analysis | `factorial_evidence.py:19–49,136–166,230–273` implements scoped actual plant data and factorial analysis with controls, multiple-testing correction and a same-study population holdout. It is not independent-study replication or a general laboratory. |
| P1 | EAGLE EYE | `eagle_eye.py:61–135,298–381,405–461` operates on registered measurement streams and includes chronological splits and contrasting baselines. Rankings are descriptive, not general cross-stream causal discovery. `service.py:354–369` only invokes a scoped NOAA workflow. |
| P2 | EVOLUTION | `world_evolution.py:361–487,650–730` supports limited model-specific repairs and preserves other candidates; `evolution.py:77–99,219–247` promotes scoped ORACLE forecasts against later matched data, not generic discoveries. |
| P2 | VAULT and operations | `vault.py:20–125` uses content-addressed hashing and atomic immutable writes; its nonblocking writer lock prevents naive simultaneous publishers. `service.py:377–444,510–559` exposes durable counters and heartbeats, not an integrated scientific-question console. |

The C++ Harvester remains intact. Preserve its native acquisition and hashing
interfaces, existing narrow scientific methods and existing manifest replay.

## Phase gates

1. **Question acquisition:** conservative entity candidates; independent
   allowlisted sources; raw lawful public records and receipts; spelling and
   ambiguity surfaced without guessing; report metadata, original records and
   missing data separately. Support failures and interrupted runs.
2. **Evidence-conditioned plans:** versioned typed question, entity, proposition,
   evidence and dataset interfaces. Every hypothesis must cite verified evidence
   or explicitly originate as speculative. Keep evidence and hypotheses distinct.
   No unsupported routing or arbitrary execution of retrieved content.
3. **Claim-specific challenge:** registered falsifiable claim types and compatible
   measurement adapters. Predeclare endpoints, units, controls, splitting,
   baselines, uncertainty and multiplicity. Preserve rejected and inconclusive
   results. Unsupported domains return insufficient evidence.
4. **Laboratories / evolution:** externally validated models only in their
   documented domain; evaluate combined factors with observed controls and
   independent-study replication where possible. Preserve prior hypotheses,
   revisions and causal limitations. Therapeutic work remains computational,
   non-operational and subject to qualified human scientific review.
5. **Lifecycle / operations:** typed stage receipts, cancellation, durable
   checkpoints, bounded parallel acquisition/compute with serialized Vault
   publication, per-stage progress and failure reporting. No false completion.

## Acceptance requirements

Run unfamiliar questions across domains against genuine public sources. Include
misspellings, ambiguous names, multiple entities, empty results and conflicting
records, one unavailable provider, interruption and replay. Score resolution
precision and unresolved cases separately from retrieval. Verify raw-source
provenance and content hashes. A retrieved DOI, synthetic fixture, unit-test
pass, numerical proxy or same-backend replay is not a new scientific discovery.
Consequential findings require qualified review and independent real evidence.
