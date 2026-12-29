# Seasonal baselines, multiscale shifts, and matched-date associations

These local Python/standard-library methods take already verified GHCN-Daily
snapshots from the Vault. The original observations are never deleted, replaced,
or labeled with an assumed cause. Results are deterministic, content-addressed
research artifacts, not public warnings or calibrated probabilities.

## Seasonal and shift analysis

```sh
python -m terramind --vault /path/to/vault analyze-temporal SNAPSHOT TMAX \
  --years 10 --radius 15 --min-years 3 --scales 7 30 --reference-days 90
python -m terramind --vault /path/to/vault manifest TEMPORAL_ADDRESS
python -m terramind --vault /path/to/vault replay-temporal TEMPORAL_ADDRESS
```

For each eligible observation, compare with the same seasonal calendar
neighborhood (plus/minus radius days) in earlier calendar years ONLY, using a
circular 366-slot reference calendar so leap years do not shift later months.
Require at least 70% coverage of the seasonal neighborhood per contributing
year and at least the requested number of years. Pool eligible analogs for a
median and MAD. Report support, residual, scale, score and exploratory
candidate status. Zero MAD yields no numerical score; differing values are
separately identified. Missing/flagged/unknown-unit records are counted, not
imputed. Record all eligible dates, including insufficient-history dates.

For each duration, compare the median of recent seasonal residuals against
the median and MAD of a separate, immediately preceding reference window.
Calendar intervals do not overlap; each must be at least 70% observed.
A 7-day recent period and 90-day reference therefore cannot accidentally
become 7 or 90 observations spread across months. Shift scores are descriptive
and overlapping windows are not independent tests. Historical archives may
have been revised; a retrospective backtest is not proof that these data
were available in real time on a historical date.

## First cross-observation-stream comparison

```sh
python -m terramind --vault /path/to/vault associate-temporal LEFT_ADDRESS RIGHT_ADDRESS \
  --start 2000-01-01 --split 2020-01-01 --end 2026-01-01 --minimum 60
python -m terramind --vault /path/to/vault replay-temporal ASSOCIATION_ADDRESS
```

Compare residuals from distinct station identifiers, matched by their exact
reported calendar date. Dates are not exact overlapping observation intervals;
station metadata is a catalog snapshot, not proof of historical co-location.
No interpolation, automatic lag search, or cherry-picked time windows.
The earlier interval is [start, split); the holdout is [split, end).
Each reports matched and unmatched counts, interval length, and Spearman rank
association with average tied ranks, or null on insufficient support or a
constant series. Archive the exact paired values so another researcher can
challenge the analysis. These first comparisons use two GHCN stations
with a common provider, not two independently verified measurement products.
They cannot establish a causal relationship or a discovery; unknown measurement
timing, station changes, missingness, serial dependence and multiple testing
need explicit evaluation before inference.

## Remaining work

Heterogeneous source joins require explicit overlapping spatial and temporal
support (not nearest-date guessing), compatible sampling/calibration, and
independent evaluation. Baseline scoring needs prospective and geographic
holdouts, calibrated uncertainty and false-positive checks. Phase 1 remains open.
