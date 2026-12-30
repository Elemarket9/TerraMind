# Measured environmental factorial evidence

This is a separate measurement lane, not a virtual clinical or disease model.
The registered source is R's base [CO2 dataset](https://stat.ethz.ch/R-manual/R-devel/library/datasets/html/zCO2.html)
from Potvin, Lechowicz and Tardif (1990), Ecology 71, 1389–1400 (doi:10.2307/1938276).
It contains 84 measured observations of grass CO2 uptake, seven readings per
plant, across twelve plants. The [original distribution artifact](https://github.com/wch/r-source/blob/385987d9f0575e72473fd7013c5c28b0caaf072b/src/library/datasets/data/CO2.rda)
and its decoded canonical table are pinned by SHA-256. Raw source remains in a
local vault. The optional acquisition decoder is not required for replay.

## Reproducible use

Obtain the pinned original R data from the source URL. Do not replace it with
unverified data. The fixed adapter has no inputs for medicine, toxicity,
compounds, disease or experimental manipulation.

```sh
python -m pip install -r requirements-factorial.txt
python -m terramind.factorial_evidence --vault private/factorial --discover CO2.rda
python -m terramind.factorial_evidence --vault private/factorial --challenge <proposal_sha256>
python -m terramind.factorial_evidence --vault private/factorial --verify <report_sha256>
python -m terramind.dream_loop --vault private/dream --lab-report \
  --factorial-vault private/factorial --factorial-report <report_sha256>
```

The native DREAM command can execute both measured stages as a bounded
one-experiment worker, separate from continuous abstract virtual worlds:

```sh
python -m terramind.dream_loop --vault private/dream \
  --factorial-vault private/factorial --factorial-source CO2.rda
```

The shorthand `--rda CO2.rda` of the factorial CLI also performs both discovery and challenge. The
optional `--measurements` (native DREAM: `--factorial-measurements`) accepts only the pinned canonical decoded table with
the pinned RDA, permitting acquisition without the optional decoder. CLI
reporting is a separate observed-measurement lane and does not change existing
virtual-lab receipts or increment their counts.

## Experimental comparison

The two factors are the observed CO2 concentration contrast and chilling
context. A preserved lowest observed concentration is the control level.
DREAM uses only six Quebec plants (three per chilling context), generates the
six higher-level contrasts and freezes their directions, discovery effect,
5% threshold and all six hypothesis IDs. CHALLENGER verifies the frozen
proposal exactly before using six disjoint Mississippi plants (three per
chilling context). This is a cross-population holdout within one historical
experiment, **not independent experimental replication**. The repeated
readings across the two levels and contexts are not additional individual
replicates: the unit is the plant.

For each contrast the four observed cells are nonchilled/low (control),
nonchilled/high (A-only), chilled/low (B-only), chilled/high (combined).
Every plant has its own matched low/high observations. The difference between
chilling-group means of paired plant changes equals the independent four-cell
difference-in-differences. Missing or duplicate readings or controls fail
closed; no imputed or generated values enter a reference result.

The additive baseline predicts the observed held-out combined mean from
the three other observed cells. The frozen discovery interaction estimate
is added without fitting on holdout. CHALLENGER compares absolute errors,
checks direction stability under each independent plant omission, reports a
descriptive exact enumerated plant bootstrap range and a one-sided exact
conditional permutation p-value. Conditional permutation assumes exchangeable
plant labels; the source documentation does not establish randomization.
All six tests count toward Bonferroni adjustment, including failed or tied
hypotheses. The 5% threshold is fixed before holdout and no post-hoc exclusion
may rescue a failed claim. Tiny groups sharply limit power; a correct result
may be no supported interactions. Reported ranges describe this dataset, not
calibrated confidence intervals or independent biological replication.

Even a supported environmental interaction does not establish a treatment,
disease mechanism, safety, efficacy, or calibrated virtual organism. Clinical
readiness remains blocked; appropriate independent measured endpoints,
controls, replication and qualified scientific review are absent.
