# DREAM WORLDS III — Mathematical Universe

An exact first-principles laboratory for universal polynomial identities over
the rational numbers Q. This is a genuine proof checker for a clearly bounded
mathematical fragment, not a general-purpose theorem prover and not an
algorithm for deriving new physical laws.

DREAM creates seeded symbolic polynomial conjectures and small mutations
through expression composition. Each conjecture freezes its entire typed AST,
axiom scope (rational ring arithmetic in x,y), parent (if any), issue timestamp,
and proof search budget. The supported grammar is rational constants,
variables x/y, addition, multiplication, negation, and nonnegative integral
powers 0–8 (formal polynomial exponent zero denotes the multiplicative
identity). Parse depth, nodes, rational bit growth, degree and grid size have
explicit bounds. No string expressions or arbitrary generated code execute.

## Exact Challenger

First compute conservative per-variable degree bounds dx, dy syntactically,
independently of polynomial coefficient normalization. A true polynomial
identity over Q of degrees at most dx and dy is determined by its values
on a Cartesian grid with dx+1 and dy+1 distinct rational numbers in each
variable. This follows from the univariate root bound applied successively.
Evaluate both expression trees directly with exact fractions at every grid
point. A single verified unequal rational result is a complete counterexample
to the universal identity.

If the entire degree-complete grid agrees, independently normalize both
expressions to sparse rational polynomial coefficient maps using exact ring
operations. A result is FORMALLY_ESTABLISHED only when those maps agree
as well. Preserve exact point values, degree bounds and normalized coefficients
as the checkable proof certificate. A disagreement between checkers or a
resource-exhausted grid/arithmetic computation remains INCONCLUSIVE. The
engine does not mistake absence of an observed counterexample for a proof.

All proof and counterexample rows are marked
EXACT_FORMAL_COMPUTATION_NOT_OBSERVATION. The proof is relative to the declared
axioms and expression domain; inference about physical reality must use a
separate empirical or model claim. The shared evidence validator forbids
a simulator from assigning a formal proof verdict.

## Run

```sh
python -m terramind world-capabilities
python -m terramind --vault ./vault world-generate math.rational-polynomial-identity.v1 --seed 42
python -m terramind --vault ./vault world-challenge CAMPAIGN_SHA
python -m terramind --vault ./vault world-replay SUMMARY_SHA
```

To challenge a custom conjecture, use an inert world JSON definition with the
registered model and claim `universal_rational_polynomial_identity` and a
left/right AST. The existing `world-create` performs structural validation.
Future mathematical modules can add richer typed grammars and independently
checkable proof formats without silently extending this proof system beyond
its domain.

## Executed exact benchmark — 2026-12-29

The actual computation evaluated a 13-conjecture frozen campaign generated
by deterministic seeded composition: six true identities derived from varied
algebraic forms, six false coefficient/constant mutations and one identity
deliberately outside the registered degree budget.

- 6 FORMALLY_ESTABLISHED by degree-complete exact rational evaluation and
  independent polynomial normalization.
- 6 CONTRADICTED_IN_SCOPE by exact rational witnesses.
- 1 INCONCLUSIVE because the degree-complete check exceeded its declared budget.

These are calibration/rediscovery cases using algebraic laws, not claims of
previously unknown theorems. No empirical data were needed or fabricated.
The normal proofs, counterexamples and unresolved result were preserved.

- Campaign: `f297327ea2e7ae6be8886f7b17a97fa824d87561f9c6d2dc5928893424dda8a2`
- Summary: `7acacfad9864596289e1236fa7f7c4b45fbe9cf1026439c281fcccefeef19ece`
- Signed 41-entry, 36,148-byte evidence bundle imported into an isolated local
  recipient Vault; replay reproduced the exact original result.

## Cross-lane demonstrator

For the existing simulated oscillator world with mass 1 kg and stiffness
4 N/m, the exact derivative of modeled energy under its declared equation
is 4xy + y(-4x) = 0, where x is position and y is velocity. The Math Universe
independently established this polynomial identity. The numerical Physics
report remains SIMULATION_SUPPORTED; the mathematical property is
FORMALLY_ESTABLISHED under the specified equations. Neither is an empirical
measurement. This is a known invariant, not a newly discovered law.

- Physics report: `65daa6a5799bdac273789b7159f2f9b013939d6d04fc95f99232a2026dd5e946`
- Exact first-principles proof: `67c5a89fe98a9a6d035d52cefa2577ae4767cae9fdf5efcb7030be8d5976ec72`
- Signed joint bundle: 7 entries, 732,507 bytes. The recipient independently
  reproduced the exact proof. The cross-reference here is an explanatory
  pairing, not a general automated cross-lane adjudicator.

Together with the Physics and Counterfactual Earth laboratories, TerraMind now
has executable early implementations of all three Dream Worlds. Existing
empirical DREAM, ORACLE and Invention Engine pathways remain distinct.
Future milestones: wider first-principles domains, more powerful conjecture
search and verified proof certificates, nontrivial physical invariants, and
world-level evolutionary promotion without collapsing evidence lanes.
