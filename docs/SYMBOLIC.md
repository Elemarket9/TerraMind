# GENESIS symbolic formula invention

TerraMind can now construct candidate mathematical expressions, fit their
coefficients, rank alternatives and challenge its selected equation with
later observations. This is **symbolic regression**, not a language model
making up a plausible-looking law.

## Search and audit

The engine automatically enumerates a bounded expression grammar on four
dimensionless predictors: current input value, previous day, previous
week and trailing seven-day median. Each is normalized using the fit
interval only. Operations: addition, subtraction, multiplication,
square, log(1 + |x|), signed square root, and explicitly defined
protected division `pdiv(a,b)=a*b/(1+b²)`. It is not ordinary division.
No arbitrary code execution or generated executable scripts. Reject
nonfinite/ill-conditioned expressions, canonicalize associative and
commutative syntax, and respect node, beam, trial and memory bounds.

Training-only search keeps a beam of competing expressions at each
complexity. Learned least-squares affine coefficients map each generated
expression into the target's measured unit. A further bounded sparse
beam combines up to three generated terms. Penalize unnecessary
complexity using the fit variation of the target. Chronological internal
selection ranks frozen fitted equations; constant and simple affine
models remain eligible. Archive the training trial trace, rejection
reasons, normalization, selected formula, model alternatives, and input
provenance. The expression tree and full precision coefficients are
authoritative; the displayed formula is rounded for readability.

## Run

Use the optional NumPy environment. Solar artifacts and GHCN daily
snapshots are independently replayed from original bytes before search.

```sh
python -m terramind discover-formula INPUT_SERIES TARGET_SERIES \
  --fit-start 2005-01-01 --fit-end 2014-01-01 --selection-end 2020-01-01
python -m terramind manifest PROPOSAL_SHA
python -m terramind replay-formula PROPOSAL_SHA
python -m terramind challenge-formula PROPOSAL_SHA --end 2026-01-01
python -m terramind replay-formula-challenge REPORT_SHA
```

For GHCN, specify `--left-element` and `--right-element` when a source
is a snapshot. Two different elements from the same snapshot are not
two independent instruments and are not represented as such.

## CHALLENGER

Freeze the candidate before the later evaluation period. Rebuild the
entire search from the original archived observations. Compare the
selected equation with every retained frozen alternative and the
constant, affine, and previous-day target baselines on identical
quality-supported dates. Use matched positive/negative translated
calendar-date controls at fixed ±30 and ±90 days; retain shared
support and numeric exclusions. No holdout tuning or replacing the
selected formula using a better holdout result. Report insufficient
evidence, failed criteria, or a simple-formula selection without
inventing complexity.

Solar optical-to-radio and local same-day temperature are **retrospective
calendar-date associations**, not real-time forecasts: a current-day
input may not actually have been available before the target observation.
Shifted controls are descriptive, not formal independent tests.
Dimensionless normalization does not establish dimensional consistency
of a physical mechanism. Scientific laws require independent measurements,
physical constraints, prospective predictions, calibrated uncertainty,
and replication. Successful synthetic coefficient/structure recovery
tests mechanics only; no fixture data enter live research.

Source credits and licensing for optical WDC-SILSO noncommercial data
and NRCan/DRAO radio measurements are in [CHALLENGER](CHALLENGER.md).
Real temperature data are NOAA GHCN-Daily station summaries. No raw
provider files or derived daily series are committed.
