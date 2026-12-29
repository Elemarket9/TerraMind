# Invention Engine — first executable milestone

The [full design contract](INVENTION_ENGINE.md) is broader than this milestone.
This implementation stores all six core types as immutable, data-only graphs
and metadata. Only registered validators may compute a result. Unsupported
manual proposals remain INCONCLUSIVE. No generic physical simulation, drug
discovery, materials synthesis, propulsion design or autonomous experimentation
is implemented.

The first DREAM system generator enumerates 80 distinct adaptive telemetry
policies (4 heartbeat intervals × 5 floors × 4 multipliers) for a local
environmental monitor. Each proposal binds a sensor, causal relay controller,
receiver, and an exact parameter set. The seed determines canonical enumeration
order. Campaigns freeze the complete denominator, source identities, calendar
partitions and gate values before screening; the generator does not fit using
later observations. Manual proposals can link prior proposals and evidence,
but cannot set verdicts or load executable code. The Vault and signed peer
closure include the campaign, all proposals and their evidence.

## Independent validation

The monitor reads a real daily maximum-temperature observation locally and
selectively relays it, while the receiver holds its last transmitted sample.
Baseline policies comprise 14 fixed calendar cadences and 300 fixed-delta/
heartbeat combinations. At each observation, the adaptive threshold is derived
from *previous* observed changes only. A current observation can trigger a
transmission; a missing day cannot be fabricated. All comparisons use exact
integer tenths of Celsius, shared observed days, and each packet costs one
unit. This is a retrospective trace simulation, not measured device hardware,
power use, real network behavior, or an original invention claim.

Screen requires at least 80% eligible days, at least 20% fewer packets than
daily transmission, at least 5% lower absolute reconstruction error than the
best fixed-policy baseline using no more packets, no worse 95th-percentile
error, and no worse maximum age. These thresholds are configurable and frozen
in the plan. Each baseline is scored on the same partition, making this a
strong retrospective comparator rather than a trained deployable baseline.
Unmatched or incomplete evidence is inconclusive. No statistical significance
or novelty is inferred. A screened candidate is frozen before the confirmation
partition; a single failing holdout rejects it. If no candidate survives, the
first pre-registered candidate is evaluated as a negative control (or coverage
diagnostic) and cannot be promoted regardless of later results.

Every screen and confirmation can be recomputed from original NOAA data bytes.
Replay rebuilds observations, computes exact policy metrics, verifies the search
denominator, and rejects a forged screen even if its bytes and hash are intact.
The independent adapter for existing symbolic and astronomical DREAM results
replays the original challenge and preserves its original verdict; THEORY
here means a phenomenological candidate, not a proven mechanism. No result
implies deployability, originality, causation or independent physical replication.

## CLI

```sh
python -m terramind invention-capabilities
python -m terramind --vault ./vault invention-propose ./proposal.json
python -m terramind --vault ./vault invention-assess PROPOSAL_SHA
python -m terramind --vault ./vault invention-generate \
  --training SNAPSHOT_SHA START_DATE END_DATE \
  --holdout SNAPSHOT_SHA START_DATE END_DATE \
  --holdout OTHER_STATION_SHA START_DATE END_DATE
python -m terramind --vault ./vault invention-screen PLAN_SHA
python -m terramind --vault ./vault invention-confirm SCREEN_SHA
python -m terramind --vault ./vault invention-replay CONFIRMATION_SHA
python -m terramind --vault ./vault invention-adapt ORIGINAL_CHALLENGE_SHA
```

All intervals are start-inclusive, end-exclusive. The same station must use
ordered nonoverlapping intervals, including separately acquired snapshots.
The public GHCN-Daily inputs can be obtained with existing Harvester commands;
raw observations, private keys and large derived artifacts are not committed.

## Real retrospective benchmark, 2026-12-29

NOAA GHCN-Daily native-provenance records, originally acquired through the
Harvester. These records had already been used in earlier research, so this
is a reproducibility/retrospective benchmark, **not a sealed prospective test**.
The first exploratory run with only 42 baselines selected a candidate, but
stronger review expanded to 314 baselines and removed every apparent survivor.
This is why baseline strength is mandatory.

- Reykjavik (IC000004030), 2010–2015: 2,191 eligible days. **80 attempted,
  80 rejected** against 314 baselines: 77 accuracy/tail, 3 freshness.
- The pre-registered negative control was evaluated on Reykjavik, 2016–2025:
  3,653/3,653 eligible days; 1,972 packets, total absolute error 11,125 tenths
  vs baseline 1,962 packets and 9,066 tenths. Rejected.
- Tokyo (JA000047662), 2016–2019: 1,311/1,461 days; 793 candidate and baseline
  packets; error 5,988 vs 4,155 tenths. Rejected.
- Nairobi (KEM00063741), 2023–2025: 527/1,096 eligible days. Inconclusive, below
  the 80% coverage gate; missing observations are not substituted.
- Zero promoted candidates and zero claims of a novel invention. All 80
  designs and the negative result remain preserved.
- Signed evidence exchange: 105 entries, 111,909,694 bytes, imported into a
  fresh isolated Vault; recipient independently reproduced the final rejection.
  The verified signature establishes evidence identity, not scientific acceptance.

Evidence:
- Plan: `e8f6042c8232edbb434624ddca4c9aca6635a3d8dc308a8c2876670b811b3fb3`
- Screen: `a1e148dea922622f5ba01dedbaa7ba7be55ecd9170ccdc8c6de3949a22554e93`
- Confirmation: `5813d1659a80156625d6041905242775a69c6024276dd73b68c036f9176563bd`
- Symbolic result adapter: `9bd6b55e28cedaf2dd4b48ce984a3c7dff40c6a6509101700109c819179f7c7c`
  (original: no complex formula selected; inconclusive).
- Astronomy result adapter: `bb2cac40ab68021cdfba533ee9a5b9931cf449f254d80657243f24e020b87d03`
  (original: nonperiodic selection challenged; rejected).

Next implementation milestones: broader safe engineering/algorithm generators,
independent novelty research, quantitative uncertainty and prospective testing,
domain-specific model and measurement adapters. Do not treat inert schema
support as an executable domain validator.

A second executable system validator, [rainwater conservation and allocation](WATER_SYSTEMS.md), now tests physical stock/flow constraints, 108 candidates and 77 baselines on real rainfall.
