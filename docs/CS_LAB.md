# TerraMind Computer Science Lab — constrained proof, algorithms and protective measures

**Status:** implementation specification. P versus NP remains open; see the
[Clay Mathematics Institute's official problem description](https://www.claymath.org/millennium/p-vs-np/).
This lab does not claim to solve it. A theorem within a restricted computation
model is not a separation of unrestricted P and NP.

> DREAM invents a precise candidate. CHALLENGER checks its correctness,
> usefulness and scope. EVOLUTION preserves failed attempts. VAULT retains
> proofs and counterexamples. Consequential findings carry defensive impact
> and mitigation analysis before release.

## 1. Entry requirement: proof AND nontriviality

The [Anti-Tautology Gate](ANTI_TAUTOLOGY.md) is mandatory for any automatic
repair. Never infer a theorem from adding its entire residual back to the
original expression, copying the proposition to be proved, circular reasoning,
changing the computational model without disclosure, or merely passing finite
examples. An independently derived identity may normalize to equality, so
test derivation provenance and the exact argument rather than banning all
true identities. Preserve mathematically valid but unhelpful repairs as
rejected research candidates. The gate is a scoped check, not a universal
novelty or proof oracle.

Every claim must identify syntax/semantics, model of computation, input
representation, quantifiers, cost measure, resource budget, proposed
algorithm/invariant/proof, independent checker, expected behavior, limits and
falsifying evidence. Formal proof, finite instance verification, observed
benchmark performance and novelty are different evidence classes.

## 2. Target CS-01 — build and prove a 2-SAT solver

Known calibration problem, not a novel theorem: satisfiability of formulas in
CNF with at most two literals per clause is decidable in polynomial time.

- Inert formula format: numbered Boolean variables and signed literals;
  explicit unit/empty clauses, duplicates and tautologies, no execution of
  generated code. Freeze each formula and its size parameters.
- DREAM generates competing candidate implication rules and solution
  procedures. Establish the standard implication-graph method as the
  strong reference: for clause a OR b, add NOT a → b and NOT b → a.
- CHALLENGER verifies the precise SCC criterion: a formula is unsatisfiable
  if some variable and its negation are mutually reachable. For SAT,
  independently check the proposed assignment against **every** original
  clause; for UNSAT, verify two opposing implication paths or an appropriate
  certificate. Check completeness and correctness of the algorithm's
  general argument, not only individual test cases.
- Use adjacency-list analysis and an iterative SCC implementation to verify
  the claimed O(n+m) graph work under explicit RAM-model/input assumptions.
  Distinguish the proof of the algorithm's general bound from measured
  wall-clock scaling.
- Exhaustively enumerate tractable small canonical formulas and assignments,
  including edge conditions and malformed inputs. Check against an
  independently implemented exhaustive truth-table oracle within a stated
  resource bound; use seeded, frozen larger cases with certificate checking.
- Acceptance: all supported input semantics, correctness invariants, SAT/UNSAT
  evidence and linear graph-work accounting are independently checked.
  Rediscovery of a known algorithm establishes calibration, not novelty.

## 3. Target CS-02 — restricted satisfiability-query lower bound

Require a precise model rather than an ambiguous claim of proving P ≠ NP.

The first model is **deterministic assignment-query satisfiability**: unknown
predicate f on n Boolean bits, supplied only through exact evaluations f(x)
for chosen complete assignments. No formula representation, partial assignment
oracle, structural access or extra information is provided. The predicate
family contains the all-zero function and every singleton-positive function.
These can be represented by suitable constrained Boolean formula families,
but their representation is hidden in the query model.

Claim to derive and check: deciding whether there exists any satisfying input
requires 2^n queries in the deterministic worst case in this model.
The standard adversary argument answers zero to every query. If an algorithm
decides UNSAT before all distinct assignments have been queried, an
unqueried assignment can make a singleton-positive predicate indistinguishable
from all-zero for the observed transcript, invalidating its answer. Exhaustive
search attains the bound. This is a known elementary information-limited
lower bound, useful as a calibration target.

DREAM should generate proposed bounds, adversarial models and alternative
strategies; CHALLENGER verifies the model, quantifiers, adversary construction,
distinct-query accounting and indistinguishability arguments. For bounded n,
simulate the finite adversarial transcripts and verify exact witnesses;
for the general lower bound, independently verify the symbolic argument.
Repeated queries do not supply extra information.

This gives **a lower bound in a black-box model**, not a lower bound for
algorithms given an explicit 3-CNF formula. Formula structure can be exploited
in the unrestricted problem. Randomized algorithms, partial-assignment
oracles, circuit models, proof systems and general Turing-machine complexity
require separate stated models and valid proof arguments. No finite benchmark
or exponent extrapolation can establish an unrestricted asymptotic barrier.

## 4. Target CS-03 — evolve exact SAT heuristics

An invention benchmark for a correct, deterministic DPLL-style solver with
unit propagation and full branching. Heuristics may choose variable ordering,
polarity, clause order and lawful backtracking strategy; they may never skip
required branches, suppress contradictions or treat timeout as UNSAT.

- Create versioned inert heuristic parameter representations and registered
  transformations, not arbitrary generated executable programs.
- Freeze formula families, seeds, generator versions, train/selection and
  independent confirmation sets. Include random 3-CNF and structured
  benchmarks, satisfiable and unsatisfiable cases and adversarial size classes.
  Train and holdout formulas may not be identical or generated through
  leakage of the target solution.
- For small instances, compare exact answers with independent exhaustive
  enumeration. For larger cases, check satisfiable assignments and explicit
  unsatisfiability proof/search certificates, or an independently trusted solver
  with auditable verification. An unchecked timeout is INCONCLUSIVE.
- Measure exact search node count, propagations, resource use, wall-clock
  time with repeated controlled runs, and timeouts. Compare with multiple
  well-defined baseline heuristics using the identical underlying solver,
  node/time budgets, hardware, formula sets and verification overhead. Do not
  claim an industry-wide speed record from a narrow baseline comparison.
- EVOLUTION proposes alternative heuristics, freezes candidate denominator
  and acceptance rules, validates on unseen families/seeds, and archives
  every unsuccessful variant. Any wrong answer or invalid certificate rejects
  the candidate; preserve the counterexample. Improvement in average performance
  is not a proof of polynomial worst-case complexity. Require non-regression
  on correctness and predeclared robustness gates; do not select from holdout.
- A potentially improved candidate gets a narrowly quantified result with
  uncertainty, worst cases and baseline scope. General asymptotic complexity
  requires a separately checked proof under explicit assumptions.

## 5. Consequential discovery: protective-measures companion

Research must not create a dangerous asymmetry where TerraMind finds a way
to break an important system but gives no thought to protection. Attach a
separate versioned impact-and-countermeasures record to consequential results:

- identify the affected assumptions, systems and threat or failure class
  at an appropriate non-operational level; record who could be affected;
- document uncertainty, existing protections, mitigations, resilience and
  recovery options, and the evidence conditions needed to compare them;
- prioritize defensive fixes and risk-reducing research with independently
  validated protective measures, not merely a confident claim that a
  countermeasure exists;
- preserve unresolved protective gaps, qualified reviewer sign-off and a
  responsible disclosure plan. High-consequence evidence and any potentially
  hazardous enabling details are withheld from uncontrolled delivery pending
  appropriate review;
- for a result that could materially change computational security, focus
  on authorized defense assessment and migration to independently reviewed
  protections. No autonomous intrusion, live-system experimentation, secret
  recovery, unauthorized access, or automated publication/deployment of a
  hazardous technique.

A mathematical breakthrough may be beneficial and harmful in different
contexts. Do not equate a theorem with immediate practical defeat of every
cryptographic system; actual attack and mitigation feasibility depend on
models, constants, input sizes, implementation and evidence. Where useful,
record alternative defensive designs and their verified limitations. Do not
claim a complete countermeasure until appropriate evidence supports it.
Follow the [Virtual-to-Real handoff](VIRTUAL_TO_REAL.md) for real-world testing,
and retain human control for external actions.

## 6. Implementation and proof gates (separate PRs)

1. CS-01: typed formula schema, exact witnesses and implication-graph proof
   checker, brute-force comparison, resource accounting and replay.
2. CS-02: typed query model, deterministic adversarial transcript checker,
   formal lower-bound certificate and explicit model restrictions.
3. CS-03: exact DPLL solver benchmark, seeded heuristic generator and
   independent Challenger, frozen heldouts, bounded evolution and complete
   failure archive.
4. Scope-aware impact/countermeasure dossier, subject to appropriate
   verification and disclosure, integrated with signed evidence exchange.

Use existing local-first Vault, deterministic content-addressed records,
DREAM, CHALLENGER, ORACLE, EVOLUTION and peer signatures. Evidence lanes remain
separate: a proved restricted-model result, empirical computational performance
under stated conditions, and a wider unresolved conjecture are not equivalent.
Preserve all unsuccessful proofs and counterexamples. Do not claim that
any of these three starter benchmarks settles P versus NP. No deadlines;
each milestone ends when its actual proof/verification gates are met.

Reference: [Clay Mathematics Institute, P vs NP](https://www.claymath.org/millennium/p-vs-np/)
(checked Dec 29, 2026). The benchmark formulations above are engineering
proposals for this repository, not new mathematical results.
