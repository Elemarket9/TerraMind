# Independent observational evidence labs

These two local-first evidence lanes turn source observations into reproducible
research reports. Neither asks a model to invent its own measurements.

## Public health: aggregate HIV treatment coverage

Use World Bank indicator [SH.HIV.ARTC.ZS](https://data.worldbank.org/indicator/SH.HIV.ARTC.ZS),
attributed to UNAIDS estimates (CC BY 4.0). Save the JSON responses from
`https://api.worldbank.org/v2/country/all/indicator/SH.HIV.ARTC.ZS?date=2015:2025&format=json&per_page=5000`
and `https://api.worldbank.org/v2/country?format=json&per_page=400` locally.
The CLI checks complete single-page responses, range, identity, duplicates and
missingness. Source JSONs and the report are content-addressed in the private Vault.

```sh
python -m terramind.public_health --vault runtime/health-evidence \
  --coverage coverage.json --countries countries.json
python -m terramind.public_health --vault runtime/health-evidence \
  --verify REPORT_SHA256
```

DREAM compares persistence, a four-year endpoint trend, and median annual trend
using 2015–2019 histories and 2020–2021 validation. CHALLENGER freezes 2019–2023
history forecasts for 2024–2025; no holdout values enter model selection or
prediction eligibility. Missing final outcomes are reported, not filled.
All forecast predictions are hash-bound and reconstructed independently using
exact rational and floating-point formulations. Assessment compares paired
economy errors against persistence; a deterministic block bootstrap reports
an empirical sensitivity interval. EAGLE EYE records regional error differences,
missing records, and worse-performing economies. The published series can be
revised retrospectively and was already used in an exploratory local audit:
this is an independently replayable **retrospective validation**, not a sealed,
prospective scientific trial or a proof of causality.

## Botanical evidence: edible-leaf food composition

Install the optional pinned workbook reader:
```sh
python -m pip install -r requirements-botanical.txt
python -m terramind.botanical_evidence --vault runtime/plant-evidence \
  --workbook WAFCT_2019.xlsx
python -m terramind.botanical_evidence --vault runtime/plant-evidence \
  --verify REPORT_SHA256
```

Acquire an authorized copy of the
[FAO/INFOODS Food Composition Table for Western Africa (2019)](https://www.fao.org/food-composition/tables-and-databases/detail/food-composition-tables/en).
The source corpus remains private; no FAO workbook or data rows are distributed
in this repository. The parser selects reference descriptions of fresh raw
vegetable leaves, audits the eight mineral fields and phytate, excludes ambiguous
genus groups from analysis, and requires numerical data, an explicit source flag
row with no non-African flag, and at least two contributing values. A blank flag
does not establish a verified African measurement.

DREAM's four predeclared pairs are composition relationships, not ingredient
combinations. CHALLENGER groups by genus, freezes disjoint genus discovery and
holdout groups using a stable hash, reconstructs rank correlations with two
algorithms and requires at least eight independent genus groups per partition.
A supported relationship must retain its direction under leave-one-group-out
sensitivity and satisfy both correlation thresholds. Missing or insufficient
data stays explicitly unresolved. The exploratory correlation is descriptive
and never substitutes for an independent heldout result. No data points,
plant concentrations, therapeutic recipes or individual plant recommendations
are emitted in the aggregate report.

These labs do not assess HIV treatment efficacy, natural-substance interactions,
genetic modifications, or biological intervention. Their reports are
observational only; any clinical interpretation requires independent qualified
research and ethical review. The two standalone CLIs do not alter existing
daemon state or imply unattended ingestion of new data. Operator-supplied
snapshots can be replayed offline, and source changes are never silently accepted
as the same evidence.

## Ghanaian botanical research inventory

The supplementary inventory compares public, aggregate GBIF collection facets
from [Plants of Ghana](https://www.gbif.org/dataset/480d9ab0-c682-4cd6-ba78-38cf9ef91087),
[Ghana Herbarium medicinal and associated specimens](https://www.gbif.org/dataset/4faff7c0-b7f3-442b-88ec-b87d3e0721a3),
and [Centre for Plant Medicine Research herbarium](https://www.gbif.org/dataset/7d0795c4-a685-4ab1-9fd6-71737a87fe8c).
It compares **returned species-key counts only**, without taxon lists, occurrence
coordinates or individual medicinal recommendations. A count-only request with
both dataset-key and species-key facets binds each result to its declared
collection. Save the metadata response as `<UUID>-metadata.json` and the
count-only response as `<UUID>-bound.json` in an operator-controlled directory:

- `https://api.gbif.org/v1/dataset/<UUID>`
- `https://api.gbif.org/v1/occurrence/search?dataset_key=<UUID>&limit=0&facet=datasetKey&facet=speciesKey&facetLimit=1000`

Record the collection DOI/license, indexed count, returned facet count,
unrepresented records, and truncation explicitly. Overlap arithmetic is
independently reproduced; two collections may share specimens and the returned
facets do not establish flora completeness. The same run broadens the separate
WAFCT audit across botanically named cereal, root, legume, vegetable, fruit,
nut and seed reference records. Preparation descriptions are separate strata;
no nutrient concentrations, recipes or consumption advice are emitted.
Every mineral cell is counted once as missing/non-numeric, marked non-African,
provenance unknown, insufficient sample count, or quality-qualified.
Reference source descriptions are not treatment evidence.

```sh
python -m terramind.ghana_botanical_inventory --vault runtime/ghana-evidence \
  --snapshots gbif-snapshots --workbook WAFCT_2019.xlsx
python -m terramind.ghana_botanical_inventory --vault runtime/ghana-evidence \
  --verify REPORT_SHA256
```

The source snapshots stay private; cite publishers, DOIs and provenance and
respect the workbook and dataset terms. Do not scrape individual occurrence
locations or sensitive species records. No claim is made that records are
representative, that medicinal use establishes clinical efficacy, or that a
missing record indicates a plant is absent.
