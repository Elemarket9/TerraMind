# Wide DREAM and cold CHALLENGER

Explore boldly; judge strictly. Wide DREAM creates a reproducible population
of speculative mathematical hypotheses, including nonlinear nestings and
multi-term combinations, and archives the failures. It also generates a
separate conceptual docket of possible mechanisms and the observations
needed to evaluate them. Speculation is never presented as measured evidence.

## Wide exploration

```sh
python -m terramind wild-dream TRAINING_CURVE --count 1200 --seed 1729 --max-terms 10 --max-depth 6 --max-nodes 160 --channel sap
python -m terramind manifest WILD_PROPOSAL
python -m terramind replay-wild WILD_PROPOSAL
```

The local node generates syntax-distinct expression trees through seeded
random exploration and mutation of the training-scored population. A tree
can nest sin, cos, tanh, exp, log, log1p(abs), sqrt, square, cube, abs,
negation, arithmetic, smooth protected division, min and max. Multi-term
formulas can contain up to ten independently fitted terms and an intercept.
The initial generation depth, total node count, unique trial budget and
output memory bound are resource controls, not tests of scientific
plausibility. No generated formula is executed as code, allowed network
actions, or allowed unlimited process/resource growth.

Train on the fitting prefix of one archived Kepler quarter, without
reading the suffix's measured values for model fitting. Training-only
spectral and box searches propose leaf features, with normalized time
as another leaf. Standardized basis terms fit regularized coefficients on
the prefix. Invalid log/sqrt/exp/division domains, degenerate terms and
nonfinite outputs are archived as failures instead of silently clipped.
The proposal contains every expression, origin (random or mutation),
coefficients when valid, resource bounds and search evidence. The 1,200
trials are syntax-distinct, not 1,200 independent scientific discoveries.

Conceptual speculation pairs possible blended sources, interacting
galaxies, accretion variability, companions/occultation and instrument
effects with transients, extinction, red noise, modulation and other
components. A question such as "What if interacting galaxies, a flare,
and an additional periodic component contribute?" is stored alongside
its necessary imaging, spectroscopy, time-domain and independent
observation evidence. Photometry alone cannot verify that physical story.
All such questions have `speculation_not_tested` status.

## Cold screening and confirmation

```sh
python -m terramind cold-screen WILD_PROPOSAL --min-gain .05 --max-finalists 3
python -m terramind replay-cold-screen SCREEN
python -m terramind cold-confirm SCREEN LATER_QUARTER_A LATER_QUARTER_B
python -m terramind replay-cold-confirm CONFIRMATION
```

**CHALLENGER screens every attempted formula**, including invalid fits,
against the strongest fixed constant, linear, train-derived harmonic,
and box model on the untouched chronological suffix. An invalid domain
or less than the minimum relative RMSE gain is a failed screen. Preserve
the counts and per-candidate decisions. Screen-passing candidates are
ranked with a complexity penalty; the fixed top few (max five) are the
only candidates permitted to enter the later-quarter test. Screen-passers
outside that shortlist are **not** described as failed confirmation.

Reproduce the entire proposal and screening before confirmation. Use
strictly later Kepler quarters of the same target, verify original
sources and nominal non-overlapping intervals, estimate nuisance scaling
and offset only from an early calibration prefix, freeze the formula
coefficients, and score the later suffix in both SAP and PDC. Compare
the candidate with all simple fitted baselines and fixed shifted timing
controls; require coverage and minimum gain in every supplied channel
and quarter. An invalid formula or unsupported control cannot pass.
If the shortlist is empty, do not fabricate a survivor. If every
finalist fails, record zero survivors. Their original evidence persists.

Selection is exploratory and the later quarters may be known to the
researcher; neither is a new prospective experiment. SAP and PDC are
processing variants of the same instrument. A fixed holdout and hard
criteria reduce, but do not eliminate, search multiplicity, autocorrelation
and selection bias. A survivor is a **candidate that survived the stated
checks**, not automatically a new law. Independent replication, uncertainty
calibration and applicable physical tests remain necessary.

## Real active galaxy experiment

KIC 9650712 (an active galaxy studied by Smith et al. 2018,
https://ntrs.nasa.gov/citations/20180007341) uses the previously archived
real Kepler Q11 training product and Q12/Q13 later products.
This search is 0.2–15 days on nominal photometry; it does not address
the published ~44-day quasi-periodic claim. Source and mirror byte
verification and provider FITS checksum anomalies remain in native
manifests as documented by [GENESIS](GENESIS.md).
