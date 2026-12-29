# DREAM — competing astronomical hypotheses

DREAM is a bounded, local automatic experiment engine. It generates
alternative mathematical explanations, not unbounded conjectures or
self-modifying code. It feeds CHALLENGER with a frozen candidate and all
competing results, including counterevidence. It can choose a simple
nonperiodic model instead of inventing a periodic pattern.

## Workflow

Use [GENESIS](GENESIS.md) to acquire, verify and decode Kepler source FITS
files. The optional astronomy environment is unchanged. Then:

```sh
python -m terramind dream-propose TRAINING_CURVE --min-period 0.2 --max-period 15 --grid-points 12000 --channel pdc
python -m terramind manifest PROPOSAL_SHA
python -m terramind replay-dream PROPOSAL_SHA
python -m terramind dream-challenge PROPOSAL_SHA HOLDOUT_A HOLDOUT_B
python -m terramind replay-dream-challenge REPORT_SHA
```

The earlier 70% of the selected training quarter (by elapsed time) fits
competing hypotheses; the remaining 30% is internal chronological
validation, **not** an external holdout. The source and proposed models
are rebuilt during independent replay.

- Constant and linear trend are always available as simple baselines.
- Lomb–Scargle proposes up to four separated frequencies within the
  explicit bounded search range and a minimum three fitting cycles.
  Refine each peak using only fitting data, with 1, 2, and 3 Fourier
  harmonics. Fit the coefficients by least squares.
- Bounded Box Least Squares proposes up to four independent frequency
  peaks and durations, then refined negative box-shaped dimming models.
  A positive estimated box is rejected; its failed proposal is recorded.
  This grammar is not exhaustive, and does not classify variable stars,
  eclipsing binaries, planets, or accretion flows.
- All fitted candidates and failed proposals, coarse periodogram values,
  fitting RMSE and later internal validation scores are retained. Select
  the smallest validation RMSE, with parameter count and canonical
  content as deterministic tie breakers. No holdout-derived tuning.

## Frozen model challenge

Use distinct strictly later Kepler quarters for the same target. Their
sources must reproduce, and nominal intervals must not overlap.
The first 15% of each later quarter in elapsed time is a **calibration
prefix** only: estimate common flux normalization and per-model constant
offset, not the period, phase, waveform or trend slope. Score the remaining
suffix. Both PDC and SAP are evaluated separately, as different processing
of the same Kepler measurements, not independent instruments.

Evaluate all frozen hypotheses and retain the selected model's per-sample
predictions and residuals. A periodic proposal must beat the best simple
baseline and the strongest fixed quarter-/half-/three-quarter-phase
control by the specified relative improvement, and must not be beaten
by another frozen candidate by the same margin. Insufficient coverage
or fewer than three evaluation cycles cause abstention. A nonperiodic
selection can also be challenged when competing models outperform it.
One-step persistence is reported separately because it uses a different
information set (the prior observed measurement). The report is not a
forecast accuracy certification. Alternatives that do better after
evaluation cannot replace the selected model without a new untouched
test period.

No p-values or claims of independent events are inferred from scores.
Real astronomical data can have correlated residuals, aperture changes,
stellar/systematic signals and red noise. A credible physical explanation
requires alternative instrument models, uncertainty, calibrated search
multiplicity and independently observed replication.

## Distant active galaxy benchmark

KIC 9650712 is a narrow-line Seyfert 1 active galaxy studied in
[the NASA-hosted research record for Smith et al. (2018)](https://ntrs.nasa.gov/citations/20180007341).
Acquire its nominal MAST quarter 11 long-cadence file and official S3 copy,
then run DREAM with `--channel sap`. Freeze before acquiring later
quarters 12 and 13. The [MAST directory](https://archive.stsci.edu/pub/kepler/lightcurves/0096/009650712/)
is public. Raw provider bytes remain local; NASA Kepler/MAST/STScI
acknowledgement and public-domain data source apply as in GENESIS.

The published work uses a dedicated AGN pipeline and examines a proposed
roughly 44-day quasi-periodicity. DREAM's present fixed 0.2–15 day search
on nominal single-quarter products **does not test that 44-day claim**,
nor does it reconstruct a black-hole model. The galaxy is valuable as
an out-of-domain benchmark for rejecting overconfident stable periodic
fits. A wider multi-quarter, instrument-aware red-noise model and
independent survey support are separate future research.

Actual source/mirror FITS byte consistency and the original failed
LIGHTCURVE/APERTURE CHECKSUM cards are retained, as in GENESIS.
This is a deeper astronomical observation source, not evidence of an
unvalidated new astronomical law.
