# Question-driven symbolic mechanics

This first mechanics reasoning lane handles unfamiliar questions about static
mechanical equilibria, hovering, net-force balance and restoring forces. It is
not a general natural-language theorem prover. It does not infer real force
laws from bibliographic search results, alter gravity, or provide instructions
for physical human experiments. Unsupported fields retain an inconclusive
verdict. Existing question investigation v1 reports remain replayable.

## Formal model and search

DREAM explores a finite, explicit space of dimensionless polynomial net forces
`F(x) = c0 + c1*x + c2*x^2 + c3*x^3`. The initial budget enumerates 81 distinct
coefficient vectors (each coefficient in {-2, 0, 2}) and five candidate positions.
For each of the 405 pairs, DREAM shifts the polynomial around the candidate
position using exact binomial arithmetic to classify local force direction.
This is a calibration search over hypothetical laws, not a search over measured
forces or an assumption that the law is physically realizable. The proof
checker itself supports arbitrary bounded integer coefficients through degree 8
and bounded integer candidate positions.

CHALLENGER independently derives local coefficients with iterated polynomial
derivatives, Horner evaluation and exact fractions. If the constant coefficient
is nonzero there is no equilibrium at that point. Otherwise, if the first
nonzero term is `a_k*h^k`, the sign on either side is determined by its parity
and coefficient, within a certified neighbourhood. With `T` the sum of the
absolute higher-order coefficients, a positive radius `min(1, |a_k|/(2*T))`
suffices (radius 1 when T=0). Indeed the higher-order tail is bounded in
magnitude by half the leading term for nonzero offsets inside that radius.
The zero polynomial has no restoring force. This is exact model-relative
mathematics, **not a novel theorem or full dynamical stability proof**.

The independent checker refuses incomplete/duplicated model campaigns, verifies
all hypotheses and rejects deliberately false alternative classifications. All
proofs, exact rational neighbourhoods and controls are bound to the immutable
proposal, design and source snapshot in the Vault. The CLI summary omits bulky
individual proofs; the archived Challenger object retains them. The claim lane
is explicitly formal; references are metadata, not direct force measurements.

## Use the existing question pipeline

```sh
python -m terramind --vault ./vault question-plan 'Can a human suspend in air?'
python -m terramind --vault ./vault question-investigate PLAN_SHA
python -m terramind --vault ./vault question-investigation-replay REPORT_SHA
```

The same model also handles questions about an unfamiliar object's static force
balance. It cannot reason about arbitrary physical mechanisms or objectives.
For physical transfer, calibrated measurements, a mechanism, uncertainty,
independent replication and qualified safety review are still needed. There is
no autonomous real-world experiment or permission to test on humans.

## Executed cloud benchmark

The question “Can a new theorem explain human levitation in air?” was originally
inconclusive (no registered claim test). Its 12 archived source receipts were
replayed, and the new mechanics lane generated 405 formal model hypotheses:
338 non-equilibria, 26 locally restoring pairs, 26 repelling pairs, 10 one-sided
pairs, five neutral pairs. All classifications agreed with the independent
checker; all five negative controls were rejected. These are model results,
not 26 inventions or proof that humans can levitate.
