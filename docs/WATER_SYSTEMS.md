# Invention Engine: conservation-gated water resource systems

**Implemented research benchmark**, not an engineered or installed rainwater
system. This extends the original Invention Engine beyond telemetry with a
physical stock-and-flow model, structured system proposals, exact conservation
checks, competing controllers, sensitivity analysis and independent replay.
The input is measured daily precipitation; tank, capture efficiency and demand
are explicitly **modeled**. The modeled use is nonpotable. No water treatment,
drinking-water safety, civil design approval, or field deployment is claimed.

## DREAM

The generator composes a catchment, bounded tank, controller and two
nonpotable demand streams as an inert typed system graph. It enumerates 108
unique adaptive controller policies: four base reserves, three extra reserves,
three lookback windows, and three dry-period thresholds. A seeded canonical
ordering freezes every candidate identity before screening. The same
catchment area, capacity, efficiency, demand, deadline and initial conditions
apply to all designs and baselines.

The priority stream is served first each day, then flexible demand due that
day. Remaining flexible tasks may be served early above the reserve floor.
Tasks are FIFO and must finish within the specified deadline; missed or
unresolved work at a partition/segment boundary counts as unmet, never as
successful service. The reserve controller uses only prior daily rainfall
and current observed storage, not later rain.

## CHALLENGER

For each eligible day, an independent ledger checker verifies exact integer
millilitres:

- rainfall volume = capture + capture loss (bound to actual observed tenths of mm,
  scenario roof area and efficiency);
- start storage + capture = overflow + priority allocation + flexible
  allocation + end storage;
- storage never exceeds tank capacity or goes negative; overflow and current
  priority service are exactly constrained by available storage;
- priority served + unmet = scheduled demand;
- initial flexible queue + new work = served + expired + remaining work.

Aggregate conservation is checked across every contiguous observation segment,
with no credit for water or demand carried across unknown rainfall days.
Missing or quality-flagged observations are not imputed as dry weather.
Segments shorter than the configured minimum are excluded, and eligible days
must meet the frozen coverage threshold. Every scenario starts each segment
with an empty modeled tank; this conservative reset is not a claim about a
real tank. Daily precipitation is assumed available before daily service,
an optimistic within-day simplification shared by every comparator.

The benchmark compares against 41 static reserve settings (0–100% in 2.5%
steps) and 36 one-day rainfall-responsive controllers, **77 baselines**.
The strongest baseline is selected retrospectively by minimum priority deficit,
then shortest maximum priority failure run, total deficit, overflow and ending
storage. A design must preserve priority service and tail reliability, not
increase overflow and improve total unmet demand by the pre-registered margin.
It must pass under nominal conditions, 15% lower capture efficiency, and
20% higher demand (rounded conservatively). No post-hoc relaxation of gates.

Confirmation replays the full frozen screen first. The selected candidate has
to pass every registered holdout and sensitivity case. When the screen rejects
all candidates, the first candidate in the frozen order becomes a negative
control for later observations and cannot be promoted, even if a diagnostic
were favorable. Confirmation archives detailed event ledgers, all baseline
comparisons, missingness and every rejection. Signed peer transfer preserves
the exact dependency closure and allows independent offline replay.

## Run locally

```sh
python -m terramind --vault ./vault water-generate \
  --training SNAPSHOT_SHA 2006-01-01 2014-01-01 \
  --holdout LATER_SNAPSHOT_SHA 2016-01-01 2021-01-01 \
  --holdout OTHER_STATION_SHA 2016-01-01 2021-01-01
python -m terramind --vault ./vault water-screen PLAN_SHA
python -m terramind --vault ./vault water-confirm SCREEN_SHA
python -m terramind --vault ./vault water-replay CONFIRMATION_SHA
```

Date ranges are start-inclusive/end-exclusive. All bounds are configurable
within safe numeric/resource limits. Supply `--scenario` with an explicit JSON
file to change the modeled catchment, capacity, capture efficiency, daily
priority/flexible demand and deadline. The example research scenario is
30 m² / 500 L / 800 permille / 35 L and 50 L per day / 2 days. These are model
parameters, not installation recommendations. Use actual public GHCN-Daily
snapshots from Harvester and retain source provenance.

## Actual retrospective experiment — 2026-12-29

New public NOAA GHCN-Daily data acquired through native Harvester for Singapore
Changi International (SNM00048698; snapshot
`96d2dc6101e503d3f52b0c53f03c0ae116bf3da0747d28ef895443406fa51d91`).
Seattle source bytes were also acquired and archived, but its full multi-element
decoded output exceeded the existing 128 MiB bound and was not used.
Data are real, while allocation/demand/storage are research simulations.
Retrospective research, not a prospective field trial or a proven novel design.

Training: Tokyo (JA000047662), 2006–2013, **2,900/2,922 eligible days**.
108 distinct controllers × 3 scenarios = 324 candidate evaluations.
Every simulated day satisfied integer conservation. Against 77 independently
scored baselines, all 324 evaluations were rejected for priority-service
inferiority. The best candidate's nominal priority deficit was 33,657.2 L,
versus 33,540.8 L for the strongest static reserve baseline (15% reserve).
The difference is modest but real within the assumed model, so the stronger
baseline wins rather than claiming an invention.

Later negative-control partitions (no survivor was promoted):

| Region, 2016–2020 | Eligible days | Nominal total unmet, candidate | Strong baseline | Verdict |
| --- | ---: | ---: | ---: | --- |
| Tokyo | 1,814 / 1,827 | 56,991.2 L | 55,932.6 L | Rejected |
| Singapore | 1,821 / 1,827 | 42,700.2 L | 41,731.0 L | Rejected |
| Reykjavik | 927 / 1,827 | not evaluated | not evaluated | Inconclusive |

Tokyo and Singapore also rejected the two sensitivity variants. Reykjavik
failed the 80% usable-coverage rule. The 10,905 detailed modeled daily entries
are preserved, not represented as observed physical water-meter measurements.
A signed 137-entry evidence bundle (127,540,708 bytes) was imported into a
fresh isolated Vault and the recipient reproduced the identical rejection.

- Plan: `9347ebbd22cfe0471c4cc15bea6473f54d06af22316b23f6dd2aa14a20d615c4`
- Screen: `9a47f56a05f19f695291f9d77cb5ab1d647300353a8d148bf958643bebb77fa1`
- Confirmation: `940f5ab5d9c297aa999f4da6f106d2d32847fe59327374414802b2d264484159`
- Daily trace: `f15223d3f14d9d0100cf8b8531c8668b72dac393082440e42d9922e35eac68ab`

Next: explore qualitatively different resource-allocation controllers based on
the diagnosed failure, freeze a new generation rather than rewriting these
records, evaluate on independent new measurements, and compare with stronger
baselines. Model performance does not substitute for field testing and does
not authorize real-world operation.
