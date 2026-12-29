# Research cycle: independent discovery and local challenge

TerraMind now coordinates the entire registered world portfolio and the
public internet research runner using one immutable plan. Neither lane
changes the scientific verdict of the other.

A cycle freezes the exact world models, seeds, campaigns, metadata requests
and optional NOAA coastal observation request before execution. The two
lanes share domain selection and creation time, not evidence provenance.
A completed local campaign remains local simulation or formal mathematics;
a bibliographic result is a candidate for later reading, not confirmation.

## Start and resume

On Linux or WSL, from the checkout:

```bash
umask 077
VAULT="$HOME/.terramind-research"
PLAN=$(python -m terramind --vault "$VAULT" cycle-plan --rows 3)
python -m terramind --vault "$VAULT" cycle-run "$PLAN" \
  --local-limit 15 --online-limit 30
python -m terramind --vault "$VAULT" cycle-status "$PLAN"
```

The default plan selects all registered models (15) and 30 metadata jobs.
To process fewer models, use `--models` with model IDs from
`python -m terramind world-capabilities`. `--seeds`, `--providers`,
`--rows` and `--ocean-station STATION START END` freeze the other
parameters. At most 24 local campaigns and 32 online jobs per plan.

Each lane yields an immutable checkpoint after each completed campaign or
request. The cycle persists a combined checkpoint pointer in SQLite
after immutable publication. One active cycle runner is permitted per
Vault. Resume by running the original plan hash again. A historical
checkpoint hash instead gives a reproducible historical status; the runner
reconciles it with the durable latest pointer, rejecting conflicting
prefixes. A crash may cause one uncommitted local computation or GET to
repeat; an already committed online checkpoint is recovered by its own runner.

Each invocation can process a bounded number of local and network jobs;
set either limit to zero to skip that lane. Local campaigns advance
before the online lane, even if a provider is in cooldown. No downloaded
content can execute code or select a URL. The discovery layer respects
the operational bounds in [Online Research](ONLINE_RESEARCH.md).

The status output separates pending, completed and failed jobs. A cycle
with all jobs accounted for but failed online acquisitions is
`COMPLETE_WITH_SOURCE_FAILURES`, not a successful full acquisition.
Failures are retained. Create a new plan for a subsequent investigation.

## Source candidate catalogue

The status includes a DOI-keyed catalogue of retrieved metadata. The
catalogue keeps all source records, associated domains and their immutable
result addresses. Conflicting metadata is not silently resolved. It
does not rank papers by truth or assume agreement proves a hypothesis.
Actual NOAA observations remain separately decoded and provenance-bound.

## Offline replay

```bash
python -m terramind.private_node --vault "$VAULT" cycle-replay CHECKPOINT_HASH
```

Replay checks the frozen plan links, source-byte-derived metadata and
observations, and independently reruns local scientific assessments.
The private CLI permits offline planning, status and replay, not
`cycle-run`; research-only execution is available through the separate
offline portfolio CLI. Metadata-containing cycles are not peer exportable
without source rights review.

## Unattended operation

An operator can configure a local scheduler to invoke the **same plan
hash** periodically with small budgets, for example every 30 minutes.
Use absolute checkout and Vault paths and a dedicated local account.
Inspect status and provider errors; do not launch overlapping runs or
create new plans at short intervals. A new cycle should be selected
deliberately after the previous cycle finishes. No hosted scheduler,
continuous learning service, or deployment is installed by this change.
The runner is CPU-friendly but replay and archive storage scale with
the portfolio and accumulated source history.

Automatic full-text retrieval, data licensing and independent empirical
validation of newly formulated hypotheses are separate future capabilities.
