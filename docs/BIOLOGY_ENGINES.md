# Dedicated biology research engines

Nine executable mathematical laboratories extend the existing plant,
marine-ecosystem and regeneration-inspired models. The registry now
contains 24 dedicated world models with 48 default Crossref/DataCite
metadata jobs. The biological branches are deliberately narrow,
anonymous and dimensionless where applicable. They are not empirical
cell, gene, protein or organism simulations.

| Domain | Registered model | Independent Challenger reference |
| --- | --- | --- |
| Cell biology | `biology.cell-occupancy.v1` | Step-refined two-state occupancy vs closed-form relaxation, conservation and bounds |
| Genetics | `biology.neutral-allele-accounting.v1` | Exact ordered-pair enumeration vs rational probability expansion |
| Microbiology | `biology.community-composition-distance.v1` | Anonymous sample composition distance via exact overlap and cross-products |
| Biochemistry | `biology.abstract-binding-accounting.v1` | Bracketed equilibrium root vs algebraic occupancy, balance residual |
| Systems biology | `biology.abstract-signal-network.v1` | Two-stage recurrence vs geometric convolution |
| Astrobiology | `biology.incident-energy-budget.v1` | Angular quadrature vs projected-area energy balance |
| Biodiversity | `biology.diversity-index-accounting.v1` | Exact diversity index vs ordered-pair enumeration |
| Evolutionary biology | `biology.neutral-symbol-transitions.v1` | Exact anonymous switching recurrence vs binomial parity; no organism mutation or phenotype prediction |
| Development | `biology.abstract-lineage-tree.v1` | Bounded tree traversal vs geometric series |

Each model freezes four contrasting cases and a deliberately incorrect
claim at the base case. The Challenger checks an independent reference
and labels the result `SIMULATION_SUPPORTED`, `FORMALLY_ESTABLISHED`,
`CONTRADICTED_IN_SCOPE`, or `INCONCLUSIVE`. Exact formal verdicts apply
only to the specific mathematical model; they do not establish a
scientific law or biological fact. All nine have bounded inputs,
versioned model contracts, reproducible campaign order and immutable
trace artifacts in Vault. Arbitrary sequences, organisms, intervention
parameters and executable generated code are not accepted.

## Research workflow

```bash
umask 077
VAULT="$HOME/.terramind-research"
PLAN=$(python -m terramind --vault "$VAULT" cycle-plan --rows 2)
python -m terramind --vault "$VAULT" cycle-run "$PLAN" \
  --local-limit 24 --online-limit 4
python -m terramind --vault "$VAULT" cycle-status "$PLAN"
```

Resume the same plan in small batches. The 48 online jobs include
literature and dataset metadata searches for all nine new fields.
An optional `--models` list narrows a cycle to any registered IDs
from the table. Metadata is not reviewed full text or evidence of a
finding. Existing version-one queries retain their exact topic strings;
new domains are appended, with a larger bounded online denominator.
The original portfolio budget remains 24 campaigns.

## Actual biodiversity source

The standalone GBIF aggregate adapter uses the public occurrence search
API with one operator-selected year and `limit=0`. It requests only
an indexed record count, not individual sightings, locations, taxa,
images or identifying records. See the official [GBIF API
reference](https://techdocs.gbif.org/en/openapi/) and [aggregate count
example](https://techdocs.gbif.org/en/data-use/pygbif).

```bash
REF=$(python -m terramind --vault "$VAULT" biodiversity-count 2024)
python -m terramind --vault "$VAULT" manifest "$REF"
python -m terramind.private_node --vault "$VAULT" biodiversity-replay "$REF"
```

The source response is bounded and validated before archival. The
aggregate manifest binds the original response bytes, request year,
source provider and retrieval timestamp through an acquisition
manifest. Offline replay recomputes its count; tampering fails.
The count is not unique living individuals, species richness,
population abundance, change in abundance, or sampling effort.
GBIF's index may change over time. There is no direct field-observation
validation or independent authentication of the archived response.
The adapter observes durable per-provider cooldown, does not follow
redirects, and blocks redistribution through the peer profile pending
rights review. Offline decode and replay are allowed; live acquisition
is not available in the private node profile.

## Empirical observation lab

The [functional empirical lab](FUNCTIONAL_BIO_LAB.md) independently acquires
and evaluates real botanical and wildlife morphology data, with immutable source
bytes, quality reports, frozen holdouts and separate baseline tests. Its empirical
results do not promote the abstract biology worlds into biological facts.

## Boundaries and next stage

These engines model abstract principles and search existing literature
metadata. There is no calibrated cell/tissue model, drug or treatment
recommendation, laboratory protocol, genomic sequence operation,
clinical conclusion or finding of extraterrestrial life. Regeneration
and disease research need qualified biological experts, ethical review,
independent measured data and appropriate validation. No background
scheduler or automatic full-text ingestion is installed.
