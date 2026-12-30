# EAGLE EYE: weak-signal perception

EAGLE EYE notices empirical patterns that single-point thresholds can miss.
It does not claim to see the unobservable, to discover new laws automatically,
or to replace contextual scientific work.

## Run and reproduce

Use immutable, already-decoded Vault source manifests. No extra credentials,
external executable or service are required. Supported adapters:

- GHCN seasonal-residual analysis (daily provider dates; raw snapshot replay).
- WDC-SILSO and NRCan-DRAO solar daily series (date labels, not simultaneous).
- NOAA CO-OPS verified six-minute coastal water-level series.
- NASA MAST Kepler PDC photometry (native cadence, optional astronomy packages;
  single archive only; cross-target alignment is not implemented).

The first two can be compared on reported dates, and different CO-OPS stations
on exact six-minute timestamps. No geographic/causal linkage is implied.
The plan accepts one to four distinct streams on a compatible time axis.

```bash
PLAN=$(python -m terramind --vault /path/to/vault eagle-eye-plan SOURCE_A SOURCE_B)
REPORT=$(python -m terramind --vault /path/to/vault eagle-eye-run "$PLAN")
python -m terramind --vault /path/to/vault eagle-eye-results "$REPORT"
python -m terramind.private_node --vault /path/to/vault eagle-eye-replay "$REPORT"
```

By default, take the common source interval (latest 10,000 ticks at most)
and freeze 40% training, 30% calibration and 30% holdout. Operators may
specify four ordered grid boundaries using `--bounds`: date ordinals for
daily records, ordinal-day times 240 plus six-minute slot for CO-OPS, or
native cadence numbers for Kepler. Partitions and all parameters are immutable
within a plan. Plan/data bytes and source identifiers support offline replay.
A change to parameters requires a new plan, not a revision of old evidence.

## Working algorithms

1. **Multiscale weak-signal integration:** train-only median/MAD, signed sum
   over every complete fixed-size window within disjoint blocks divided by
   square-root window length. Keep maximum across all configured scales
   (default 1, 4, 8). Preserve the winning direction and window, all block
   scores, calibration and holdout coverage. A second past-only adaptive
   baseline challenges slow drift and ordinary nonstationarity. The frozen
   and adaptive maxima must overlap with the same sign and both be rare
   relative to comparable calibration blocks to be candidates. Label a
   coherent weak signal only if no individual standardized reading in its
   block crosses 3 under either baseline. The empirical ranks are descriptive:
   not p-values, FDR control, forecasts or probability of a discovery.
2. **Cross-source lag screen:** scan bounded lags of first differences only
   in training using Spearman rank association and identical matched support.
   Freeze the strongest training lag/direction; evaluate it in calibration
   and holdout against fixed positive and negative time-shift controls outside
   the searched family. Missing ticks are not interpolated. Keep all training
   metrics, rejections, coverage and holdout results. A survivor is a
   retrospective candidate, not independent replication or a causal claim.
3. **Blind-spot memory and handoff:** report observed/expected counts,
   inadequate baselines, unresolved results, and candidate-specific research
   questions, competing explanations and falsifiers for independent CHALLENGER
   work. New observational data is required for real-world validation. Revisit
   archived results using replay or a new immutable plan; never delete failures.

The autonomous service now runs the engine against its existing CO-OPS
acquisition, verifies the stored report from original observations, and
includes a summary in its local discovery dossier. Existing historical
SQLite job rows remain valid; an EAGLE EYE receipt is added only for new
coastal analyses. Unsupported sources are not silently converted to artificial
time series. The offline private CLI also exposes the four plan/run/results/
replay commands.

## Limits and next evidence gates

Other TerraMind laboratories are not automatically measurement modalities:
plant, cellular, mineral, raster and other source adapters need explicit
measurement/time alignment and domain-specific baselines. Additional data
modalities, image pyramids, spectral/coherence methods, prospective testing,
independent instruments and cross-domain simulation validation are next
research milestones. Same-provider or correlated archives are not independent
replication; calibration blocks may themselves be autocorrelated. No automatic
public warnings, diagnoses, external actions, or peer publishing is added.
No source-data rights are changed. Keep provider terms and scientific limits.

## Initial real-observation exercise (2026-12-29)

With actual NOAA CO-OPS station 9414290 (San Francisco, 2026-10-28 through
2026-10-30), 720/720 six-minute readings were usable. The two-baseline screen
found no candidate. Independently replayed WDC-SILSO and NRCan-DRAO daily
archives shared 7,916 date slots, with 7,916 and 7,874 eligible observations
respectively. Twenty-two unusual blocks passed both exploratory rarity screens;
none met the stricter weak-signal label. The best first-difference lag did not
pass the training threshold, so no cross-source relationship was promoted.
These are retrospective observations, not novel discoveries or operational
warnings. Controlled injection tests separately demonstrate that coherent
subthreshold shifts can survive the screen and that a contradictory holdout
rejects a training-only lag. The original provider files are not committed.

## Evidence-first sky surveillance and blind-spot audit

A content hash proves that bytes have not changed, not that a scientific
conclusion is valid. The Vault now recomputes every EAGLE EYE report directly
from its source manifests and frozen plan before accepting it as verified.
Historical report addresses remain unchanged.

Inspect exact missing and unassessed ranges, including the incomplete trailing
holdout block:

```bash
python -m terramind --vault /path/to/vault eagle-eye-blindspots REPORT_HASH
```

A missing or unscored interval is unknown, never evidence of absence.

The sky shortlist takes the existing train-only GENESIS period hypothesis
(up to five independent periodogram peaks), a replayable target-specific KOI
catalog snapshot and two to four distinct, strictly later Kepler quarters.
It challenges **every** frozen peak without re-fitting or ranking by the
holdouts. The independent-of-BLS local-event median test compares PDC and SAP
channels, phase-shifted controls, odd/even event depths, coverage and consistency
on each later quarter. Conservative catalog matching includes 1:2 through
1:4 harmonic aliases. All outcomes, including contradictory or insufficient
data, remain in an immutable report.

```bash
SKY=$(python -m terramind --vault /path/to/vault eagle-eye-sky HYPOTHESIS_HASH KOI_HASH LATER_QUARTER_A LATER_QUARTER_B)
python -m terramind --vault /path/to/vault eagle-eye-sky-results "$SKY"
python -m terramind --vault /path/to/vault verify "$SKY"
```

Only the shortlist already found by the bounded GENESIS search is tested;
this is not an exhaustive sky survey or multi-planet residual search.
Unmatched survivors explicitly require new independent instruments and
astrophysical false-positive tests. Unknown catalog periods block even that
limited unmatched label. PDC/SAP and later Kepler quarters share an instrument
and cannot establish independent planetary confirmation. The report retains
event-row digests and all challenge metrics; original events are recomputable
from the archived observations. The sky workflow is local and operator
initiated; the existing service continues automatic coastal EAGLE EYE work.


## Later-evidence CHALLENGER

Every archived research question can request a fixed later interval. A follow-up
does not search new lags, change the original direction or move its dates after
seeing a result. Inputs must be new measurement bytes from the same scientific
series with the same unit and time axis. The interval cannot overlap the usable
time range of any original archive involved in the question, including data
outside the original analysis window. Cross-archive Kepler timing is not
supported pending separate validation.

```bash
# QUESTION_INDEX is the zero-based index in research_questions.
# START and STOP are immutable grid boundaries, using the original axis.
FOLLOWUP=$(python -m terramind --vault /path/to/vault eagle-followup-plan REPORT QUESTION_INDEX START STOP)
RESULT=$(python -m terramind --vault /path/to/vault eagle-followup-run "$FOLLOWUP" NEW_SOURCE_A NEW_SOURCE_B)
python -m terramind --vault /path/to/vault eagle-followup-results "$RESULT"
python -m terramind.private_node --vault /path/to/vault eagle-followup-replay "$RESULT"
```

A lag candidate is tested in both halves of its new interval against the
original frozen time-shift controls and direction. Insufficient or constant
measurements stay unresolved; conflicting evidence is retained as
`LAG_NOT_SUPPORTED_IN_FOLLOWUP`. A surviving lag is `LAG_REOBSERVED`, not an
independent instrument verification or causality result.

Weak candidate questions test recurrence of the original scale and direction
after a past-only warm-up. Both the original fixed calibration and adaptive
baseline must support the same later window. All tested, missed and rejected
blocks are retained. A lack of recurrence during a sufficiently observed
window is `NO_RECURRENCE_IN_ELIGIBLE_WINDOW`, not proof the original observation
was false. Sparse coverage is `INSUFFICIENT_FOLLOWUP`. Replaying the original
question and new evidence must derive exactly the same result address.
The local registration timestamp is not externally attested; retrospective
follow-up is not prospective proof.

### Autonomous follow-up queue

On each existing coastal empirical acquisition, the local service checks up to
eight eligible waiting plans against the verified archive. It freezes at most
one earliest candidate per unique source interval for a disjoint interval of
the same duration, with up to 128 waiting plans. Other candidate questions
remain in their original evidence. No additional network requests or external
actions are initiated. A fixed window missed during downtime is visibly
`WINDOW_MISSED`, rather than rerolled to an easier window. Completed receipts
cannot be replaced by subsequent routine scans. Local status and discovery
dossiers include the saved challenge references and outcomes. The CLI remains
available for independently reviewed manual follow-up on other supported data.

## NOAA NDBC buoy temperature adapter

Acquire real NOAA National Data Buoy Center standard meteorological observations
using a bounded HTTPS request, or reuse an existing verified SST summary:

```sh
SOURCE=$(python -m terramind --vault /path/to/vault buoy-acquire 46042)
PLAN=$(python -m terramind --vault /path/to/vault eagle-eye-plan "$SOURCE")
REPORT=$(python -m terramind --vault /path/to/vault eagle-eye-run "$PLAN")
python -m terramind --vault /path/to/vault eagle-eye-results "$REPORT"
python -m terramind --vault /path/to/vault eagle-eye-replay "$REPORT"
```

The adapter verifies the native source archive and uses the median of eligible
WTMP readings per UTC hour. Hours containing only missing or range-flagged
values remain absent. Coverage spans the first to last **reported** hour, not an
assumed provider retention window; leading or trailing outages outside that
archive are unknown. The axis is `utc-hourly-ndbc`, distinct from provider-day,
six-minute coastal and native astronomical cadence axes. Hour tick = Gregorian
ordinal day × 24 + UTC hour. Hourly observations from multiple distinct NDBC
stations may be screened on shared support; no other measurement axis is
silently resampled. Realtime measurements are locally range-filtered, not
provider-certified. Different sampling frequencies may affect the hourly median.

Later-observation CHALLENGER supports this source with station identity,
axis/unit, original raw hash and fixed disjoint observation interval checks.
Newly registered buoy questions remain available for manual follow-up; the
existing automatic fixed-window queue is coastal-only. No real-world
confirmation is inferred by repeating observations from the same buoy.

On 2026-12-29 a live fetch from NOAA station 46042 returned 6,581 readings
(6,410 eligible; 171 missing). The archive provided 1,103 of 1,103 reported
hourly ticks. EAGLE EYE produced two exploratory research questions and
reproduced its report from the archived source bytes. This is an implementation
qualification exercise, not a confirmed oceanographic discovery.
