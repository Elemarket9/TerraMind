# Virtual Plant Worlds — acceptance without Earth observations

A novel idea need not have occurred in observed Earth data before TerraMind
can investigate its possibility. The three evidence lanes remain separate:
empirical claims require actual observations; counterfactual model claims
are judged within their declared assumptions; mathematical claims require
exact proof or an appropriate counterexample. Human authority, a textbook
statement, a model score or an unsupported assertion is not evidence of a new
physical discovery.

The executable model `plant.counterfactual-water.v1` is entirely **virtual**.
It never requests weather data, genomes, articles or plant measurements.
A deterministic hash-stream constructs hypothetical rain sequences and
declared modeled water constraints. Explore nine environments: steady dry,
periodic rain, wet season, long dry gap, burst rain, alternating regimes,
shallow root zone, hotter demand and scarce water supply. The model uses
no real-world data to determine its verdict. All inputs and assumptions
are versioned; the model is intentionally not a calibrated crop, climate
or biochemical model.

## Distinguish feasible from improved

A conservation-feasible claim is supported if every root zone and supply
transition satisfies the independent integer balance and causal control
checks. A further independent sum over the full stored virtual trace checks
both initial-to-final balances. This yields **SIMULATION_SUPPORTED** even
when there is no observational data, but it means only that the design
operates within the hypothetical rules. It does not imply optimal water
allocation, real plant health, or safety for deployment.

A stronger claim can be contradicted even when conservation holds. The
stress-free control asserts zero model unmet demand in a scarce-supply dry
world; Challenger checks that assertion for each day. The portable
improvement search explores 108 frozen adaptive designs across three virtual
training worlds. Compare them against 68 strong simple controls under the
same modeled resources. A candidate cannot increase modeled unmet uptake,
stress days, worst stress run, supplemental water or drainage on any world.
Require at least 3% lower aggregate unmet uptake across the training worlds.
Only the selected frozen winner enters the six distinct confirmation
worlds, with the same non-regression and improvement gate. If none passes,
the first predeclared candidate is evaluated as a negative control, never
promoted. All baseline and candidate scores, rejected claims, and detailed
virtual transition traces remain replayable.

This is not a claim that existing knowledge is true or false because a human
wrote it. Model assumptions can themselves be questioned and replaced with
new explicitly declared possibility spaces. A model-supported result is
valuable for continued inquiry before observational support exists. It is
not permissible to silently substitute changing assumptions for physical
verification or to mark a failed prediction successful. Any real-world
application needs independent evidence and protective review; no autonomous
deployment, biological engineering or chemical design is provided.

## Run independently

```sh
python -m terramind --vault ./world-vault world-generate plant.counterfactual-water.v1 --seed 20261229
python -m terramind --vault ./world-vault world-challenge CAMPAIGN_SHA
python -m terramind --vault ./world-vault world-replay SUMMARY_SHA
```

Actual local run Dec 29: 11 model evaluations, **9 SIMULATION_SUPPORTED**
(conservation only, 1,620 daily state transitions), 2 CONTRADICTED_IN_SCOPE
(the stress-free claim and the portable improvement claim). The latter
evaluated 108 adaptive policies on 3 virtual training worlds; none met the
strict comparative gate, so a negative control was evaluated on six further
worlds. No Earth data were accessed. Exact replay reproduced the full summary:

`cf3c414d5faca252f7b400d352f3c0210b2143568e6942e53807ee2e3a649f29`

This is model-only research. It does not prove a new law, medicine, actual
plant survival or a new agricultural design.
