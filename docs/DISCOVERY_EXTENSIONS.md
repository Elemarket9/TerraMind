# Scientific discovery extensions

TerraMind searches for hypotheses, challenges them, and records candidate
results without treating model output or absent catalogue matches as discoveries.

## Astronomy

The existing GENESIS periodic dimming search learns a candidate period from
training photometry and CHALLENGER checks the frozen period against later
quarters, both photometry channels and phase controls. The new target-specific
NASA Exoplanet Archive TAP adapter queries the
[cumulative Kepler Objects of Interest catalogue](https://exoplanetarchive.ipac.caltech.edu/docs/ps-pscp_release_notes.html)
with a fixed integer Kepler target and a bounded result denominator.

```bash
CATALOG=$(python -m terramind --vault "$VAULT" planet-catalog 11446443)
python -m terramind --vault "$VAULT" manifest "$CATALOG"
python -m terramind.private_node --vault "$VAULT" planet-replay "$CATALOG"
# After acquiring/decode/search/challenge of actual Kepler photometry:
SCREEN=$(python -m terramind --vault "$VAULT" planet-screen CHALLENGE_HASH "$CATALOG")
python -m terramind --vault "$VAULT" manifest "$SCREEN"
```

Screening replays the original dimming experiment, checks target identity and
compares candidate period with catalogue periods at 0.5x, 1x and 2x ratios
with a fixed 1% tolerance. A known catalogue match (even a false positive) is
not discovery. A missing period prevents an unmatched verdict. A surviving
transit-like signal absent from this snapshot is **unmatched in snapshot;
requires follow-up**. The cumulative KOI catalogue is not a complete
literature survey or independent confirmation, and the comparison does not
test epoch agreement or all aliases. Independent photometry, stellar and
instrument diagnostics and qualified review remain necessary. Optional
astronomy dependencies are required for the photometry replay, not the
standalone catalogue query. The live query for KIC 11446443 returned the
known confirmed Kepler-1 b record and replayed; no new planet is claimed.

## Biology

```bash
DATA=$(python -m terramind --vault "$VAULT" bio-fetch iris)
CANDIDATE=$(python -m terramind --vault "$VAULT" bio-discover "$DATA")
python -m terramind --vault "$VAULT" manifest "$CANDIDATE"
python -m terramind.private_node --vault "$VAULT" bio-discovery-replay "$CANDIDATE"
```

The empirical morphology lab compares registered measured traits as alternative
predictors of a fixed target. It uses the same complete-case denominator for
all competing hypotheses, an inner selection set restricted to outer training,
independent exact fits, and a deterministic tie-break. Only the selected
hypothesis is refitted on outer training and assessed against the frozen
outer holdout and training-mean baseline. All alternatives and degenerate
fits remain in the report; new v2 reports require the selected model to beat
both inner-validation and outer-holdout mean baselines. Earlier v1 reports
retain their original algorithm for deterministic replay.
Splits and coefficients reproduce from archived bytes. These are retrospective
association hypotheses, not unreviewed novel biological findings. Live runs
compared three predictors for each of iris (petal width selected) and penguins
(flipper length selected); both beat their respective holdout mean baselines.

## Neutral evolutionary mathematics

The new anonymous two-symbol transition engine compares exact recurrence
with an independent binomial parity sum and includes an explicit negative
control. It is an abstract probability model, not a biological mutation
engine, genomic predictor, organism design, or experiment instruction.
It participates in the research registry, online literature metadata
discovery and the independent Challenger replay. TerraMind now has 24
registered worlds and 48 default public metadata searches.

All candidate records remain bounded and source-linked. No automatic
novelty conclusion, genetic manipulation, wet-lab protocol or validated
medical claim is produced.
