# Dedicated universe research engines

TerraMind's universe research is a growing collection of executable, registered
scientific models with explicit assumptions and independent validators. It is
not a foundation model that already understands every physical law. This
milestone adds four previously missing laboratories and integrates the separately
developed abstract repair and marine-observation branch.

| New domain | Registered model | Independent validation |
|---|---|---|
| General relativity | `relativity.schwarzschild-exterior.v1` | Simpson quadrature with step refinement versus analytic proper radial length; exterior metric and static-clock consistency |
| Quantum mechanics | `quantum.two-state-unitary.v1` | Cayley unitary evolution versus exact complex amplitudes; norm and energy conservation and inverse evolution |
| Cosmology | `cosmology.flat-matter-lambda.v1` | RK4 expansion versus analytic flat matter + vacuum solution; independent inverse-time quadrature |
| Marine ecosystems | `marine.closed-trophic-cycle.v1` | Conservative first-order inventory transfers versus independently applied stochastic matrix and Poisson-weighted solution; nonnegativity and inventory conservation |

## Assumptions and open questions

- General relativity models the static exterior of an ideal nonrotating,
  uncharged mass. Radius is normalized to its Schwarzschild radius. No horizon
  crossing, rotating black holes, cosmological horizons or gravitational-wave
  solver is claimed. A static-clock check is a metric consistency check under
  the model, not independent empirical evidence.
- Quantum evolution uses a fixed two-by-two traceless real symmetric
  Hamiltonian in normalized units. It checks a closed pure state, not
  many-body systems, decoherence, quantum gravity or physical hardware.
- Cosmology assumes spatial flatness, pressureless matter and a nonnegative
  cosmological constant. It does not model radiation, perturbations, structure
  formation, inflation or fit observations. The expansion is a counterfactual
  calculation under a given parameter selection.
- The marine ecosystem model uses three abstract inventories in a closed
  cycle, with normalized rates. It explores transfer and recycling, not a
  calibrated species-level deep-ocean food web or a real intervention. Actual
  environmental observations must stay distinct from model-generated results.

Every generator provides a frozen set of variants. Seeds currently determine
the order of many sweeps rather than independent research evidence. Unsupported
assumptions are rejected; unresolved refinements remain inconclusive. Model
checks are not new laws or real-world discovery claims.

## Run the new engines

```sh
python -m terramind.private_node world-capabilities
python -m terramind.private_node research-plan --models \
  relativity.schwarzschild-exterior.v1 quantum.two-state-unitary.v1 \
  cosmology.flat-matter-lambda.v1 marine.closed-trophic-cycle.v1 --seeds 42
python -m terramind.private_node research-run PLAN_SHA --limit 4
python -m terramind.private_node research-status CHECKPOINT_SHA
python -m terramind.private_node research-replay CHECKPOINT_SHA
```

Use the actual content addresses returned by preceding commands. Omitting
`--models` selects all registered laboratories. Each job retains its own
scope and evidence lane. The private profile does not acquire or export data.

## Compatible ocean evidence

Both the NOAA coastal water-level (`ocean-decode`) and NOAA NDBC
surface-temperature (`ocean-summarize`) decoders remain available.
`ocean-replay` dispatches by immutable manifest schema to the corresponding
validator, including in private mode. Neither can pass evidence to the
other decoder or relabel an ocean observation as a biological discovery.

## Future open-source work

Contributors can add domain models using the existing typed WORLD protocol.
Important unsolved coverage includes numerical relativity, multi-body and
stellar astrophysics, many-body quantum systems, realistic atmosphere–ocean
circulation, bathymetry, validated ecosystem models, measured material
properties and empirically calibrated cosmological inference. Models and data
must be paired with independently checkable assumptions and uncertainty;
scope-specific tests cannot justify universal scientific competence.
