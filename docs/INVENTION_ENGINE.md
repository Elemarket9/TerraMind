# TerraMind — Invention Engine specification

**Status:** proposed implementation contract; not a claim that any of the new
domain engines already exists. Extend the existing BARSACK, DREAM, CHALLENGER,
ORACLE, EVOLUTION, VAULT and peer exchange. Preserve earlier scientific
results, including rejections. TerraMind's scope is worldwide and beyond Earth.

## 1. Purpose

Make TerraMind an invention research engine, not merely an equation finder.
Search broadly for candidate mechanisms, objects, algorithms and systems.
Distinguish imaginative generation from evidence-based assessment. Evidence,
not origin or popularity, decides how much confidence a candidate deserves.

No calendar deadline determines readiness. Each type becomes available only
when its implementation and verification pass the corresponding proof gates.

## 2. Extensible invention representation

Use typed, versioned, data-only proposal objects. Core types:
MATERIAL, DEVICE, THEORY, SYSTEM, FORMULA, ALGORITHM. An invention can combine
types. Domain tags are extensible, not a closed set: energy, environment,
agriculture, civilian space science, astronomy, habitat engineering, biology,
medicine, physics, mathematics and additional research fields.

Each proposal must include:

- content-addressed ID, schema version, parent proposal IDs, generator version,
  reproducible seed and timestamp;
- type, domains, research question, intended benefit and explicit claim;
- components, relationships, operating assumptions, units, conditions,
  measurable predictions and uncertainty;
- input evidence IDs and provenance; distinguish measured observations,
  derived quantities, computational models and speculation;
- alternative explanations and strongest established baseline;
- constraints, expected failure modes and a testable falsification criterion;
- proposed validation method, what data is still needed and reproducibility
  metadata.

Store proposals as immutable canonical Vault objects. Store challenges, forecasts,
novelty investigations and decisions as separate linked objects. Never mutate
or overwrite an issued forecast or a rejected proposal. A revision gets a new
ID with provenance to its predecessor. A human-readable inventory is an index,
not a second source of truth. Verify references and hashes. Peer exchange can
share a signed evidence closure when redistribution rights permit it.

## 3. DREAM — expansive proposal generation

Keep the existing symbolic DREAM as one generator. Introduce an extensible
interface for independent candidate generators, typed compositional search,
cross-domain analogies and mechanism graphs. Generate diverse alternatives,
including unconventional ones, rather than a thousand minor variations of the
same object. Use configurable, reproducible search budgets, restartable jobs,
deduplication, novelty/diversity scoring, and explicit provenance. Large
searches must record their attempted-candidate denominator and rejected results.

DREAM is permitted to speculate, not to fabricate observations, label imaginary
experiments as real or execute arbitrary generated programs. Generated designs
are data, not executable instructions. Absence of a benchmark or evidence is
recorded as unresolved, not converted into simulated success. Resource and
network budgets are adjustable per node; no single centralized model is
required to generate proposals.

## 4. CHALLENGER — independent, type-specific tests

Define a versioned registry of independently implemented validators. A validator
declares its supported claim, input schema, data quality requirements, units,
baseline, test method, applicable domain and evidence required to reproduce it.
Validate actual measurements and model outputs, not declarations by DREAM.
Unknown types or unavailable validators are UNTESTED, never PASS. Do not let
DREAM choose a weaker validation protocol after seeing the outcomes.

Every applicable check returns one of PASS, FAIL, INCONCLUSIVE, NOT_APPLICABLE,
with input identities, actual measured/calculated result, uncertainty,
threshold, method version and reason. A proposal cannot set its own verdict.
Pre-register independent holdouts and decision rules before revealing outcomes.
Account for multiple comparisons, leakage, distribution shift and sensitivity.

| Type | Minimum independent evidence and tests |
| --- | --- |
| MATERIAL | Verified composition/structure, appropriate physical and chemical constraints, property measurements or validated model with applicability limits, comparable existing materials, uncertainty and independent material characterization. |
| DEVICE | Dimensional consistency, physical conservation, feasible component interfaces, credible operating constraints, failure analysis, comparison with existing design and independently measured performance. |
| SYSTEM | Component and interface constraints, stock/flow or energy/mass balance where relevant, capacity/reliability, fault and recovery behavior, comparison with simpler alternatives and validation of the whole system. |
| THEORY | Explicit mechanism and competing mechanisms, predictions that distinguish them, uncertainty, independently held-out observations and controls for alternative explanations. |
| FORMULA | Existing symbolic regression screens, domain validity, units where applicable, baseline, complexity, stability and untouched confirmation data. |
| ALGORITHM | Correctness invariants, independently prepared edge cases, reproducibility, complexity, resource use, accuracy/robustness and strong baselines. |

Domain-specific validators extend these gates. For example, civilian astronomical
observation compares noise/selection bias and independently observed signals;
passive water/energy systems check conservation and uncertainty; agriculture
requires local environmental evidence; medical/biological research requires
appropriate expert, ethics, safety and experimental review. No computational
score establishes clinical efficacy, non-toxicity, habitat safety or real-world
engineering fitness. TerraMind may explore claims in these fields, but must not
produce hazardous operational designs, unapproved experiments or medical
instructions, or act autonomously on people, organisms or physical equipment.

Novelty is **separate** from correctness: a candidate already described in a
database or patent may be valid but not novel. A search that finds no match is
not proof of originality. Record search scope, date, query, data rights and
nearest analogues; preserve useful rediscoveries as calibration cases.

## 5. ORACLE — predictions and uncertainty

Issue immutable, timestamped predictions with quantity, units, operating
conditions, target population/environment, prediction horizon, uncertainty,
baseline, evidence IDs, model version and evaluation protocol. Distinguish
predicted properties from measured ones. Use empirical out-of-sample calibration
when enough data exist. If uncertainty cannot be calibrated, explicitly say so.
Score predictions only when genuinely independent observations arrive.

## 6. EVOLUTION — evidence-led revision

Create a new proposal for each mutation, crossover or revised mechanism.
Compare to the incumbent and strongest baseline on the same preregistered
evaluation conditions. Improving one metric cannot override a required
correctness or safety failure. Preserve negative results, failed checks,
conflicting evidence and why a branch was changed. Independent nodes may
reproduce or dispute an assessment using signed evidence. Peer votes and
signature authenticity alone do not establish scientific correctness.

Use research status transitions derived from gates rather than editable claims:

- PROPOSED / UNTESTED: imaginative candidate only.
- REJECTED: at least one decisive applicable falsification, with evidence.
- INCONCLUSIVE: missing, conflicting or insufficient evidence.
- SCREENED: preliminary tests passed; confirmation still required.
- REPLICATED_RESEARCH: independently reproduced evidence under declared
  conditions, with scope and remaining uncertainties.
- EXTERNALLY_VALIDATED: only with independently documented appropriate
  external validation; no automatic real-world release authority.

If new evidence refutes a prior result, append a retraction assessment linked
to the original. Retain both. No state means universally proven or deployment
approved. Never silently relabel rejected evidence as supporting evidence.

## 7. Integration and build order

One reviewable PR per independently defined milestone. Start with the generic
typed schema, validation protocol, content-addressed provenance and a CLI/API
for proposal/challenge/inspection/replay. Reuse existing Vault rather than
introducing a parallel database. Add FORMULA and THEORY adapters using actual
symbolic and astronomical datasets already acquired. Then add benign
ALGORITHM, SYSTEM and DEVICE pilot generators and independent tests using
measured public data, beginning with nonhazardous observation, resource
efficiency and environmental monitoring. Expand to material/energy research,
civilian orbital observation and space habitats, agriculture and biological
literature research only as appropriate evidence and validation capability
become available. No hazardous fabrication or unauthorized experiments.

Discovery of new public data sources is automatic within explicit acquisition
and redistribution permissions, not arbitrary access. Preserve local-first
execution, configurable budgets, no hosted-service dependency and independent
node verification. Store only metadata and reproducibility artifacts in Git;
large data remain content-addressed in Vault. Native Harvester handles
acquisition; Python handles research and validation.

## 8. Acceptance

1. A node can express every core type with content-addressed provenance,
   reject malformed/unbounded payloads, and reload an unchanged proposal.
2. DREAM produces varied structured candidates, preserves the attempted
   denominator, and cannot write a passing Challenger verdict.
3. Unsupported claims stay UNTESTED/INCONCLUSIVE; impossible or refuted claims
   remain rejected even if novelty or a single metric is high.
4. A known rediscovery is recognized without treating existing work as false.
5. At least one non-formula example is independently evaluated against an actual
   public dataset and baseline. Report honest results even if none survive.
6. A separate Challenger process reproduces tests without access to DREAM's
   mutable state; sealed holdouts and independent datasets remain distinct.
7. ORACLE's issuance is immutable; EVOLUTION cannot promote a candidate that
   fails any mandatory test. Rejected parents and later refutations remain
   reproducible after restart and peer transfer.
8. Existing Earth/astronomy/forecast/peer tests still pass at the exact proposed
   commit, with clean working tree and documented limitations.

Report the number generated, actually tested, falsified, inconclusive,
replicated and externally validated separately, with source and evidence IDs.
Do not claim a new material, treatment, physical law or invention merely
because a generator produced an interesting description. TerraMind's ambition
is broad; its confidence must always be earned.
