# Question-conditioned DREAM and CHALLENGER (phase 2)

The new question investigation lane freezes a snapshot of replay-verified
BARSACK source receipts, dispatches only a registered claim-specific method,
freezes the design and training partition, fits competing hypotheses in DREAM,
and runs independent CHALLENGER calculations on the fixed holdout.
Each stage is content-addressed in the local Vault. Replaying a report
reconstructs the snapshot, source receipts, design, coefficients and challenge
without a network request or mutable checkpoint database. Missing source
receipts are visible, not silently converted into evidence.

## Execute

```sh
PLAN=$(terramind --vault ./question-vault question-plan "What is the orbital period pattern of TRAPPIST-1?")
terramind --vault ./question-vault question-investigate "$PLAN" --follow
# Analyze a previously archived plan without contacting the network:
terramind --vault ./question-vault question-analyze "$PLAN"
# Use the report_sha256 printed above:
terramind --vault ./question-vault question-investigation-replay REPORT_SHA256
```

`--follow` continues source acquisition until the finite question plan settles
or the operator stops it. It has no fixed number of polling rounds; it respects
provider cooldowns and sleeps between batches. A settled question stops at an
insufficiency or descriptive result, rather than repeatedly inventing new
hypotheses from unchanged data. New questions may be submitted independently.
Use `--max-archive-bytes` to configure the storage budget for the Vault; the
default is 512 MiB and actual disk capacity is checked on acquisition.

## Registered scientific method

The first typed method uses exactly one unambiguously matched host from NASA's
Exoplanet Archive default planetary-system literature catalogue. A question
must explicitly ask about orbital-period patterns, trends or spacing. A simple
name lookup is not a request to fit a model. A multi-host or ambiguous query,
missing/limit-only period, noncontiguous designation, out-of-scope numeric
scale or insufficient samples yields an explicit insufficiency state.

DREAM fits constant, linear and geometric descriptions of period vs. planet
designation index. It sees the lower roughly 60% of names (minimum three),
not the observations in the frozen holdout (minimum two). Names are ordered by
single-letter designation, never by the response variable. CHALLENGER checks
coefficients using a different regression calculation, rejects overlapping
rows and invalid predictions, and reports RMSE and MAE against two frozen
baselines: last training period and median training period. All candidates,
including non-improving candidates, remain visible. No p-values are calculated.

**Interpretation:** catalogue designation order may itself reflect orbital
order or discovery conventions, so this is descriptive and potentially affected
by naming bias. Default parameters are literature-derived; both partitions
come from the same catalogue and system. They are not independent prospective
observations. No physical law, hidden or predicted planet, independent
replication, causal inference, or new scientific discovery is established.
Other questions may acquire reference records but do not launch an unsupported
experimental method. General evidence-conditioned hypotheses, EAGLE EYE,
independent measured studies and EVOLUTION remain future extensions.

## Live evidence, 30 December 2026

Question: "What is the orbital period pattern of TRAPPIST-1?"

- Nine source jobs completed; NASA returned seven default catalogue planet
  records attributed to Agol et al. (2021).
- Frozen split: four training and three holdout designations.
- Held-out RMSE in days: constant 10.692, linear 5.307, geometric 4.475;
  last-period baseline 8.353 and median baseline 10.957.
- Linear and geometric descriptions beat both baselines on RMSE and MAE.
  This is a descriptive result within the selected catalogue, not a discovery.
- Report SHA-256: `31a3db3586661fdf340fa0c09a64848bd82d766b3ddf2be76d3e24e00bd6dbef`.
  A separate offline CLI invocation reproduced the complete report exactly.

The live archive resides in the development Vault, not in the repository.
Tests use explicit engineering fixtures; those are not real scientific evidence.

## Continuous question monitoring

For indefinite recurring evidence refresh, run:

```sh
terramind --vault ./question-vault question-watch "$PLAN" --refresh-seconds 86400
```

There is no hardcoded maximum number of generations. Each generation settles
its own bounded provider work and persists an immutable investigation report,
source outcome history, and next refresh time in the Vault. Stop with Ctrl+C
and resume with the same initial plan and refresh interval; the last settled
generation will not be repeated. The command emits JSON checkpoints as it
progresses. Partial and failed source jobs remain visible. The refresh interval
must be at least one hour, and the configurable `--max-archive-bytes` storage
budget and source rate limits still apply. This mode runs only while a process
is running on the operator's machine or service host; it does not install or
deploy a background worker on its own. A repeated catalogue analysis is not a
new scientific discovery.
