# Plant Lab: water-stress control system

**Executable BIO-04 milestone:** designs that change the behavior of a physical
resource controller, rather than fitting another equation. DREAM composes 108
distinct past-rain-adaptive policies for an abstract root zone and finite water
supply. Challenger compares them with 68 fixed-schedule, no-irrigation and
static soil-threshold policies on identical resources, original daily rainfall,
and declared hypothetical soil and plant-response assumptions.

This is a retrospective simulation with real NOAA daily precipitation, not
measured soil moisture, crop physiology, crop yield, weather forecasting or an
installed irrigation system. The numerical parameter values are scientific
model scenarios, not agricultural prescriptions.

## Research contract

Track integer tenths of millimetres (equivalent to 0.1 L per square metre of
modeled soil area). Each observed contiguous segment starts with a declared
half-filled root zone, empty supply reservoir, and no earlier history. Missing
rainfall is not zero. A segment must have a minimum of seven observed days;
at least 80% of a partition must be usable for evaluation. No storage is
carried across unknown days.

The modeled supply arrives at a fixed daily rate up to a bounded reservoir;
overflow is accounted for. The current observed rain fills the root zone,
with excess drainage. A controller may release supplemental water only up to
the available supply, delivery cap and remaining soil capacity, using
current modeled root storage and prior observed rainfall. The modeled uptake
is bounded by available water and a declared stress-response function. The
independent daily checker reconstructs allocation, drainage, supply, uptake
and root-zone storage; both root and supply mass balance must hold for every
day and whole contiguous segment. A separate policy reference checks requested
irrigation against the causal prefix. No forecast of future rainfall is an input.

Freeze adaptive triggers, targets, lookbacks and dry-history increments before
scoring. Compare the best matched baseline under the same rainfall sequence and
resource limits; require at least 3% less modeled unmet uptake, no worse stress
days or maximum stress run, and no increase in supplemental water or drainage.
Screen and confirmation must pass the nominal, higher-demand and shallower-root
variants. The strongest baseline can win. When no candidate passes the screen,
later evaluation is a negative control or coverage diagnostic, never promotion.

## Run

```sh
python -m terramind --vault ./vault plant-generate \
  --training SNAPSHOT_SHA 2000-01-01 2006-01-01 \
  --holdout SNAPSHOT_SHA 2008-01-01 2014-01-01 \
  --holdout OTHER_STATION_SHA 2008-01-01 2014-01-01 --seed 20261229
python -m terramind --vault ./vault plant-screen PLAN_SHA
python -m terramind --vault ./vault plant-confirm SCREEN_SHA
python -m terramind --vault ./vault plant-replay CONFIRMATION_SHA
```

The plan freezes all policies, dates, source snapshot hashes and scenario.
The screen preserves every candidate/baseline metric; the confirmation preserves
the evaluated candidate's detailed day-level ledger. Independent replay
reconstructs from original rainfall bytes; signed peer exchange preserves
manifest dependencies. Formal arithmetic is not proof of biological validity.
Any transfer to a real farm requires domain experts, plant and soil measurements,
risk review, validated protective measures, consent and appropriate controlled
field validation. No autonomous irrigation, treatment, chemical, genetic or
ecological intervention is authorized.

This is the first physical plant-resource model; plant medicine, genetics,
ecosystem modeling and the wider Bio Lab remain proposed tracks until their
own independent evidence gates pass.

## Actual research run — Dec 29, 2026

Using native NOAA GHCN-Daily Sydney Observatory Hill and Cape Town International
precipitation archives (already obtained for the earlier discovery run):

- Sydney 2000–2005: 2,192/2,192 eligible daily samples. 108 policies × 3 model
  variants = 324 evaluated. All 324 rejected: 311 stress-tail failures and 13
  unmet-demand failures. The best nominal adaptive candidate reduced modeled
  irrigation from 40,797 to 40,390 tenths of mm but increased unmet uptake
  from 3,094 to 3,158 and stress days from 393 to 398, so it failed.
- Sydney 2008–2013: 2,187/2,192 eligible days. The pre-registered negative
  control was rejected under all three variants. Cape Town's rainfall had only
  216/2,192 eligible days and was inconclusive; no imputation.
- 6,561 confirmed-stage modeled daily ledger entries were preserved. These
  numbers are water-balance model outputs, not measured crop outcomes.
- Screen: `b5b8d866878d62438c8b5925fbd0591fd2f4ad52caf5e9887b5af609b048655f`
- Confirmation: `176b58483dc726fc9e27f7b41ce814485a77e53a98977c4c7bd1a0bcc22a2ffd`

Two other non-formula research engines were re-run on the same partitions
using the prior implementation. Telemetry rejected all 80 adaptive controller
designs; rainwater allocation rejected all 108 across three model scenarios.
Their negative results were independently replayed. A negative benchmark does
not establish that no improvement is possible; it gives specific failures to
guide the next engineering design generation.
