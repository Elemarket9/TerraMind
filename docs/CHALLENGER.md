# CHALLENGER: arguments must be reproducible and falsifiable

TerraMind should challenge its own findings rather than defend a conclusion
at all costs. The first working CHALLENGER protocol tests daily rank
associations using exact source replay, chronological separation, shared
support, first differences, shifted-date controls and year-by-year stability.
It publishes supporting and challenging results together, including failures.
No result is silently deleted.

## Protocol and execution

The JSON plans in [examples/challenger](../examples/challenger) specify the
measured series, date boundaries, direction, required coverage, effect-size
thresholds, control date shifts, and annual stability criteria.
The solar plan parameters were written and locally hashed before inspecting
the two acquired datasets; the Earth plan is explicitly exploratory because
previous results were available. A local immutable hash is not a trusted
third-party registration timestamp and retrospective archived observations
must not be described as prospective validation.

```sh
python -m terramind register-challenge examples/challenger/solar.json
python -m terramind challenge PLAN_SHA LEFT_SERIES_SHA RIGHT_SERIES_SHA
python -m terramind manifest REPORT_SHA
python -m terramind replay-challenge REPORT_SHA
```

- Independently rebuild the derivatives from original archived data before
  challenge scoring. For GHCN temporal inputs replay both the original
  station decoding and the seasonal analysis; for solar replay the native
  source decoder. A newly fabricated derived hash cannot pass this step.
- Keep earlier and holdout calendar intervals disjoint. Require both the
  current day and previous day to be eligible for each series, including
  every registered shifted control. This creates common support; lack
  of data or gaps cannot become fabricated zero or be bridged by a change.
- Compare observed Spearman rank association with rank association of
  consecutive-day differences, challenging a relationship caused only by
  slow trends. Report association for both levels and differences on the
  same days.
- Compare both against predeclared positive and negative calendar shifts.
  Control intervals never cross the partition boundary; a claimed effect
  must exceed the largest absolute control association by its fixed margin.
  A high shifted control is counterevidence rather than something to hide.
- Report sign stability within qualifying calendar-year blocks, and required
  coverage and counts. Report full comparison inputs in a content-addressed
  local support artifact for another researcher.
- Verdicts: `survives_registered_checks`, `criteria_not_met`,
  or `insufficient_evidence`. Insufficiency takes precedence over a failed
  threshold, while all failed individual tests remain visible. No result
  becomes a "new law" automatically.

These are descriptive research gates, not formal hypothesis-test p-values.
Shift controls and annual blocks do not guarantee independence; common
support may be selective, autocorrelation matters, and repeated experiments
require an explicit multiple-comparison and prospective evaluation plan.
The scores do not establish causality or calibrated warning accuracy.

## Beyond Earth: two solar observation modalities

This is one concrete astronomical benchmark, not a claim to have explored
all space or mined scientific laws. TerraMind ingests the optical international
sunspot count index and independently measured solar 10.7 cm radio flux.
Both describe the Sun, but neither is an unprocessed detector signal.

The fixed solar experiment uses the definitive WDC-SILSO daily total number
and unique 20:00 UTC NRCan adjusted flux (the provider corrects Earth-Sun
distance for solar studies). It excludes provisional, missing, invalid,
and ambiguous timestamp records instead of picking a convenient value.
It preserves original full files alongside selected derived daily rows.
Daily labels do not guarantee identical measurement instants.

Acquire locally through the C++ Harvester:

```sh
python -m terramind queue-add https://www.sidc.be/SILSO/DATA/SN_d_tot_V2.0.csv --provider WDC-SILSO --version SN-V2.0 --format csv --rights CC-BY-NC-4.0 --level daily-derived --max-bytes 10000000
python -m terramind queue-add https://www.spaceweather.gc.ca/solar_flux_data/daily_flux_values/fluxtable.txt --provider NRCan-DRAO --version public-archive --format text --rights review-NRCan-data-terms --level measured-flux --max-bytes 10000000
python -m terramind queue-run --concurrency 2 --per-host 1
python -m terramind decode-solar ACQUISITION_SHA
python -m terramind replay-solar SERIES_SHA
```

Source credit: **WDC-SILSO, Royal Observatory of Belgium, Brussels,
DOI [10.24414/qnza-ac80](https://doi.org/10.24414/qnza-ac80)**.
[SILSO data format and CC BY-NC 4.0 terms](https://www.sidc.be/index.php/SILSO/infosndtot).
Use these data for noncommercial research only, attribute and note changes;
the Apache-2.0 code license does not relicense third-party data.
Radio flux: **Natural Resources Canada / Dominion Radio Astrophysical
Observatory**, [measurement archive](https://www.spaceweather.gc.ca/forecast-prevision/solar-solaire/solarflux/sx-5-en.php)
and [measurement definitions](https://www.spaceweather.gc.ca/forecast-prevision/solar-solaire/solarflux/sx-3-en.php).
Review data terms before redistribution. None of the measurement files or
derived observation rows are committed to Git. Aggregated metrics and
source credits are included for reproducibility, not commercial datasets.

The solar benchmark establishes a known kind of relationship as a sanity
check, not a novel discovery. It cannot be used as evidence that solar
activity causes a specific terrestrial anomaly, earthquake, illness or flood.
Future extra-solar and planetary data must have explicit physical observables,
time/space compatibility, and their own experimental controls. Phase 5 is
not complete simply because the first solar benchmark runs.
