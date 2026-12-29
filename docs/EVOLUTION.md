# EVOLUTION — continuous evidence-gated research model improvement

EVOLUTION lets a local TerraMind node build new versions of its ORACLE
forecast model, compare their behavior, and retain or roll back the local
research model pointer. It does not modify its own executable code,
deploy anything, change external systems, or claim unconstrained autonomy.
There is no central server or cloud account requirement.

## Versioned candidate and matched evidence

```sh
python -m terramind evolution-retrain INCUMBENT SOURCE \
  --fit-start 2015-01-01 --fit-end 2021-01-01 --selection-end 2023-01-01 --calibration-end 2026-01-01
python -m terramind evolution-assess INCUMBENT CANDIDATE SOURCE \
  --start 2026-01-01 --end 2026-11-01
python -m terramind manifest ASSESSMENT_SHA
python -m terramind replay-evolution ASSESSMENT_SHA
```

The candidate is a real retrained ORACLE model with new chronological
windows and unchanged measurement identity, horizons, regularization,
and nominal confidence setting. Before comparing, independently rebuild
both model artifacts from their original sources. The candidate calibration
must be newer than the incumbent's, and both calibration intervals must
have ended before the comparison begins.

Compare exactly the same supported target/origin dates from a separately
specified later evaluation interval. Rolling interval calibration uses
only resolved errors from target dates no later than each prediction
origin. Retain all matched predictions, actuals, interval radii, and support.
Promotion requires **all** horizons to pass: required sample and calendar
coverage; specified MAE gain over incumbent; lower MAE than persistence;
no unacceptable interval-score regression; minimum empirical coverage;
and no excessive regression in either chronological half. Thresholds are
configurable research criteria, not physical or statistical laws. A single
failure is sufficient for rejection; missing support is insufficient evidence.

This evaluation is retrospective, so even a passing report is eligible
only for **local research model** promotion. It cannot certify prospective
performance or public safety predictions.

## Append-only local registry

```sh
python -m terramind evolution-init INCUMBENT
python -m terramind evolution-status
python -m terramind evolution-apply ASSESSMENT_SHA --expected-head CURRENT_EVENT_SHA
python -m terramind evolution-rollback --expected-head CURRENT_EVENT_SHA --reason "Explain observed regression"
```

Apply independently replays the assessment, checks the expected local head
and incumbent, and appends an immutable evidence-linked promotion or rejection
event. A rejected candidate leaves the active model unchanged. The SQLite
register uses an immediate transaction, unique sequence/address constraints,
immutable event triggers, an explicit expected-head check and verifies
the content-addressed event chain. Spent assessment intervals cannot be
reused for another promotion or rejection in this registry, including after
rollback. A rollback appends a new event pointing at a previously active
model and keeps all historical evidence. A failed or interrupted transaction
cannot advance the registry; a content-addressed orphan event is harmless
if no SQLite index row references it.

These checks protect the local workflow against ordinary concurrent writes
and inconsistency, not a malicious privileged actor rewriting the entire
filesystem. No automatic external deployment, network-wide authority,
or model selection across trust domains. Independently operated nodes can
compare and challenge results without accepting another node's active pointer.
Future distributed learning requires signed provenance, resource budgets,
replication, and independent governance.
