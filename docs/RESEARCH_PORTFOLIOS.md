# Cross-domain DREAM research portfolios

A research portfolio coordinates registered independent laboratories with a
frozen selection of models, seeds and timestamp. It does not route arbitrary
natural-language requests into generated code, invent missing datasets, or
declare a domain solved. The default selection covers every currently
registered world model: exact 2-SAT, counterfactual Earth energy balance,
rational polynomial conjectures, harmonic physics, virtual plant water
systems, normalized two-body space orbits, abstract mineral materials, ocean
mixing, inertial spacetime clocks, finite statistical matter, regeneration-inspired
repair, exterior relativistic geometry, quantum evolution, flat cosmological
expansion and abstract marine resource cycling.

## Run a private research portfolio

```sh
python -m terramind.private_node research-plan --seeds 42
python -m terramind.private_node research-run PLAN_SHA --limit 6
python -m terramind.private_node research-status CHECKPOINT_SHA
python -m terramind.private_node research-replay CHECKPOINT_SHA
```

The first command prints a content-addressed plan. The second prints one
durable checkpoint address after **each completed campaign**. Save the latest
address: use it instead of the plan address on the next invocation to resume.
The final two commands accept the latest checkpoint. A crash during one
campaign may require repeating that campaign, but existing checkpoints remain
immutable. No background daemon or external action is implied.

An explicit model selection is available using `--models MODEL_A MODEL_B`;
use `world-capabilities` for exact identifiers. Use multiple distinct seeds
where the generator supports meaningful variation. Some generators use seeds
only to permute a fixed population; repetitions must not be interpreted as
independent evidence. There is a maximum of 32 campaigns per plan, and the
default execution budget is one campaign per invocation. The normal CLI also
supports these operations; private mode retains its separate local Vault,
network restrictions and explicit local-only command policy.

## Evidence and recovery

The plan freezes the entire campaign denominator and its order (seed, then
model). Checkpoints reference the full ordered prefix of completed summaries;
verification rejects omitted, duplicated, reordered or substituted jobs.
Resume replays the already completed prefix before using it. A structural
status check is not independent numerical or formal replay. Use
`research-replay` for recomputation. A completed portfolio can itself be
replayed through the normal peer evidence mechanism; private mode does not
export or serve it.

Every job reports its own evidence lane, scope, verdict counts and hash.
There is deliberately no aggregate scientific confidence score: a proven
algebraic identity is not comparable to a model-relative plant or orbital
result. An unsupported real-world claim remains unsupported.

## Space laboratory

The new `space.kepler-orbit.v1` world model explores a family of normalized
Newtonian elliptic two-body systems. Semimajor axis and gravitational parameter
are fixed at one. DREAM changes eccentricity; CHALLENGER calculates the
position and velocity trajectory using velocity Verlet with two step
refinements, independently solves Kepler's equation by bisection, and compares
energy and angular momentum against analytic invariants. Registered terminal
radius intervals may be supported, contradicted, or inconclusive under the
declared numerical tolerance. Coarse or nonconverging trajectories are
inconclusive, not evidence against gravity.

This is a natural-orbit model, not a calibrated astronomical prediction,
multi-body solver, relativistic model, or spacecraft trajectory planner.
Additional models require typed inputs, a versioned generator and independent
validator, explicit evidence scope and tests before inclusion.
