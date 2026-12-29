# Initial Barsack validation

These are real public NOAA GHCN-Daily observations, downloaded on 2026-12-29 UTC. This is software/data-ingestion validation, not a trained AI or hazard prediction result.

The source version was verified unchanged at both ends of the download sequence: `3.35-upd-2026122718`. Original observations were stored locally, not committed to this repository. The pipeline retained missing and flagged records and reproduced the same snapshot address from archived inputs for each station.

| Station ID | Region | Daily element records (including missing) | Missing | Provider flagged | Snapshot SHA-256 |
| --- | --- | ---: | ---: | ---: | --- |
| JA000047662 | Tokyo | 106415 | 11782 | 61 | 49cc30219c3a5e23d615f39a85e19daa92f43b92a5212c51ee2d4294d727a496 |
| BR000083743 | Rio de Janeiro | 15891 | 9969 | 2 | 5e29f0c0ed7cad537c24db5693d74c2bf7c968cd7e440c1b06d06925a7068252 |
| KEM00063741 | Nairobi | 40194 | 15845 | 7 | 6300e2e65ab6e08e207968f8309696a33bc0321d2a0c15305dbe3878944c1406 |
| IC000004030 | Reykjavik | 111653 | 5132 | 1 | a0c198847b086e73f061c32f6bf4c88c4b5ff91f3a0adc03bf64a37eeb76574b |

Total: 274,153 daily element records; 231,425 nonmissing. Records count individual elements and dates, not independent measurements or distinct days. Provider flags and missing counts can overlap.

The provider dataset is periodically revised. A later fresh download will not necessarily recreate these exact snapshots; exact replay requires the original source bytes. Snapshot addresses above are evidence from this development run, not independently audited public artifacts.

The offline unit suite checks record parsing, recovery detection, missingness, provenance, deterministic replay, node portability, unexpected data and immutable content integrity. Its synthetic fixtures are only tests of software behavior.

No cloud hosting has been deployed; no hardware outside the development environment was verified; no model has been trained.

## Native C++ Harvester and Python parity (2026-12-29)

The integrated native path was exercised against the same four publicly
available GHCN stations. The Tokyo/Rio run used the native executable followed
by Python ingest; the Nairobi/Reykjavik run used the public
`fetch-ghcn-native` CLI. In both runs, the independently downloaded before/after
version files matched. Every derived snapshot was verified and replayed to its
identical content address. This is another acquisition of the same report
version, not 274,153 additional independent observations.

| Station | Native-derived snapshot SHA-256 | Daily element records |
| --- | --- | ---: |
| JA000047662 | faf3adb0506a82293650a64d0d7b9afca509b60c27cbf51fbfef4a7b27fb579e | 106415 |
| BR000083743 | 09c96bdc5f7455fcf91698b41a94765e1ea933c556c45312fd741fc182139312 | 15891 |
| KEM00063741 | a51cd4d18cf74db57352780720090da7ca1d5cab4f3c0d7d6f5d859fb27d936c | 40194 |
| IC000004030 | db7039cf1bf51666f28dc78cce93c2dc24d88adf3e8a0c1e10544c5ae1bf42ef | 111653 |

Local Linux build and 26 tests pass (13 foundation + 13 native integration):
cross-language canonical byte parity, duplicate acquisition history, existing
blob corruption refusal, expected checksum mismatch, shared quota even for
unknown-length concurrent downloads, per-object limit, exclusive writer lock,
HTTP error/partial/truncated/redirect refusal, TLS via a test-local trust root,
actual mid-transfer process kill followed by clean restart, and native source
version bracketing plus snapshot replay. Test-local HTTPS serves only isolated
fixtures, not measured data. Live NOAA verification is separate. Native
Windows, actual SDR hardware, authenticated satellite downloads, durable queued
jobs, and validated Range resume were not covered by that earlier test run.

## Durable queue and verified Range restart (2026-12-29)

Local Linux build: **37/37 tests**. Additional checks cover persisted queue
deduplication/repeat, request checksum corruption, explicit retry, actual
scheduler process kill while its native child owns the inherited lock, crash
window after committed publication, interrupted native download resumption
with exact ETag/Content-Range/length, corrupt prefix restart, changed-server
200 fallback, weak validators and request-ID mismatch. Tests serve bounded
HTTPS fixtures only.

Live evidence (NOAA, with no simulated data):

- Queue acquisition of Tokyo's `JA000047662.dly`, 944,190 bytes, completed in
  one attempt and independently verified. Blob SHA-256
  `fc0d3767b09885b371adc754838dcd44fa9bab4d7795c59bf945db06adcf13f2`.
  A second queue run returned no outstanding work (no duplicate collection).
- A real `ghcnd-stations.txt` transfer was intentionally interrupted after a
  durable prefix of **1,055,710 bytes**. It resumed that exact prefix and
  completed **11,441,526 bytes**. The final SHA-256
  `c0269123866a93632092b211a78aa8263a48ebcf8636e361b80351d1b6822056`
  was identical to the earlier independent full acquisition of the same
  NOAA file. Native acquisition manifest:
  `cb24a6c5ad00379ef805a8230b0879e6ece36b6b68e935adb0b96b536f8e571f`.

The live verification qualifies that NOAA transfer only. It does not certify
every provider's Range behavior, native Windows operation, real SDR hardware,
NASA/Copernicus credentials, or full distributed learning.

## Parallel queue, catalog discovery and exploratory anomaly memory (2026-12-29)

46 tests pass, including durable same-host concurrency, throttle fencing,
authority-bound bearer credentials with local test tokens, bounded catalog
pagination and deduplication, catalog replay, and past-only rolling anomaly
analysis. No generated fixture is treated as a real observation.

Live evidence:

- Parallel queue: Tokyo and Rio station files started at the same UTC second;
  both verified against the earlier byte hashes (944,190 and 140,940 bytes).
- NASA CMR MOD021KM returned 5 real granules across 3 archived pages
  in the specified bounded window. Catalog manifest
  `55c0005340ea71c06a8cc80a5b6dec35b3a1999069208c5bec3b936cffea37d0`.
- Copernicus SENTINEL-2 returned 5 real catalog products across 3 pages.
  Catalog manifest `17856da8b3bec8ea5e200deceb28e9baf8e66d0d2648b815568e38c7d3e54f09`.
  Both indexes replay from the archived original metadata pages.
- Nairobi's real GHCN snapshot (40,194 element records) yielded 13,909 evaluated
  eligible measurements, 60 without sufficient prior history, and 1,425
  exploratory candidate deviations with rolling window 90, min history 20 and
  threshold 4. Analysis manifest
  `3f61f4009dd3ce7dbbb7f6d9072531eb84d507784d8597ed4b7b7a038c9bab08`
  verified and replayed identically. These are not 1,425 discoveries:
  seasonality, data quality, zero-heavy precipitation and repeated tests can
  explain candidate deviations.

NASA and CDSE live catalog queries succeeded. Account-authorized satellite
payload downloads and real optical/radar decoders have not yet been certified.

## Native NOAA satellite observations and spatial-temporal candidates (2026-12-29)

Optional scientific environment: Python 3.12, NumPy 2.3.5, netCDF4 1.7.6,
SciPy 1.17.0 and cftime 1.6.7. **51/51 tests** pass with the optional dependencies.
Tests distinguish packed values, scaling, fill and quality flags; reject
unsafe catalog XML, wrong object keys, grid mismatch and future leakage;
check native adjacency and repeatable replay. Test fixtures remain isolated.

Live public NOAA GOES-19 ABI mesoscale-1 channel 13, July 19 2025,
12:00–12:05 UTC:

- Catalog archive `7dbf3036089c47571cb8842da5671f2e74bd0881205333453dd4661356b10e8b`
  replayed from 3 real listing pages; six native products queued and downloaded.
- Each 500×500 scene supplied 250,000 grid samples (1,500,000 total across
  six aligned frames), all quality-good and unmasked for this chosen subset.
  Original NetCDF4 bytes, packed samples, flags, physical radiance, metadata
  and native coordinate arrays archived; all six decoded raster snapshots
  independently replayed to their identical addresses.
- Target raster `d533b8e1b8c69c98bfaf1ba26df8bd7ab84d4829bb38981fd75ba084949e78ae`
  analyzed using only the five prior frames. The exploratory temporal baseline
  marked 45,973 candidate pixels, including 18,945 zero-dispersion deviations,
  grouped into 23,971 four-neighbor components. Analysis manifest
  `e2517b449826906fad53b49b3861466812f9376779e3ba487d857d8ec3849a4d`
  verified and replayed byte-identically. These are algorithm outputs, not
  independent discoveries, classified weather events, or safety predictions.

No restricted satellite account credentials were used. NASA/CDSE authenticated
payloads and independent scientific validation remain outstanding.

## Seasonality, multiscale shifts and matched-date station streams (2026-12-29)

Reused verified original NOAA GHCN-Daily snapshot bytes (no synthetic source
observations). Selected daily maximum temperature, TMAX, using the fixed
10-year lookback, ±15 calendar-day neighborhood, at least 3 qualifying years,
7- and 30-day recent windows and a disjoint 90-day reference.

| Station | Eligible days | Seasonal baseline evaluated | Seasonal candidates | Shift windows evaluated | Shift candidates |
| --- | ---: | ---: | ---: | ---: | ---: |
| Nairobi | 4,844 | 1,971 | 5 | 1,382 | 0 |
| Reykjavik | 28,428 | 27,333 | 47 | 54,505 | 8 |
| Tokyo | 23,696 | 22,602 | 28 | 44,438 | 5 |

These 51,906 evaluated daily observations and 100,325 window evaluations are
not independent samples. The three temporal artifact addresses are
`1029bee56531dca4765f63b977e0f8a421ede95055780f8d19ce070608d91966`,
`283066c55af09833db86499ec5e2d425badacd24c88ef4b4326a927d93759e53` and
`904f33ae2d140ea8a333ebc7401e41a146c5232e6440d3144a3c4fd50ad926a9`.

Fixed association intervals [2000-01-01, 2020-01-01) and [2020-01-01, 2026-01-01):

- Nairobi/Reykjavik: 607 earlier matched dates (Spearman −0.0092);
  only 2 holdout matched dates, correctly withheld the holdout score.
  Manifest `d76d4b612cd11c893143a93b98505c26e7da24caf6e3581f9fb93f11156189b1`.
- Tokyo/Reykjavik: 5,840 earlier matched dates (−0.0368) and 180 holdout
  matched dates (−0.2865), with 2,012 Reykjavik-only holdout dates.
  Manifest `edc2f9e46246227bf0f8163aa7229aca87c9c96d66097cd018637aa50640eb28`.

No persistent, independently validated association or scientific law is
established; sparse holdout coverage and common provider matter. Exact daily
date alignment is not validated simultaneity or geographic overlap.

## Heterogeneous GOES ABI + GLM scene context (2026-12-29)

Reused the six real aligned NOAA GOES-19 ABI C13 mesoscale scenes.
Discovered 18 actual GLM L2 LCFA files on the same public platform during
2025-07-19 12:00–12:06 UTC, archived catalog pages and fetched all 18 using the
native durable Harvester. Catalog address:
`250030d01f909291de4818dc543ff2e16623d22083a5a57a4742c0386832970c`.

GLM decoder produced 4,955 product-local flash records, 4,611 usable and
344 excluded by native quality or validity rules. Exact contained-interval
matching to the six ABI scenes excluded 4,108 usable records outside scan
times and 498 outside the nominal native scene footprint. Five records
matched good-quality radiance cells (not five discoveries). The independent
PROJ 3.7.2 Python binding check on 4,611 usable centroids agreed within
9.53e-15 radians for the nominal ellipsoid transformation. It does not
certify GLM cloud-height/parallax or exact per-pixel scan timing.

Scene-context address:
`3c6b0cf27accfaff666bab01f1fe215455d6a8455fceebcfc03ee1ec0c5b3c42`.

## CHALLENGER: solar astronomy and internal Earth evidence (2026-12-29)

Actual native Harvester acquisitions (no simulated observation files):
- WDC-SILSO daily total sunspot V2 from Royal Observatory of Belgium,
  Brussels, DOI 10.24414/qnza-ac80; CC BY-NC 4.0 noncommercial research.
  2,899,590 source bytes; 76,305 daily rows, 72,905 eligible and
  3,400 provisional or unavailable/invalid.
  Acquisition `f132fef5d7cd72e6cbd4421de44b245d1fc71412d951b0c01a465ee8546183b3`,
  series `dc0532938cfed1cfc7de7aece957022218bf1d5880460215a6b96b6c72e6c889`.
- Natural Resources Canada / DRAO solar flux archive, 2,207,387 source bytes.
  8,071 nominal 20:00 UTC reporting dates, 8,055 usable and 16 ambiguous
  duplicate-timestamp dates excluded. Acquisition
  `73ae78a1e9e074dd4357fb5d27d9ed013e65b4c0fd36a46bd621515d2963ba3d`,
  series `5fad88c66e2b83721ea896d9e830dea9951d313fa5d5ead025100259af2ddbd4`.
  Provider data terms remain distinct from source-code licensing.

Solar plan `f06c57c7f7fc65641e435838c1ffe0dfce6e0dfa337e4ec2787baeed4e8c4234`
with fixed dates [2005,2018), [2018,2026) and shifts −180, −90, +90, +180 days.
Native source files and derived series replayed before scoring. 4,286 shared
earlier dates (97.7% interior support); 2,408 later dates (94.0%). Rank
correlation of levels: 0.9330 / 0.9505; consecutive-day changes: 0.3665 /
0.4097. The strongest absolute level-shift controls were 0.7416 / 0.8456;
the level margins were 0.1915 / 0.1049. All 13 earlier and 8 holdout qualifying
annual blocks retained positive signs for both scores. Verdict:
`survives_registered_checks`, report
`86bc4faa9bfe97488f8193eda3909092d144ea24b46e4aaff00c77e0d3c412e4`.
This validates mechanics against a known association, not a novel solar law.

Earth self-challenge: the earlier exploratory Tokyo/Reykjavik negative
temperature residual association was re-evaluated with shifted controls,
first differences, and year stability. Only 5,137 of 6,944 earlier interior
days and 78 of 1,831 holdout days had common control support; earlier level
rho = −0.0417 and difference rho = +0.0109. The earlier effect and controls
failed the declared criteria; the holdout did not have enough support.
Verdict `insufficient_evidence`, report
`1fee985a5238899ff98aa451ce71d8e3097988a410e9671ce3befa8d54598be7`.
Both exact report addresses reproduced, including independent source replay.
No global weather explanation or hazard prediction is established.

## GENESIS — real Kepler repeating dimming benchmark (2026-12-29)

Public MAST nominal long-cadence data, KIC 11446443. Target deliberately
selected as known TrES-2 benchmark, not a new discovery. NASA's catalog
(https://exoplanetarchive.ipac.caltech.edu/overview/KIC%2011446443) was not
used as an input to period search.

- Training Q2: 4,354 native rows, 3,515 quality-eligible PDC samples.
  Primary original bytes (466,560) and official S3 mirror matched SHA-256
  `6d41c0b2a8784c922789c5ceb53258b795d7b220c6026ff514d86c81dde65e83`.
  Decoded curve `ee5d44dcadce574fec77379f888b736dad7be44147233086b12041b7fb3d68d0`.
- Coarse and refined BLS search generated a **2.470599475-day** periodic
  dimming candidate, duration 0.06 days, depth fraction 0.0109209.
  Alternatives include half/double/triple periods. Hypothesis frozen before
  acquiring the later quarters:
  `30af1a19fa7b24a70f4dfd740deca778b92b277170df8ab57c2b39914e69c013`.
- Two subsequently acquired holdouts: Q3 (4,370 rows, 3,387 usable PDC/SAP)
  and Q5 (4,634 rows, 3,758 usable PDC/SAP). Source/mirror copies of each
  file were byte-identical. Decoded manifests
  `60c9972639f57ac5eb9f8b3ca1a6d708cbe9f1ec5dba169c2c19139f5bb89c49`,
  `3c267670fe0181ba89aefdcbb9339d3b7dc51c938ddcdcd177b84d56d1035296`.
- At the frozen ephemeris, 31 Q3 and 36 Q5 events had adequate support;
  these are 67 distinct event windows across the two quarters, not 134
  independent SAP/PDC detections. All supported windows had positive
  estimated depths. Median depths approximately 1.14%–1.15%, versus
  shifted-phase controls below 0.002% absolute. Odd/even diagnostics
  satisfied the specified criteria. Added an explicit minimum coverage
  safeguard during engineering review after initial evaluation; the same
  fixed candidate passed it as well. Final descriptive verdict
  `survives_registered_checks`, report
  `88a4d639e9b639712d36765ba40426dcd94d7ed7c331c65b48370fde587e2d4f`.

Provider FITS CHECKSUM failures in LIGHTCURVE/APERTURE remain explicitly
recorded (primary passes; DATASUM absent); exact official mirror byte
agreement is not a valid provider checksum or an independent observation.
The example reacquires a known signal. It does not certify exoplanet
discovery, statistical confidence, or GENESIS Phase 2 completion.

## DREAM — automatic model generation and competing evidence (2026-12-29)

DREAM applies a fixed candidate grammar to two real targets; no generated
observation values enter these experiments.

**Known TrES-2 benchmark:** reuse native Kepler Q2, Q3 and Q5 data from
GENESIS. Fitting prefix 2,445 samples, internal validation 1,070. Generated
18 models (constant, linear, harmonic and dimming); validation selects
a dimming box with period 2.4705262 days, 0.06-day duration. An independently
replayed challenge on later calibrated prefixes and evaluation suffixes
finds the frozen selected model beats simple and phase-shift controls on
both SAP and PDC, with no materially better competing frozen model.
It estimates relative RMSE improvements over best simple baseline of
67.7% / 24.4% (Q3 PDC/SAP), 51.8% / 9.8% (Q5 PDC/SAP).
Coverage 77.8% and 83.0%; 12,320 evaluation-prediction rows across the
two processing channels, not independent observations.
Proposal `785b367a0aa24ab33a44c0eaa2e511bb3e74ac54fe6431e4edbb0893b2e3b523`;
report `20bf140fe2ce9bc41e8880cfdc8e5c9f5f352acd1805d1dca2da380547826957`,
verdict `survives_registered_checks`.

**Distant AGN KIC 9650712:** native MAST Q11, Q12 and Q13 FITS files
acquired alongside their byte-identical public S3 archive copies.
4,754, 4,044 and 4,421 native rows (13,219 total). Failed provider FITS
checksum cards remain recorded. Q11 SAP used for proposal: 2,724 fit,
988 internal validation samples. 15 valid candidates and 3 rejected
candidates. The simple linear model won internal validation; no
short periodic alternative was selected. Q12 and Q13 acquired after
the proposal was frozen. The selected linear model itself failed the
Q13 holdout comparison; e.g., Q13 PDC selected RMSE 0.05782 vs a
constant model 0.01755. DREAM records `nonperiodic_selection_challenged`
instead of forcing a periodic law or choosing a new winner on the holdout.
Decoded source manifests
`db800c09538520e862c3a5f7bca1dccafdd0ff15de9e9b8ad1d6f79aabc3b561`,
`fa685c59ca214b98d182b4eaf5e353e99602f8715e3b46b9c89896b70965b716`,
`9da3e2cf778027b70ff9ac0a8b008fff8f1b5c5f2bff7172fe9f0cd85455d678`.
Proposal `9247c43f7dab83ecfdb716121c355f2ced4294abb2a42ae34e8bb1199ac3db0c`;
final report `a1761844a32db063e9863435cc5075ee456528d94c59d571df43d0e59d2bd3d6`.
This bounded 0.2–15 day nominal-photometry experiment is not a
refutation of the published proposed ~44-day QPO, nor a new AGN
physical explanation. Further independent data and red-noise-aware
evaluation are needed.

## ORACLE — retrospective and prospective forecasts (2026-12-29)

Four models compared on direct 1/7/30-day horizons; fixed fit 2005–2014,
selection 2014–2017, calibration 2017–2020, evaluation 2020–2026
(half-open date intervals; target cannot cross its partition).

**Solar radio flux (NRCan DRAO):** selected persistence at 1 day and ridge at
7 and 30 days. Fixed selected point MAE (sfu) vs persistence:
5.79 vs 5.79, 17.70 vs 19.79, 18.91 vs 20.30, respectively.
The fixed nominal 90% intervals covered only 45.1%, 50.4%, 47.8%.
This is real counterevidence caused by a shifting regime, not hidden
or omitted. An exploratory rolling resolved-error adaptation on the same
history improved empirical coverage to 85.8%, 83.9%, 84.2%, still short
of nominal. No independent certification or causal claim.
Model `9c48b00ce4c3797f840ef73a359091b0f03a058a847ebf12da953d4420a9717d`;
fixed evaluation `15435de3f53c64332ccbb98c79d5f89645f1c2e69b275ad8190d22c243d39f93`;
adaptive evaluation `4f970951568ff50ba8de80f184a8130eb6629dee78c3bd726a824188c8e3c9c2`.

**Reykjavik GHCN TMAX:** selected ridge for all three horizons. Evaluation
on 2,189 / 2,183 / 2,160 matched historical origins. MAE in degrees C:
1.562 / 2.378 / 2.609 versus persistence 1.652 / 2.927 / 3.730.
Adaptive empirical interval coverage: 90.0% / 89.0% / 88.9%.
Model `ed15ea555b34ad51b72325e4bab6219530e264ecf340e8e0a86bbfe434b7c5a1`;
evaluation `32878969efd9dc2fa46a5d1989b8a827829e84723ae11f506e2c08a3e975f6a1`.
This is a retrospective station benchmark, not a public weather or hazard
forecast certification.

### Timestamped solar radio predictions

Original source available before issuance, latest eligible observation
2026-12-28. Fixed interval issuance 2026-12-29 08:22:36 UTC,
`f2722991050514b4e8c0c32b6ab95413498abaab821db81277b47cfca11a762b`.
Rolling exploratory issuance 08:23:23 UTC,
`42eea6859d3c7e4d0be033d2c736cd3792b9f83e9bfa67c2903535478fdc542b`.
Both manifests are included verbatim in examples/oracle. Prediction
targets and adapted intervals (sfu), before subsequent measurements:

| Target 20:00 UTC | Point | Nominal interval (uncertified) |
|---|---:|---:|
| 2026-12-29 | 101.90 | 89.10–114.70 |
| 2027-01-04 | 102.21 | 59.38–145.03 |
| 2027-01-27 | 102.54 | 58.64–146.44 |

These are experimental forecasts, not safety alerts, and outcome scores
are not available yet. Reconcile against later verified native NRCan
archives; do not change the already issued predictions or retrospectively
modify thresholds. Preserve both original and adaptive comparisons.

## GENESIS symbolic formula invention (2026-12-29)

Both benchmarks use actual archived observations and chronological fit
2005–2014, selection 2014–2020, later 2020–2026. Source derivatives replay
before each search and challenge. Fixed bounded grammar: max 7 nodes per
tree, beam 12, sparse combinations, complexity penalty 0.005.

**Optical sunspots → NRCan adjusted solar radio flux (same calendar date):**
3,267 fitting and 2,175 selection dates, 4,342 distinct formula trials,
103 rejected numerical/rank/domain candidates, 101 eligible finalists.
Machine-generated selected equation (rounded):

`F_sfu = 91.818427 + 12.231472 × (x0 + xmed)`

where `x0=(sunspot_count−41.7777778)/42.8397640` and
`xmed=(trailing_sunspot_median−41.1254974)/41.4724345`.
Selection MAE 7.799 sfu. At 1,978 common later dates (98.65%),
the selected formula's MAE was 16.309 sfu versus simple affine 17.599,
but prior-day target persistence 5.958. The formula does not beat
the strongest baseline: verdict `criteria_not_met`. The equation
is an empirical candidate, not a proposed new solar law.
Proposal `582f18aa496fee635a1da50338c35c014e3f431d431ed0ec821b97cbbbc3fcf6`;
challenge `c6e7acb84d151a5725ce299bbda4203675189e7d744f2409eb801cbdcdaa2c0c`.

**Reykjavik GHCN Tmin → Tmax (same date, same station):** independent
variables from one archived station snapshot, not two independent
instruments. 3,287 fit and 2,191 selection dates, 4,304 distinct trials,
107 rejected, 101 finalists. Complexity-aware selection chose the
simple affine formula `Tmax_degC = 8.4210222 + 4.7993731 × x0`,
where `x0=(Tmin−2.9480377)/5.1405196`. On 2,005 later shared dates,
MAE 1.678 °C versus prior-day persistence 1.638 °C. Verdict
`no_complex_formula_selected`; more complex equations were not forced
into acceptance.
Proposal `a9a4cf508544f3bd08687eea46690842b2fbc0f5984903eb8d13dff296e0d18e`;
challenge `e0ea331aa6b7fc962d67cfcd28fbd037dc8abc65e8296552c543e29dc016500b`.

Controlled test fixtures also verify recovery of a nonlinear quadratic
formula, syntax canonicalization, protected numeric operations, abstention,
and no lookahead. Not claimed as an empirical discovery.

## EVOLUTION — actual candidate version rejection (2026-12-29)

Reykjavik GHCN daily TMAX incumbent is the earlier ORACLE model
`ed15ea555b34ad51b72325e4bab6219530e264ecf340e8e0a86bbfe434b7c5a1`.
Retrained candidate on 2015–2021 fitting, 2021–2023 selection,
2023–2026 calibration; candidate
`9e5151c04f0c3c02709c5208e0ed13da5550b650b40d52443cc7efc657b30bfb`.
Later comparison [2026-01-01, 2026-11-01), never used in the previous
ORACLE benchmark [2020,2026). Both models independently replayed on
original observations. Fixed 2% MAE gain required across all horizons.

| Horizon | Matched | Incumbent MAE °C | Candidate MAE °C | Persistence MAE °C |
| --- | ---: | ---: | ---: | ---: |
| 1 day | 303 | 1.464 | 1.473 | 1.546 |
| 7 days | 297 | 2.247 | 2.252 | 2.592 |
| 30 days | 274 | 2.204 | 2.184 | 3.588 |

Interval score, coverage, half-interval and persistence criteria pass, but
the required 2% MAE gain is not met by any horizon. Verdict: reject.
Assessment `978efb0351ff6adab13608dc24d5489e5b3a463431d8f85964530a7074d66c25`.
Applied to a dedicated local research registry, initialization event
`12757e6fcdf3ca76ba5f3b55c03c1923fb863920b6652e52501fc2809db17136`,
then reject event
`fbc9b9c241f6c2a2b591a69216c5b2fe420af01a661b12d3910f80cf72deeea5`.
The active model remained the incumbent; later training alone was not
enough to replace it. Controlled synthetic changing-regime tests verified
a real qualifying promotion and append-only rollback, stale-head fencing,
interval reuse prevention, insufficient-evidence rejection and immutable
SQLite event triggers. Fixtures are not empirical observations. No
production model or deployment changed.

## Wide DREAM and cold CHALLENGER (2026-12-29)

Real active galaxy KIC 9650712, previously archived native Kepler Q11
training and Q12/Q13 later observations. Search seed 1729, 1,200
syntax-distinct generated mathematical candidates, including 477
mutations, up to ten terms and 87 observed tree nodes. Fifty candidates
contained sin/exp/log in the same tree; 17 contained all three along a
nested path, including two explicit log → exp → sin paths. Sixty separate
conceptual physical questions are stored as untested speculation, with
required additional evidence.

Proposal `e0e611c2351684f1d8393f04a6a57a0f18ce831c3e7ea20bca1a6513a9e12e82`.
Of 1,200 trials, 614 fitted; 586 failed numeric/domain/degeneracy checks.
Cold screen evaluated every candidate on the chronological later suffix:
586 invalid fits, one invalid validation domain, 561 failed the strongest
baseline, 52 passed screening. Only the three highest ranked
screen-passers were shortlisted; the other 49 were not tested on the
later quarters. Screen
`033b9fdc4d53b759f95d63d27db3a827f0d35a58d984c8a60281b2c7496c4ca4`.
All three finalists failed at least one of the required later-quarter
checks (in fact all 12 finalist/quarter/channel combinations challenged).
Confirmation `d217bb9c71462cfee4ac34b8db3a2443461b7129c70979186cef532b56cf1a8f`.
Verdict `no_confirmed_candidate`. Zero survivors is a valid result and
does not contradict the separate published ~44-day hypothesis outside
the bounded period search. No new physical explanation is established.

## Distributed evidence exchange — two isolated node Vaults (2026-12-29)

Independent Ed25519 identities, explicitly signed and selected Reykjavik
GHCN daily seasonal-temporal analysis, real local direct HTTP loopback
pull into a fresh second Vault. The sender and receiver identities
differed; no signing key or active-model registry was exported.
Root `283066c55af09833db86499ec5e2d425badacd24c88ef4b4326a927d93759e53`,
signed bundle `c334f4a05980bf2d2316cec6ea9374c2c9d5537dcefcc3be59d09eee8acf3542`,
receipt blob
`eb1497ee1d407d2b517009ddb2dc7244d14512299d68592f52f5fd0ee4c781a9`.
11 members and 75,070,881 payload bytes (actual archived NOAA inputs and
derived evidence, no raw content committed). After shutting the sending
server down, receiver replayed the root to precisely its identical address.
The source terms acknowledgement in this local test is not public
redistribution authorization.

Controlled tests reject wrong trust pins, invalid signatures, modified
objects, injected extra members, path traversal, private source URL
credentials, missing noncommercial acknowledgement, and unsecured
network-facing serving. Duplicate valid imports preserve the same
receipt and immutable content. Local transport is verified;
WAN/TLS deployment and independent-node consensus are not yet certified.
