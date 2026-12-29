# Anti-Tautology Gate — formal truth versus meaningful repair

World Evolution v1 generated a formal residual repair for the false
identity `xy = x + y`, and recorded it as a selected repair. Although the
exact proof was correct, selection was scientifically unhelpful:
`xy = x + y + (xy - x - y)` reduces to a copy of the original left side.
The old proof and outcome are immutable; the usefulness audit records the
failure, rather than rewriting old results or claiming that the valid equality
is mathematically false.

## Independent two-stage adjudication (v2)

1. The existing exact Math Universe checker proves or refutes the revised
   polynomial identity under rational ring axioms. Preserve its formal verdict.
2. The Anti-Tautology Gate separately decides **research repair eligibility**.
   It rejects full-residual-addback provenance, syntactically/structurally
   identical left/right forms after limited cancellation and neutral-term
   reduction, and a copy of the original left expression inside the revised
   right-hand expression. It does not fully expand and equate every polynomial:
   doing so would reject *every* true identity, including correct binomial
   expansion. The gate also rejects unsupported rewrite provenance and
   complexity-increasing witness-only patches.

An independently registered structural rule may produce a useful rewrite with
a larger expression (e.g. expansion adds a cross-term), and a verified
non-increasing constant cleanup may fix a deliberately injected offset.
Both remain known algebraic reasoning, not evidence of originality or
a solved mathematical conjecture. The rule registry currently implements
binomial square expansion, distributive expansion and difference of squares,
and regenerates each candidate from the source AST rather than from the
calculated full residual. A correct independently derived cross-term may be
algebraically equal to the residual; *how it was constructed* matters, and
the deterministic denominator prevents renaming a residual copy as a rule.

This is a restricted structural/provenance screen and does not solve the
general mathematical problem of novelty, usefulness, or nontriviality.
Formal truth, complexity, usefulness and novelty remain different properties.
World Evolution v1 remains replayable under its original method; v2 is the
default for new revisions. A separate immutable audit can reject a historical
selection without changing a formal proof or content hash.

## Actual replayable results — 2026-12-29

- Source `xy = x + y`: exact counterexample (x,y) = (0,1).
  Both witness-only constant corrections still fail the formal proof.
  Full residual correction remains FORMALLY_ESTABLISHED, but its evolution
  status is now **REJECTED_TAUTOLOGICAL_REPAIR** with FULL_RESIDUAL_ADDBACK.
  No candidate is selected in the new v2 chain.
- Source `(x+y)^2 = x^2+y^2`: exact counterexample (1,1).
  The independent binomial-square rule derives
  `(x+y)^2 = x^2+2xy+y^2`, passes the complete rational proof and
  **INDEPENDENT_STRUCTURAL_REWRITE** gate. The separately generated generic
  residual-addback still fails usefulness even though formally true.
  This is a known identity, serving as a positive control, not a new law.

- Historical audit: `82a73a973f9c2643cc62b1ee680ba7d3f2cd5f345dcaefe485869a3238486188`
- Rejected residual v2 chain: `be121f95fc8c0a60252c74859999be72a98de3c712bb6618bc52576a232fbba5`
- Accepted binomial v2 chain: `24161f401a90366862c77a93fb509df0ab4860274fa7a20aea5b8294ba01506d`
- Signed 41-entry, 31,081-byte bundle independently imported and replayed,
  with prior v1 formal record retained.

```sh
python -m terramind --vault ./vault world-repair-audit HISTORICAL_OUTCOME_SHA
python -m terramind --vault ./vault world-evolve-run FALSE_REPORT_SHA --generations 1
python -m terramind --vault ./vault world-evolution-replay AUDIT_OR_CHAIN_SHA
```

Never promote a repaired statement as the original claim, an unresolved
theorem, or a novel discovery. The gate is a prerequisite for the planned
Computer Science research lab.
