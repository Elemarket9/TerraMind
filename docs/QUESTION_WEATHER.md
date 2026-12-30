# From a weather question to measurements

The new weather-question workflow does not stop at catalogues or literature
metadata. A neutral question that explicitly names supported NOAA GHCN-Daily
measurements, station identifier(s), and a calendar interval becomes a frozen
observational test.

```sh
make -C harvester
PLAN=$(terramind --vault ./weather-vault question-weather-plan \
  "What is the association between daily maximum temperature and precipitation at USW00014739 from 2005 to 2020?")
terramind --vault ./weather-vault question-weather-run "$PLAN"
terramind --vault ./weather-vault question-weather-replay REPORT_SHA256
```

To investigate another question at the same station(s) without re-downloading,
freeze its plan and invoke
`question-weather-analyze NEW_PLAN_SHA256 PRIOR_REPORT_SHA256`. The prior report
must replay, its full source receipts must verify, and the source station set
must exactly match. This is reusing the same observations, not an independent
replication. The plan/analyze/replay commands also work in the offline private
profile; the network acquisition command does not.

## Scope and scientific method

- Compare two supported fields (daily maximum/minimum temperature, precipitation,
  snowfall, snow depth) at a specified station, or one field at two stations.
  Station identifiers are operator-specified, not guessed from an ambiguous place
  name. The question must ask for a comparison or association, not causation or
  operational forecasting. Unsupported wording or measures are explicitly refused.
- Freeze 6–24 calendar years and three chronological partitions before source
  acquisition. Acquire five earlier baseline years as well. No search over
  dates, stations, or field selection is performed.
- C++ Harvester archives complete provider-native station data, station
  catalogue, and before/after version confirmations. Python selects an exact
  year/element partition from the original bytes; the derived snapshot is
  honestly marked local input, with the original immutable native receipt
  addresses bound to the question report.
- Existing GHCN validators reject duplicate months, wrong station IDs,
  malformed records and version drift. Existing temporal processing rejects
  missing/flagged samples and computes seasonal residuals only from earlier
  years. Later residuals can use past observations as they become available;
  they never use future observations. Preserve the original source date semantics.
- EAGLE EYE examines bounded lag candidates on training only, freezes one
  candidate per pair, and calls separate calibration and holdout time-shift
  control evaluations. Missing interval boundary support or absent eligible data
  stays explicitly insufficient, rather than silently shifting the dates.
- Reports retain original receipts, derived snapshot/residual addresses, frozen
  plan, challenge reference, coverage, and status. Offline replay reconstructs
  the source selection and numerical outputs. A same-archive holdout is not
  independent measurement replication or evidence of a physical law.

No clinical, weapons, operational weather or causal claims are produced. The
method does not imply that arbitrary unfamiliar questions have a registered
scientific test. The general question evidence workflow continues reporting
those gaps honestly.

Official source: NOAA/NCEI GHCN-Daily, documented by the dataset's pinned
format reference and DOI in each derived manifest.

## Live verification, 30 December 2026

The first command above downloaded real GHCN-Daily data through the native
Harvester. The two residual series each covered 5,844 of 5,844 requested
calendar days. On the fixed training interval, 2,184 matched pairs across
seven lag candidates reached a strongest absolute Spearman rho of approximately
0.0511, below the existing EAGLE EYE 0.4 threshold. Result:
`NO_TRAINING_CANDIDATE`; calibration and holdout were not scored because no
candidate passed training. This does not show there is no physical relationship;
it only rules out this stage of the particular screening design.

Report `36843a153c915bdaba64a7327893878c87da5853fb21b4d823a805f89755d588`
was independently reproduced by the offline replay command. The source
archive is retained separately from source code. Synthetic test fixtures verify
engineering behavior, not empirical conclusions.

The native archive also answered a separately frozen question without making
another source request: "Compare daily maximum temperature and daily minimum
temperature at USW00014739 from 2005 to 2020?" Both series again had 5,844
eligible days. The zero-lag association between daily changes in seasonal
residuals scored 0.5454 in training, 0.5598 in calibration and 0.5819 in holdout
(1,799 and 1,800 matched pairs respectively in the latter two partitions).
Matched controls at ±13 days were weaker. The result is
`HOLDOUT_SCREEN_SURVIVOR` within this archive, not an independent replication
or novel atmospheric discovery; a same-day relationship between minimum and
maximum temperature is an expected benchmark. An independent new-observation
challenge would be required for a discovery claim.

Follow-up report:
`8f13ac3001c0c6cd6de83af62c45b7e83d6e8dd424d7c6bd14803fa614ecd26a`.
