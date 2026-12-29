# ORACLE — forecast registry, uncertainty and scoring

An honest intelligence must record a forecast before the observation occurs,
and make all failures visible. This first daily forecasting engine uses
explicit chronological fit, model selection, interval calibration and
later evaluation boundaries. It does not issue safety-critical warnings.
The public code and example forecast artifacts contain no bulk raw
observations or secrets.

## Model protocol

For each direct 1-, 7- or 30-day horizon, compare four models on common support:

- Persistence: latest eligible daily value.
- Trailing median: recent calendar-day observations.
- Seasonal analog: median of valid previous-year analog days for the
  target date, only when those observations predate the forecast origin.
- Direct ridge regression: fit future change relative to persistence from
  fixed past lag differences, trailing median and yearly analog. Exact
  dates only; no bridging missing days, no target-dependent features.
  Coefficients and normalization are learned only in the fitting interval.

Model selection uses MAE on a disjoint following interval, not the final
evaluation interval. Residual interval calibration uses yet another
following interval and a finite-sample split-conformal order statistic.
This is a nominal interval construction: serial dependence and changing
regimes invalidate unconditional coverage guarantees. The fixed later
rolling-origin evaluation retains every common-support prediction and
reports MAE, RMSE, bias, empirical coverage, mean interval width and mean
interval score for all four models. It cannot change the selected point
forecast model.

The first solar experiment showed severe fixed interval undercoverage
during a later regime. Instead of claiming 90% accuracy, ORACLE preserves
the failure and adds an adaptive option using the most recent 365
calendar days of **already resolved target errors**. An outcome arriving
after a prediction origin cannot affect that origin's interval. At least
180 resolved errors are needed; otherwise the adaptive method abstains.
This is a post-review engineering adaptation, so improved scores on the
same historical period are exploratory, not independent certification.

## Run locally

Use optional NumPy in requirements-astronomy.txt. Daily solar source
artifacts are created by [CHALLENGER](CHALLENGER.md); native GHCN daily
snapshots by the existing Barsack adapter. Source derivatives are
independently replayed before use.

```sh
python -m terramind oracle-fit DAILY_SERIES --fit-start 2005-01-01 --fit-end 2014-01-01 --selection-end 2017-01-01 --calibration-end 2020-01-01
python -m terramind oracle-evaluate MODEL DAILY_SERIES --end 2026-01-01
python -m terramind oracle-evaluate MODEL DAILY_SERIES --end 2026-01-01 --rolling-days 365
python -m terramind oracle-issue MODEL RECENT_NATIVE_SERIES --rolling-days 365
python -m terramind oracle-resolve ISSUANCE NEWER_NATIVE_SERIES
python -m terramind replay-oracle ARTIFACT
```

For GHCN use an explicit `--element TMAX` (or another supported normalized
element). Historical evaluation can reuse a retrospective archive, which
may contain revised observations; report it as a backtest, not a live
prediction. Prospective issuance requires native acquisition timestamps
no later than issuance, recent observations from previous calendar days,
a post-calibration origin, and unknown targets. For the 20:00 UTC solar
radio flux series, the current date can be forecast before 20:00 UTC;
for other daily summaries the current day is excluded. The public issuance
command uses the actual current local UTC clock. An immutable hash alone
does not independently certify the clock; the timestamp of publication
provides additional evidence. Future outcomes are not overwritten into
the original issuance.

## First prospective benchmark

The two [issuing artifacts](../examples/oracle/) record forecasts for
NRCan DRAO adjusted 10.7 cm solar radio flux at 20:00 UTC. The fixed interval
is a documented experimental failure; the later rolling variant is the
one to score separately as an adaptation. **Neither has certified 90%
coverage**; use as research only, not a real-world safety or trading alert.
NRCan measurement definitions:
https://www.spaceweather.gc.ca/forecast-prevision/solar-solaire/solarflux/sx-3-en.php .
The observed data may be revised or absent; score only verified eligible
new native archive records and retain the later acquisition provenance.
