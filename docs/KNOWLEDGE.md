# BARSACK evidence learning, phase 1

BARSACK previously collected measurements and ran separate models. This component
adds persistent knowledge receipts and actual fitted environmental models.
It is **not a general-purpose trained language model or a complete model of Earth**.

## Evidence lanes and competence

The open local engine accepts registered, replayable source artifacts:
NOAA GHCN daily station observations, solar daily series, NOAA coastal water
levels, existing aggregate environmental reports (earthquakes, coastal levels,
buoy temperature, biodiversity), and formally checked or simulated world
reports. It reconstructs the evidence through the existing source adapters
before indexing, deduplicates exact references, groups related evidence by raw
source digest or registered model family, and preserves negative results. It
does not mistake ten thousand seeds of one simulation for independent physical
measurements. Source replay verifies consistency of archived bytes and declared
provenance, not independent authentication of each physical measurement.

The competency inventory includes astronomy, Earth science, ocean science,
ecology, mathematics, physics, general biology and public health. Unknown
competencies remain explicitly unknown; in particular HIV biology and clinical
evidence are **not validated** by this engine. The inventory is extensible in
code but makes no claim to enumerate the universe. Related topics share vetted
research methods only; these links do not establish cross-domain causality.
Abstract biological model receipts are model-relative, not clinical evidence.
No unrestricted crawling, generated-code execution, medical intervention,
or autonomous external actions are part of this component.

## Use

```sh
terramind-learn --vault knowledge coverage
terramind-learn --vault knowledge query hiv_biology
terramind-learn --vault knowledge learn --source-vault observations REPORT_ADDRESS
terramind-learn --vault knowledge scan --source-vault observations --limit 8 --fit
terramind-learn --vault knowledge train --source-vault observations SERIES_ADDRESS
terramind-learn --vault knowledge verify --source-vault observations RECEIPT_ADDRESS
```

The SQLite index persists across restarts. Data and receipts are content-addressed
and remain local. Keep original source Vaults for independent verification; do
not redistribute the source datasets without checking rights. Each scan is
bounded by a persisted hash-prefix cursor, wraps to discover earlier inserted
artifacts, skips integrity-checked indexed artifacts, and defers malformed sources independently
with capped retries. Operators may explicitly inspect/retry individual sources.
Scans do not acquire new network data. There is no automatic merge or deployment
of this phase into the existing workers.

## Actual model learning

For solar daily observations, verified six-minute coastal levels, and
GHCN TMAX, BARSACK fits an exact-rational autoregression and drift model on the
first 60% of the time window, uses the next 20% to choose one, and freezes that
choice before scoring the final 20%. Missing or failed quality observations are
excluded without bridging sampling gaps. CHALLENGER obtains coefficients through
two equivalent covariance formulations and compares independent exact and
floating-point errors. The final candidate must beat both persistence and
training mean by strictly more than 5%, or it is rejected. Insufficient samples
remain unresolved; overlapping previously evaluated holdout intervals do not
count as new evidence. Before a fit, indexed intervals are checked against the
immutable receipt, not trusted solely from mutable SQLite columns. An archive
with zero usable observations remains an evidence gap. Each fitted one-step forecast requires the preceding
observed sample, not a multi-step prospective forecast. Fit reports are
replayable, not evidence of causality or deployment readiness.

A private live-archive replay tested the actual three domain datasets:
NOAA CO-OPS (720 measurements), NRCan daily solar radio flux (8,071 rows), and
GHCN daily maximum temperature (20,000 bounded recent rows). All three fitted
candidates failed the strict holdout gate and were preserved as negative results.
This is genuine fitted-model work against actual observations, not a new law.
Synthetic unit fixtures demonstrate the mechanics, not new scientific evidence.
