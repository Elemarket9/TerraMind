# DREAM WORLDS — shared engine and Physics laboratory

The first executable [Dream Worlds](DREAM_WORLDS.md) milestone is a local
content-addressed world engine and an idealized natural harmonic oscillator
laboratory. Model-relative claims are not historical observations. The model is
undamped one-dimensional motion with declared mass, spring stiffness, initial
position and velocity; altered parameters express counterfactual systems,
not altered fundamental constants of the actual universe.

## Invariants and independent checks

DREAM creates a reference and six parameter worlds under a frozen seeded
campaign. Each world is inert, versioned data: model, domain, evidence lane,
parent, parameter values, solver settings, claim and issue timestamp. The
registry is fixed to reviewed implementations; no arbitrary expression
execution, unregistered solver or external action. All simulation trace rows
are labeled MODEL_GENERATED_NOT_OBSERVATION. No empirical or formal-proven
verdict can be assigned by the simulation lane.

CHALLENGER evaluates velocity Verlet at three resolutions (512, 1,024 and
2,048 steps by default), independent fourth-order Runge–Kutta at the finest
resolution, and the closed-form solution. It checks decreasing normalized
state error or a tighter error floor, energy drift, analytic accuracy of both
solvers, and agreement between them. The relative energy tolerance is 0.0005
and normalized position/velocity tolerance 0.002 by default. A step outside
Verlet's harmonic stability condition produces INCONCLUSIVE, not a false
rejection of a physical hypothesis. A registered terminal-position interval
can be contradicted only after the model trajectory passes numerical checks
and the analytic value exceeds the interval beyond the specified margin.

The full finest-step trajectory of both solvers, analytic solution and
calculated energy is preserved. Binary64 numerical output is exactly
replayable in the tested environment; heterogeneous platforms may require
a future explicitly tolerance-qualified replay protocol. A simulation-supported
result is limited to this declared model, not evidence of actual materials,
hardware, orbital behavior or a new physical law. Unknown world models fail
closed. The shared schema rejects generated executable code and evidence-lane
substitution.

## Run

```sh
python -m terramind world-capabilities
python -m terramind --vault ./vault world-generate physics.harmonic-oscillator.v1 --seed 42
python -m terramind --vault ./vault world-challenge CAMPAIGN_SHA
python -m terramind --vault ./vault world-replay RESULT_SHA
python -m terramind --vault ./vault world-create INERT_WORLD_JSON
```

Campaigns require the entire deterministic generated denominator, and summaries
bind each result to that world exactly. Sign and share evidence via the existing
peer commands; recipient replays independently without the original node.

## Actual counterfactual model experiment — 2026-12-29

These are *actual computed simulated trajectories*, not measured observations.
Seven declared mass/stiffness worlds, all seven SIMULATION_SUPPORTED.
The explicit false terminal-position claim was CONTRADICTED_IN_SCOPE, and the
deliberately unstable step was INCONCLUSIVE. For example at mass 1 kg and
stiffness 4 N/m, the model period halves from approximately 6.283185 s to
3.141593 s. This is a known analytic reference behavior used to establish
the simulator's validity, not a novel discovery.

- Campaign: `b07c35e65da674c3245b6f9037f5e86783b6c9be0975275c6d4d3a5052b5dd06`
- Summary: `17237d6706b829262675b4db66f969ac7f87cc04c87ae36163c1871324d08208`
- Scoped contradiction: `7e2dcdff189b5a2e5bee215659e8e29988a5ad1c7dd30ccf2c196bffbd9e67a9`
- Inconclusive unstable step: `c180b8a25ca563b34f144255b47c52987ab398f6357506f8d09243d7e11010bd`
- Signed 28-entry, 5,133,682-byte bundle imported into an independent local
  recipient Vault; its offline replay produced the identical campaign result.

Next laboratories: counterfactual Earth energy-balance models and exact
mathematical conjecture checks. More complex physical solvers remain unbuilt.
