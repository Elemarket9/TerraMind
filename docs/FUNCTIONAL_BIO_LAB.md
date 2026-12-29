# Functional empirical biology lab

The morphology lab is a new **observational evidence lane** alongside DREAM's
abstract biology worlds. It acquires actual public measurement tables, archives
original bytes and provenance, records quality issues, freezes a retrospective
train/holdout experiment, fits a baseline and a simple model, independently
checks the fit and evaluates the held-out records. It never converts simulated
biology into empirical evidence.

## Run a complete lab experiment

From the project root on Linux/WSL for online acquisition:

```bash
umask 077
VAULT="$HOME/.terramind-research"
REPORT=$(python -m terramind --vault "$VAULT" bio-run iris)
python -m terramind --vault "$VAULT" bio-status "$REPORT"
python -m terramind.private_node --vault "$VAULT" bio-replay "$REPORT"
```

Use `penguins` instead of `iris` for the second approved source. Both sources
are fixed HTTPS CSV paths with bounded response size, no redirects and durable
provider throttling. Live retrieval requires network access. The datasets are
not included in the TerraMind repository.

Each phase is separately executable so researchers can inspect intermediate
artifacts or recover from interrupted work:

```bash
DATA=$(python -m terramind --vault "$VAULT" bio-fetch penguins)
PLAN=$(python -m terramind --vault "$VAULT" bio-plan "$DATA")
FIT=$(python -m terramind --vault "$VAULT" bio-fit "$PLAN")
REPORT=$(python -m terramind --vault "$VAULT" bio-challenge "$FIT")
python -m terramind --vault "$VAULT" bio-status "$REPORT"
```

For an authorized local file conforming to one of these two exact schemas, use
`bio-ingest iris PATH.csv` or `bio-ingest penguins PATH.csv`. Local acquisitions
are explicitly identified as operator-supplied, never automatically attributed
to the public source. The private profile permits local ingestion, decode,
planning, fitting, evaluation, reporting and offline replay, not online
acquisition. No arbitrary URLs, generated code or unregistered columns.

## Experiments and sources

* **Iris botanical morphology:** 4 lengths in centimetres; fixed predictor
  sepal length and target petal length. Duplicate measurement vectors are
  assigned together using a deterministic hash split. This is a retrospective
  split, not a blinded or prospective trial. UCI's [Iris dataset](https://archive.ics.uci.edu/dataset/53/iris)
  credits Fisher (1936), DOI 10.24432/C56C76, and lists CC BY 4.0.
  The adapter retrieves the [seaborn example-data mirror](https://github.com/mwaskom/seaborn-data),
  not directly from UCI; no authenticated byte equivalence is claimed.
* **Palmer penguin morphology:** fixed predictor flipper length (mm), target
  body mass (g); train on complete 2007–2008 measurements, evaluate on complete
  2009 records. The licensed CC0 curated dataset is from the authors'
  [palmerpenguins package](https://allisonhorst.github.io/palmerpenguins/reference/penguins.html):
  Horst, Hill, Gorman (2020), DOI 10.5281/zenodo.3960218. See its
  [citation](https://allisonhorst.github.io/palmerpenguins/authors.html)
  and [data attribution](https://allisonhorst.github.io/palmerpenguins/articles/intro.html).
  The source lacks individual IDs for checking repeated animals across years.

Each dataset has strict column, category, numeric-precision and byte/row limits.
Missing measurements and repeated measurement vectors are counted and preserved.
Only pairs missing a predictor or target are excluded; no silent imputation.
The grade is not an assessment of original instrument calibration or sampling
bias.

Fitting uses exact rational least-squares coefficients computed only from
the frozen training indices; the baseline is the training target mean.
Challenger uses a separate normal-equation implementation to verify coefficients,
computes held-out mean absolute error (MAE) and target-unit errors by species,
and retains every held-out prediction. A model that does not beat the baseline
is retained with a negative verdict. Changing a split, coefficient or metric
without recomputing from evidence is rejected by Vault replay.

## Live validation

The first verified runs retrieved 150 iris and 344 penguin observations.
The latter excluded two incomplete target pairs. The fixed holdout results were:

| Benchmark | Training | Holdout | Model MAE | Baseline MAE |
| --- | ---: | ---: | ---: | ---: |
| Iris petal length | 112 | 38 | 0.721 cm | 1.658 cm |
| Penguin body mass | 223 | 119 | 325.748 g | 710.455 g |

Both replayed offline. These values are retrospective benchmark measurements
for the archived response versions, not generalization guarantees. Future
snapshots may differ. Both datasets contain confounding structure, e.g. species;
neither benchmark establishes a causal biological relationship. The original
UCI endpoint timed out during validation, so the explicitly attributed mirror
is used. Original bytes are retained but TLS and content hashes do not prove
source truth or independent authenticity. All lab manifests and their source
acquisitions are blocked from peer export pending source rights review.

This is a working computational observation lab, not a wet lab, cell simulator,
drug discovery engine, genomic design system, or medical validation platform.
Other empirical biology adapters and scientifically reviewed protocols are
future additions.
