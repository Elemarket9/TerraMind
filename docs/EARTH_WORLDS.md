# DREAM WORLDS II — Counterfactual Earth laboratory

An executable, transparent **illustrative** linear energy-balance model. It
does not claim to represent the full Earth or predict effects of atmospheric
CO2 concentrations. The modeled state is a temperature anomaly (K), with
constant net forcing F (W/m²), feedback λ (W/m²/K), heat capacity C (J/m²/K)
and a declared initial anomaly:

`C dT/dt = F - λT`.

The closed-form equilibrium is F/λ, relaxation timescale C/λ. Every world
uses explicit SI units and marks its trajectory as model-generated, not
observations. A reference world has eight independently parameterized child
worlds changing only forcing, feedback or heat capacity. The model cannot
answer questions about removal of the Moon, actual climate projections or
unmodeled feedback mechanisms. Such questions remain untested.

DREAM freezes all nine world definitions before assessment. CHALLENGER runs
implicit trapezoidal integration at three resolutions, independently runs
explicit RK4 at finest resolution, and compares the analytical exponential
relaxation. It separately integrates net radiative flux along each numerical
trajectory and checks against changes in modeled stored heat, with declared
numerical tolerances. A coarse step outside the explicit solver's conservative
stability bound is inconclusive. A claimed terminal interval contradicted by
the checked trajectory receives a scoped contradiction, never a declaration
about all real Earth systems.

The report contains reference versus counterfactual anomaly differences at
the same elapsed times, trajectory refinements, solver disagreement,
equilibrium/timescale and energy residual. These are model-dependent
differences; this first laboratory has no calibrated actual-world uncertainty
or observed climate claim.

## Run

```sh
python -m terramind --vault ./vault world-generate earth.linear-energy-balance.v1 --seed 91
python -m terramind --vault ./vault world-challenge CAMPAIGN_SHA
python -m terramind --vault ./vault world-replay SUMMARY_SHA
```

## Executed model experiment — 2026-12-29

Nine worlds ran and all nine passed the specified **SIMULATION_SUPPORTED**
criteria. Over a modeled 3,650-day horizon with constant feedback 1.5 W/m²/K,
heat capacity 100 million J/m²/K and zero initial anomaly:

- reference forcing 2 W/m²: 1.321569 K terminal anomaly;
- counterfactual forcing 4 W/m²: 2.643139 K terminal anomaly;
- reference forcing and half feedback: 2.416185 K;
- reference forcing and double heat capacity: 1.208093 K;
- forcing zero with zero initial anomaly: exactly zero.

These values are mathematical outputs conditional on the specific illustrative
model and parameters; they are not observed temperatures or actual climate
forecasts. All nine are independently replayable; no novelty is claimed.
The controlled tests also demonstrate an inconsistent terminal interval and
a numerical stability failure without claiming a physical law was falsified.

- Campaign: `bfe6dd57bdb5347e82e8d61d277fb50e57847fce9e595c0d6fe242bf73e76f5a`
- Final summary: `488a71d4bf88623cdd565eaedf468c7d37b03df1acc9ac1c7aab25397990df01`
- Signed 29-entry, 6,482,267-byte evidence closure imported into a separate
  recipient Vault; the recipient independently replayed the identical result.

Future work: alternative bounded models, uncertainty sweeps and real independent
calibration/validation. Keep model-relative and empirical verdicts separate.
