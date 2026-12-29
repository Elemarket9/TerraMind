# CS-01 — the 2-SAT proof and challenge laboratory

Run locally, without an account, model service or external actions:

```sh
python -m terramind --vault ./research-vault world-generate cs.two-sat.v1 --seed 47
python -m terramind --vault ./research-vault world-challenge <campaign-hash>
python -m terramind --vault ./research-vault world-replay <summary-hash>
```

The frozen campaign registers the standard SCC procedure and two intentionally
incorrect competing rules (drop the second clause implication; invert the
assignment). Negative controls are not promoted. The challenge preserves exact
original formula, answer, certificate, independent certificate result, bounded
truth-table oracle result and graph-work counts for every case. It includes all
2,048 subsets of the eleven canonical two-variable clauses (including units,
tautologies and the empty clause), all 1,794 subsets of at most three clauses
from the 22 canonical three-variable clauses, plus four noncanonical syntax
cases in each family. Eight larger seeded cases include planted solutions and
contradictory chains reaching 4,096 variables. The two controls are each checked
against the entire two-variable family. This is a reproducible finite
calibration set, not an empirical claim about all formula distributions.

An operator can also create an inert world definition via `world-create`, with
model `cs.two-sat.v1`, domain `COMPUTER_SCIENCE`, lane `FIRST_PRINCIPLES`,
evidence kind `EXACT_FORMAL_COMPUTATION_NOT_OBSERVATION`, claim
`{"kind":"correct_decisions_on_frozen_instances"}`, protocol
`{"oracle_max_variables":8}` and parameters such as
`{"algorithm":"scc","formula":{"variables":2,"clauses":[[1,2],[-1],[-2]]}}`.
Use the standard world envelope (schema, creation time, seed and parent).
All literals are nonzero signed integers bound to declared variables, never
executable expressions. Empty conjunction is true; any empty clause is false.
Duplicates and tautologies are legal. A local run allows at most 10,000 variables
and 50,000 clauses; exhaustive enumeration is restricted to at most 8 variables.

## General correctness argument for the known theorem

For every nonempty clause `a OR b` (a unit repeats its one literal), add both
implications `NOT a -> b` and `NOT b -> a`. A truth assignment satisfying the
formula must satisfy every implication: if its antecedent holds, its consequent
must hold. Conversely a failed clause makes its antecedents true and consequents
false, so satisfying both implications is sufficient.

If a variable and its negation belong to the same strongly connected component,
the two paths require each literal to imply the other. Whichever literal is
true forces its complement true, impossible. Each UNSAT path certificate is
checked against *original clauses*, independently of SCC labels; an empty
clause has its own certificate.

Otherwise collapse SCCs to a directed acyclic graph. Opposing literals are in
different SCCs. Negating both endpoints reverses every implication edge, giving
a complementary reversed component graph. Number components topologically
(source to sink) and set each variable true exactly when its positive component
is later than its negative component. If an edge from true literal u to false
literal v existed, its order and complementary edge would imply
rank(NOT u) < rank(u) <= rank(v) < rank(NOT v) <= rank(NOT u), a contradiction.
Thus every edge and every clause is satisfied. The assignment verifier evaluates
every original clause directly, rather than trusting this construction.
Iterative Kosaraju finishes vertices on the original graph, then explores the
reversed graph in decreasing finish order: each traversal gets exactly one SCC;
the resulting component identifiers topologically order the original SCC DAG.

## Complexity and evidence

With n declared variables and m clauses, there are 2n vertices and at most 2m
edges for nonempty clauses. Array-indexed adjacency-list construction, two
iterative DFS passes and at most two BFS witness searches require O(n+m)
graph work and O(n+m) memory in the standard word-RAM/adjacency-list model.
Counters explicitly check the two passes visit all vertices and each edge
once; witness scans are bounded by two further edge passes. Empty-clause
early exit uses no graph. Independent certificate membership uses a Python set
(expected constant-time lookup); exhaustive verification costs up to O(2^n m)
and is deliberately limited to small instances. Serialization and Python
overhead are outside the graph-work metric; no wall-clock or global
implementation speed record is claimed.

A finite campaign is formally established **for its checked instances only**.
The general argument above is the familiar 2-SAT criterion, not a new theorem
or unrestricted machine-checked proof. The negative controls demonstrate that
a plausible implication rule or correct-looking SAT label is insufficient.
No finite benchmark implies P=NP, P≠NP, or a lower bound for general 3-SAT.
The signed Vault replay uses the same frozen algorithm version; certificate
checking is independent of the solver. A peer signature alone is not a proof.

The solver and exact verifier are local mathematical tools. No deployment,
access to external systems, or attack is performed. Any future consequential
discovery requires separate impact, countermeasure and disclosure analysis.
