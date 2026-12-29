# TerraMind — DREAM WORLDS: counterfactual laboratories and first-principles Challenger

**Status:** proposed engineering contract, not yet an implemented simulator. This
extends the Invention Engine and preserves all existing observations, forecasts,
rejected candidates, hashes and peer-replay contracts. The goal is to investigate
worlds and systems not yet observed, on Earth and beyond, while keeping each
claim's evidence scope explicit.

> DREAM may imagine freely. CHALLENGER must distinguish what is mathematically
> established, what is supported inside a model, and what is verified in reality.

## 1. Three complementary evidence lanes

| Lane | Appropriate claim | What a passing check means |
| --- | --- | --- |
| EMPIRICAL | Observed signals, actual-world forecasts, measured properties | The claim met the registered criteria on specified observations, with uncertainty and limitations. |
| SIMULATION | A predicted behavior of a model, hypothetical world or hypothetical design | The declared model produced that behavior across the registered numerical tests. Model support is conditional, not proof that nature or an actual device behaves that way. |
| FIRST_PRINCIPLES | A mathematical identity, invariant, contradiction, constraint or theorem | A specified property has a reproducible formal proof relative to its axioms, or passed a clearly limited consistency check. Numerical sampling alone is not a proof. |

An idea does not fail just because historical data are absent, because a
database does not list the invention, or because a solver does not yet exist.
It remains UNTESTED or INCONCLUSIVE. A contradiction rejects the particular
claim **under its declared assumptions**, not every possible revision.

These lanes are not a simple confidence ladder. A mathematical theorem can be
proved without observations. A counterfactual model can be numerically sound
without being a theory of our universe. Only independent real evidence supports
claims of actual real-world performance, predictive accuracy or clinical safety.

## 2. Shared WORLD object and immutable evidence lineage

Define an extensible, versioned world schema in the existing content-addressed
Vault. Every model/world records:

- world ID (canonical content hash), parent world IDs, domain tags and whether
  it represents an observed system, idealized approximation or counterfactual;
- explicit state variables, units/dimensions, axioms/laws, boundary and initial
  conditions, parameter values and uncertainty;
- baseline world and changed parameters, including which laws are assumed
  unchanged, which are being hypothesized, and why;
- registered solver, implementation/version hash, numerical precision,
  integrator, step size, horizon, random seed and resource budgets;
- source observation/evidence hashes separately from generated simulation
  artifacts, and calibration assumptions where appropriate;
- testable prediction or precise mathematical property, falsification criterion,
  convergence criteria, failure modes, appropriate controls and baseline
  comparisons.

Every trajectory, numerical residual, formal proof artifact, failed solver
run and verdict is content-addressed. Label synthetic observations explicitly
as SIMULATED, never BARSACK observations. A model trained on simulated data
must retain that provenance; it cannot establish empirical accuracy by scoring
against its own generated worlds.

Do not execute arbitrary generated programs, generated shell commands, or
unreviewed solver plugins. Decompose discovery into inert expressions, typed
initial/boundary conditions, graphs and versioned registered solver interfaces.
Local research budgets are configurable; calculations can checkpoint, resume and
be distributed among independently operated nodes.

## 3. DREAM WORLD 1 — Physics laboratory

Build a solver registry rather than claiming one simulator correctly implements
all physics. Start with mathematically inspectable nonhazardous toy systems:

- natural two-body orbital motion or coupled oscillators;
- idealized mass-spring/elastic networks and simple passive mechanical
  behavior, not assertions of real material strength or manufacturability;
- benign diffusion and closed stock/flow systems where conservation and
  analytic limiting cases are understood.

Represent a change using dimensionless ratios where possible. For a
counterfactual gravitational model, vary the coupling within the declared
model rather than claiming that changing a dimensional constant in isolation
uniquely specifies a new universe. Track which reference scales are held fixed.

DREAM proposes diverse parameter sets, component graphs and mechanisms,
including unusual assumptions. The solver produces time histories and derived
properties. CHALLENGER checks dimensional consistency, applicable conservation
laws, positivity/domain constraints, stability where required, solver accuracy,
and independently reproducible limiting cases. Nonconvergence, numerical
overflow, unvalidated regimes or insufficient resolution return INCONCLUSIVE,
not an automatic physical rejection or approval.

A single run for 1,000 steps is not evidence of existence. Require step
refinement, error bounds or tolerance convergence, alternative integration
methods where practical, perturbation tests and long-enough horizons for the
specified claim. A stable idealized lattice does not establish a novel real
material; later material models and independent measurements are required.

## 4. DREAM WORLD 2 — Counterfactual Earth

Start with a small transparent energy-balance and resource-flow laboratory,
not a global general-circulation model. Define reference and counterfactual
worlds with the same validated solver, independently versioned assumptions,
and explicit interventions. Examples: altered incident energy, reflectivity,
or effective heat capacity, and exploratory changes to simplified environmental
forcing. When a proposed intervention cannot be represented by the current
model (e.g. all effects of removing the Moon), mark that claim UNTESTED rather
than pretending a toy approximation resolves the real system.

- Preserve boundary conditions, conservation of modeled mass/energy and
  numerical error over the duration of the run.
- Compare to unperturbed reference worlds and analytic equilibrium/relaxation
  limits. Sweep uncertainty, interaction effects and initial conditions.
- Where a real-Earth version of a model is tested against observations,
  separate calibration and independent verification. Do not infer truth of
  an unobserved counterfactual from the baseline fit alone.
- Produce difference trajectories and uncertainty ranges, with units and
  sensitivity to assumptions. An unresolved or qualitatively different
  model is a competing explanation, not a settled climate claim.

## 5. DREAM WORLD 3 — Mathematical universe

Extend existing symbolic GENESIS and Wide DREAM from fitting equations to
proposing well-formed identities, conjectures, relations, recursive definitions
and algorithmic invariants. ASTs/typed symbolic objects permit rich search
without arbitrary code execution.

CHALLENGER receives the exact axioms, variable domains, quantifiers and property
to establish. Independently perform:

1. Parse and type/dimension checks; verify the stated domain rather than
   silently extending a function beyond it.
2. Search for counterexamples with exact integers/rationals, interval bounds
   or controlled numerical checks. A valid counterexample falsifies a universal
   claim; floating-point anomalies must be verified before being called one.
3. Where appropriate, normalize symbolic expressions, derive an algebraic
   proof or use a registered theorem prover with a checkable proof certificate.
   Record assumptions and the exact statement actually proved.
4. Check limiting cases, singularities and branches. A valid singularity
   (e.g. a stated pole outside the domain) is not itself a contradiction;
   divergence must be evaluated against the claimed property.
5. A bounded search that finds no counterexample is **not** a proof. Preserve
   unresolved conjectures, undecidable cases and resource-limited searches
   as INCONCLUSIVE with the strongest available test evidence.

Pure mathematics does not require an empirical prediction to be mathematically
true. A physical theory built from a formula does require a testable physical
prediction and independent observation before being classified as empirical.

## 6. Scope-aware CHALLENGER verdicts

Each result identifies its **claim**, **lane**, **assumptions/world hash**,
**validator version**, **method**, **observations or calculated outcomes**,
**uncertainty**, **failure reason** and **limitations**. Use explicit states:

- PROPOSED / UNTESTED: no completed applicable check.
- INCONCLUSIVE: missing data, unsupported domain, numerical instability,
  timeout, conflicting evidence or incomplete proof.
- CONTRADICTED_IN_SCOPE: a valid counterexample, invariant failure or falsifying
  result under the registered assumptions. Preserve the failed branch.
- CONSISTENCY_CHECKED: specified finite consistency checks passed; no proof
  of general consistency.
- FORMALLY_ESTABLISHED: checkable proof of the exact stated property under
  the declared axioms and domain.
- SIMULATION_SUPPORTED: registered model/solver checks passed, including
  robustness and convergence, for the specified world only.
- EMPIRICALLY_SUPPORTED: independently collected observations met the frozen
  claim and acceptance criteria.
- EXTERNALLY_VALIDATED: appropriate independent domain review and real-world
  tests, where a physical or health-related claim requires them.

These verdicts can coexist for separate properties of the same candidate.
For instance, conservation can be formally established, a behavior can be
simulation-supported, and its real-world feasibility still UNTESTED. Do not
promote a simulator's output or a peer vote into a real-world observation.

## 7. ORACLE, EVOLUTION, VAULT and decentralized replication

ORACLE timestamps each claim before evaluation: target, world ID, conditions,
units, predicted range, uncertainty, comparison and falsification protocol.
Do not revise issued predictions after observing their outcomes. Track purely
model-relative forecasts separately from prospective real-world forecasts.

EVOLUTION searches alternative graphs, worlds, symbolic expressions and
parameters. It records the full attempted denominator, evaluates with the same
frozen comparators, preserves every negative result and avoids tuning on a
sealed holdout. A mutation is a new content hash, not a rewrite of history.
Selection can promote within a specific evidence lane; promotion cannot switch
evidence lanes by implication. A subsequent challenge can append a retraction.

VAULT preserves complete simulation and proof traces subject to selected
resource budgets. Independent nodes exchange signed evidence closures, verify
model and data identities, and replay a selected experiment without requiring
the original node or central cloud. Agreement establishes reproducibility
within the model or proof system, not that shared assumptions are true.

## 8. Build sequence (separate PRs)

1. WORLD schema, evidence lane registry, immutable predictions and validator
   outcome contract, plus integration with existing invention/peer schemas.
2. Physics laboratory: exact or independently checkable natural-system
   benchmark, with solver convergence, conservation and perturbation tests.
3. Counterfactual Earth laboratory: transparent energy-balance model,
   declared changes, sensitivity, control and reference worlds.
4. Math universe: inert symbolic conjecture grammar, exact counterexample
   checks and a small sound proof/certificate checker, then extend the
   registered proof and solver catalogue.
5. Evolution and peer challenge integration: compare worlds/solvers, propagate
   provenance and contradictory evidence, independently reproduce outcomes
   and publish scientific limitations.

More complex materials, fluids, energy, astronomy, ecology and other domain
models can be added through registered methods with appropriate evidence.
High-consequence scientific research remains subject to appropriate
authorization, expertise and validation; do not execute hazardous experiments
or deploy generated designs autonomously. Research freedom does not require
uncontrolled access to external systems.

## 9. Mandatory proof gates

- Demonstrate at least one real first-principles benchmark with a genuinely
  checkable proof or exact counterexample; unproven numerical checks remain
  correctly labeled.
- Demonstrate an unobserved parameter world for a natural physical system,
  with reproducible state trajectory, analytic/independent comparison,
  conservation and step-refinement checks.
- Deliberately introduce invalid conditions, a conservation violation,
  a numerically unstable step and an unsupported claim. Each receives its
  correct scoped contradiction or inconclusive outcome, never a false pass.
- Preserve a mathematically coherent candidate without empirical observations,
  and demonstrate that it is NOT labeled real-world verified.
- Demonstrate reference/counterfactual results, uncertainty and explicit model
  applicability. Verify simulated data cannot be accepted as measured data.
- Recreate the world, inputs, solver result and adjudication from an isolated
  peer Vault; verify exact or explicitly tolerance-qualified replay.
- Existing tests pass on the exact proposed commit; report all candidates,
  solver failures, actual proofs, model support and empirical validation
  separately. Report no discovery if none was established.

No deadlines. Each phase ends when its claims, methods, limitations and
reproducibility satisfy these gates. TerraMind may write new hypotheses about
possible worlds; the evidence must always say precisely what has been shown.
