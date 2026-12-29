# Continuous DREAM / BARSACK

DREAM no longer has to wait for a source request or the daily research cycle.
Its local worker loop executes existing audited scientific models in independent
processes, one persistent shard per lab. In the supplied Compose deployment,
the DREAM service has a separate private volume and no network access.
The default `docker compose up -d --build` runs all three workers concurrently:
BARSACK acquisition/empirical processing, the offline DREAM/CHALLENGER
laboratories, and EAGLE EYE astronomy. Their persistent volumes and failure
boundaries are separate. Research can continue on cached and model-relative evidence when a
provider is unavailable. DREAM is not a general-purpose self-modifying model.

## Run and resume

```sh
python -m terramind.dream_loop --vault ./dream-vault --workers 4
python -m terramind.dream_loop --vault ./dream-vault --status
python -m terramind.dream_loop --vault ./dream-vault --verify
```

For a bounded cloud task add `--rounds 2 --poll 1`. Each round gives every
selected lab one chance to make progress, with fixed CPU/disk limits. A model
that cannot create new distinct claims does not inflate progress by repeatedly
testing the same worlds. When a fixed campaign produces no novel candidates, DREAM proposes a fresh
one-parameter frontier contrast from prior evaluated worlds. Three genuinely
stagnant campaigns give that lab a five-minute cooldown while other labs continue; this does not imply the scientific domain
is exhausted. Integrity failure blocks the affected lab, not other labs.
A failed local filesystem operation is visible and never reported as a verdict.

Import earlier verified model research, allowing identified failures to seed
the next round (from an authorized, private existing node):

```sh
python -m terramind.dream_loop --vault ./dream-vault \
  --import-vault ./existing-research-vault --import-portfolio PORTFOLIO_CHECKPOINT \
  --workers 4 --rounds 2
```

The imported portfolios contain simulations/formal artifacts only; the
existing evidence closure is independently replayed in each local shard.
Source raw observations are not copied or published by this operation.
A root checkpoint consists of the private lab directories: immutable Vault
manifests/objects and SQLite journals. Stop workers before copying; retain
old backups, verify hashes and replay on another node. Do not commit the
raw Vault or experimental data to the public repository.

## Rejection-driven learning

1. Propose a complete, deterministic registered campaign, then persist it.
   The cursor resumes within a campaign after a restart.
2. Independently replay each assessed world. Candidate semantics bind model,
   parameters, protocol, claim and any seed/reference that affects the result.
   Unchanged semantics are duplicates, not new experiments.
3. Queue a contradicted or inconclusive claim as a revision input. Recompute
   the original outcome first, then freeze the revision plan before evaluating it.
   Existing World Evolution and anti-tautology checks remain authoritative.
4. If no registered revision qualifies, a one-coordinate contrast can explore
   a different point inside the already witnessed numeric parameter ranges.
   The claim, protocol and tolerances remain the same; a changed world is
   a different question, never a repair of the original failed result.
5. Preserve all rejected alternatives and all scoped results. Novel rejected
   descendants can get up to four levels of separate follow-up. Alternate
   revisions with fresh exploration, so a difficult problem cannot monopolize
   the entire node. Never revise a threshold or reuse a holdout to manufacture
   promotion. A proof rejected by the usefulness gate is a rejected revision
   even when its formal arithmetic is true.

The worker uses only the audited model registry, including abstract dimensionless
biological examples and material conservation models; it does not invent
organism interventions, modify executable code, or deploy hypotheses.
Independent empirical follow-up remains required for a real-world discovery.
The status report distinguishes imported, new, revised, gate-rejected, and
contrast outcomes. These are separate formal or simulation outputs, not a
claim of scientific novelty. For empirical photos, morphology and forecasting
use the existing source-specific DREAM, CHALLENGER, and ORACLE pipelines.
