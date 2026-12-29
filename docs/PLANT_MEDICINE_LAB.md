# TerraMind Plant Medicine Lab — therapeutic benefit and protection

**Status:** proposed research track. No new medicine, treatment, safe dose,
antidote or clinically validated discovery is claimed. This extends
[BIO-02 and BIO-04](BIO_LAB.md) without replacing the plant physiology,
agriculture and ecosystem tracks.

Plant-derived medicines demonstrate that natural products can inspire
useful therapeutics. A documented example is
[paclitaxel, originally derived from Pacific yew](https://www.cancer.gov/publications/dictionaries/cancer-drug/def/paclitaxel).
The lesson is not that a poisonous plant is a safe medicine. It is that a
specific, characterized pharmaceutical can have a medically justified
benefit-risk balance after appropriate testing. Toxicity can remain serious
even in an approved treatment; removing all toxicity cannot be assumed.
Do not ingest, prepare, cultivate for toxicity, extract or self-administer
poisonous plants on the basis of research results.

## PLANT-01 — therapeutic evidence and safety atlas

BARSACK acquires lawful, curated public information about **established
plant-derived medicines**, their documented indications, evidence quality,
limitations, approved clinical context and published adverse-event summaries
from authoritative regulatory and scientific sources. It may compare
reported outcomes in existing public aggregate studies and flag inconsistencies
or under-studied questions.

- Record source identifier, version, publication date, evidence class,
  review status, studied population, uncertainty and relevant safety caveats.
- Distinguish historical plant use, untested hypothesis, preclinical evidence,
  clinical evidence and regulatory approval. Neither traditional use nor an
  isolated activity result establishes a cure.
- Preserve source version and contradictions. Use independent references and
  holdouts before interpreting aggregate correlations.
- Do not build a searchable poison-potency catalogue, lethal-dose rankings,
  extraction instructions, toxin-enabling structural datasets, or unverified
  treatment recommendations. Restrict the starter atlas to previously
  approved medicines and safe public descriptions.
- Acceptance: no unsupported medical claim, no reidentifiable patient data,
  no conflation of an approved formulation with its plant source, no
  recommendation generated from insufficient evidence.

## PLANT-02 — DREAM and EVOLUTION for benign selectivity calibration

The scientific question is whether a beneficial effect can be retained while
reducing problematic effects. Real drug discovery needs validated
experimental evidence, not a binary simulation flag.

Start with abstract, inert numerical candidates that **cannot encode a
real compound, plant toxin, medicinal recipe, gene, pathogen or experimental
protocol**. In an explicitly artificial objective landscape, freeze
beneficial-effect and undesired-effect proxy scores, uncertainty and cost.
Explore a large bounded candidate set (up to 10,000 abstract variants),
compare against untreated or unchanged reference candidates in that toy
model, and preserve safe failures. This is a software and research-method
calibration, not evidence of a viable drug.

DREAM proposes candidates inside the approved inert schema. EVOLUTION
changes numerical parameters within that model; CHALLENGER independently
recomputes scores, checks tradeoffs, tests out-of-distribution scenarios and
refuses a candidate with unknown or inadequately supported adverse-effect
risk. It may reject every candidate. Compare against simple baseline
strategies, avoid selection on confirmation sets, report all evaluated
denominators, record uncertainty and preserve versioned seeds and traces.

A successful candidate can only be called **TOY_SELECTIVITY_SUPPORTED**.
Never claim it kills disease, does not harm human cells, is safe in people,
is a medical candidate or is an actual plant compound. No real molecular
invention or optimization connected to poisonous compounds, hazardous
agents, toxins, pathogen targeting or bioactive structures is part of this
starter implementation. Future specialized, beneficial medicinal research
requires a separately approved scope and appropriately qualified human
oversight, subject to the Bio Lab dual-use boundary. No arbitrary generated
chemical or biological code, instructions, sequences or structures are
allowed.

## PLANT-03 — protective discovery companion and transfer gates

For every consequential, permissible discovery, require a versioned
protective record: intended benefit, known adverse effects and evidence,
unresolved risks, existing protections, candidate safety improvements,
independent validation, accountable qualified reviewer and disclosure status.
Missing or uncertain safety evidence means **HOLD_AWAITING_REVIEW**, not
"no toxicity". Countermeasure proposals must be appropriately verified; not
every harmful effect has a specific antidote or a known prevention.

Review must cover the study population, evidence relevance, interactions,
long-term adverse effects, vulnerable groups, data bias and uncertainty.
No automatic statement of dosage, antidote, clinical safety, medicine
preparation or consumption follows from model results. Real research and
clinical development require the relevant ethical, safety and regulatory
processes, independent qualified researchers and evidence appropriate to
the claimed benefit. For context see the
[FDA overview of drug development](https://www.fda.gov/patients/learn-about-drug-and-device-approvals/drug-development-process)
and [clinical research guidance](https://www.fda.gov/patients/drug-development-process/step-3-clinical-research).
A legitimate project in any country follows its applicable authorities;
these links illustrate evidence stages, not universal legal requirements.

The public-facing status for virtual research must say:

```text
SOURCE: Plant Medicine Lab — model-only
STATUS: UNPROVEN; NO CLINICAL VALIDATION
DO NOT EAT, PREPARE OR SELF-MEDICATE
HUMAN REVIEW: Required before any real experiment or medical interpretation
```

No adverse outcome, hazard-enabling result, personal medical records,
hazardous biological or chemical designs, or enabling details are shared as
public fossils. Use redacted rejection categories only; block before
generation, computation and peer publication. A proposed antidote never
licenses harmful experimentation or disclosure. Reuse the human-reviewed
[Virtual-to-Real](VIRTUAL_TO_REAL.md) workflow for permissible candidates.

## Implementation and acceptance (separate PRs)

1. **PLANT-01:** reviewable public evidence schema and source adapter,
   duplicate and contradiction handling, evidence-level validation,
   safe public summary, privacy and provenance tests.
2. **PLANT-02:** deterministic inert candidate engine, independent benchmark
   evaluator, scope lock, frozen baseline/holdout, uncertainty, reproducible
   results and adversarial tests preventing real compound representations or
   false medical promotion.
3. **PLANT-03:** signed qualified review and protective dossier, missing
   evidence/failed review/revocation handling, mandatory model-only warning,
   privacy-safe peer exchange and non-clinical status enforcement.

Report exact commit, data/protocol versions, number of candidates proposed,
all failures and abstentions, baseline comparison and evidence hashes.
Do not present a software acceptance test as a therapeutic discovery.
