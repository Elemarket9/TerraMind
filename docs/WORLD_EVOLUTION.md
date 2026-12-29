# DREAM WORLDS IV — failure-driven evolution and model-relative ORACLE

The first automatic world-evolution loop uses immutable Challenger results to
construct bounded revisions, issues model-relative predictions **before**
evaluating changed parameter worlds, tests every generated revision, selects
only scoped improvements, and preserves every failed or skipped attempt.
The existing empirical ORACLE and forecast-promotion engine are unchanged.
No world result is promoted to empirical evidence or operational deployment.
No solver, mathematical code, access permission or security boundary is
rewritten by generated content.

## Four revision strategies

- **Numerical refinement:** For an inconclusive simulation, propose up to
  eight time-step refinements (2–256× steps) within the registered trace
  budget. Parameters, physical equations, target claim, horizon and accuracy
  thresholds are unchanged. Evaluate all proposed refinements through the
  registered independent Challenger. Select the cheapest resolved
  discretization, even if that resolution contradicts the original claim.
  A numerical resolution is not a physical discovery.
- **Formal proof budget:** Increase a limited rational-polynomial proof
  budget to the registered bounds without changing the original equation.
  If the required proof still exceeds those bounds, it stays unresolved.
- **Formal repair:** From an exact rational counterexample, propose the
  witnessed residual correction, an opposite-sign control, and a correction
  built from exact sparse polynomial difference. Deduplicate equivalent
  revisions explicitly and preserve unavailable/bounded/skipped attempts.
  The entire revised identity must pass independent exact grid and coefficient
  checks. Choose the smallest proved revised right-hand expression. The
  contradicted original claim stays contradicted.
- **Model transfer:** Given a previously checked model result, predict
  terminal behavior after changing one model parameter using a local first-order
  sensitivity estimate computed from the prior world only. Physics changes
  harmonic stiffness; the illustrative Earth energy-balance model changes
  feedback. Three interventions are frozen for each generation. No candidate
  world is evaluated while its prediction is being issued.

Model transfer stores the candidate interval, center, target units, source
result, world identity, local issue timestamp, and persistence comparator in an
immutable prediction object. The finite interval has a fixed scale-based
margin determined before the candidate solver runs. Challenger evaluates the
changed world with its independent numerical and analytic checks, tests the
interval, and compares absolute prediction error with the prior outcome used as
a persistence prediction. Each intervention must meet its interval and improve
on persistence by at least 5%; **all three** must pass before the generation can
select one result for continued *model-relative* research. Incomplete campaigns,
unsupported numeric cases, and predictions that are accurate but do not beat
the baseline cannot promote. Persistence is a deliberately simple comparator:
beating it is not beating the known full analytic solution or demonstrating
real-world predictive accuracy. A local timestamp and immutable hash bind the
issuance and replayable process; they are not independent external clock proof.

## Run locally

```sh
python -m terramind --vault ./vault world-evolve-plan SOURCE_REPORT_SHA
python -m terramind --vault ./vault world-evolve-assess PLAN_SHA
python -m terramind --vault ./vault world-evolve-run SOURCE_REPORT_SHA --generations 2 --seed 42
python -m terramind --vault ./vault world-evolution-replay CHAIN_SHA
```

A generation budget of 1–5 is supported per run. The chain stops when no
revision qualifies, or when its budget is consumed; it never rewrites the
source. Further independent runs may extend a selected report. Seed and
timestamp bind campaign identity, and the full attempted denominator is
recomputed from prior evidence, not chosen after evaluation. The initial
source report must itself reproduce before any revision is accepted.
The peer evidence closure includes source, candidates, model-prediction
issuances, results, proofs, traces and chain decisions. A signed artifact
is integrity-verified, not scientifically accepted, until independently replayed.

## Actual computational experiments — 2026-12-29

Six executed chains, with all outputs reproduced from an isolated recipient
Vault. The simulated worlds are hypothetical model systems; exact mathematical
proofs are relative to rational polynomial axioms.

| Source | Registered result |
| --- | --- |
| Unstable harmonic oscillator numerical protocol | 7 inadequate refinements retained; the 8-step source resolved at 2,048 coarse / 8,192 finest steps. Same claim, equations and tolerance. Later transfer did not qualify. |
| Contradicted constant-residual polynomial | Witness repair formally established; opposite control contradicted; duplicate symbolic correction skipped. Original remains false. |
| Contradicted nonconstant polynomial | Both constant repairs contradicted; exact symbolic-residual repair formally established. Original remains false. |
| Earth model with greater heat capacity | Three predictions in each of two successive generations passed their intervals and beat persistence. Six model-relative improvements, relative absolute-error reduction 83.1–93.8%. |
| Reference Earth model | One of three transfer predictions passed both criteria; two intervals were contradicted. No promotion. |
| Reference oscillator model | Two of three transfer predictions passed both criteria; one contradicted. No promotion. |

Chain evidence identifiers:

- Numerical: `00a43bfee3826f3d3e30bcdfc54e63a91dd0a3f06eec7459e4a166e221588863`
- Constant repair: `1165089c35c6ed908fcb94592141ecee7ffa3d0ddfd2168ca7320d447e98589f`
- Nonconstant repair: `68850f670a8f63787b84586b573298d6da040ce50dba8271a5ddb9b2687a3130`
- Earth two-generation transfer: `63ab85291b63b567fe382631a661af9b96b4c0730f3a60a1b33183799dc6c999`
- Earth rejected transfer: `58cabd47f5a15516fa82f3219aae4768d5fee3c7a427a050b0e8a03f44178ad5`
- Oscillator rejected transfer: `7d3e31e91b772c5f87f3ca8cbdcd1482bf45f52b8a318325803cd3a`

A signed bundle of 134 entries, 19,770,152 bytes, was imported into a fresh
isolated recipient Vault. All six chains replayed identically from that
recipient. This demonstrates autonomous bounded revision, scoped rejection,
formal repair and model-relative prediction testing. It does not establish
new physical laws, field performance, real climate forecasts or future actual
observations.

Next scope: qualitatively different hypothesis operators, stronger transfer
comparators, formal reasoning beyond polynomial identities, and prospective
empirical validation for claims that can be measured. Preserve all three
evidence lanes without conflation.
