# TerraMind: ocean, space, time and matter

TerraMind is extensible scientific research infrastructure, not an oracle
that already understands the universe. DREAM proposes bounded experiments;
CHALLENGER preserves numerical failures, contradictory claims, missing data
and independent replay requirements. Every new domain registers a versioned
model and evidence scope, rather than adding an unverified general-purpose
solver.

## Implemented laboratories

| Domain | Registered world | Independent check |
| --- | --- | --- |
| Ocean | `ocean.closed-column-mixing.v1` | Conservative finite-volume diffusion, spatial/temporal refinement, analytic closed-column eigenmode, inventory and maximum principle |
| Spacetime | `spacetime.inertial-clock.v1` | Lorentz transformation, high-precision proper-time interval, inverse transform and rapidity comparison |
| Matter | `matter.two-level-ensemble.v1` | Exact finite microstate enumeration, analytic partition function and probability/energy moments |
| Space | `space.kepler-orbit.v1` | Existing idealized natural-orbit refinement, analytic Kepler solution and invariants |
| Minerals | `materials.virtual-mineral-capture.v1` | Existing abstract inert material-layout checks |

The ocean model uses a dimensionless mixing number (diffusivity multiplied by
elapsed time and divided by squared column depth) and closed boundaries. It is
not a global ocean current, salinity, storm, or ecosystem model. The clock model
is flat-spacetime special relativity; it does not model curved spacetime,
acceleration or time travel. The matter model is a finite statistical ensemble,
not an atomic structure, chemical, or real-material discovery system.

Run any model using `world-generate`, `world-challenge`, and `world-replay`.
Use `research-plan` to freeze all registered domains or explicitly select
a subset; advance with `research-run` and inspect with `research-status`.
All three new models work without third-party numerical packages and in the
private offline research profile.

## BARSACK: actual coastal observations

The [NOAA CO-OPS Data API](https://api.tidesandcurrents.noaa.gov/api/dev/) and
[response-field documentation](https://api.tidesandcurrents.noaa.gov/api/prod/responseHelp.html)
define the supported measured six-minute water-level product and its quality
fields. TerraMind restricts acquisition to one explicitly selected station
and at most seven inclusive calendar days, with metric units, GMT/UTC timestamps,
and MLLW vertical datum. Predictions, model guidance, different datums and
ambiguous units cannot masquerade as this observation stream.

```sh
make -C harvester
python -m terramind ocean-queue 9414290 20250101 20250101
python -m terramind queue-run --limit 1
python -m terramind queue-status
python -m terramind ocean-decode ACQUISITION_SHA
python -m terramind ocean-replay OCEAN_MANIFEST_SHA
```

The station and date above are a reproducible example, not hardcoded
operational defaults. Use `--repeat` on ocean-queue to acquire an updated
provider revision. Substitute the returned content addresses in place of the
placeholders. Original provider bytes and acquisition metadata remain in the
Vault. Decoding retains measured height, sigma, provider flags and quality
classification; records that are preliminary, flagged, missing or invalid are
not treated as usable. Missing timestamps are counted rather than interpolated.
Duplicate timestamps, out-of-window observations and unsupported query contexts
fail closed. A source hash binds the exact acquisition bytes, not a guarantee
that a provider observation is physically correct. Observe applicable data terms
before sharing observations. The private CLI allows local decode and replay,
not external acquisition.

**Observed validation on 2026-12-29:** one public NOAA historical request for
San Francisco station 9414290 on 2025-01-01 returned all 240 expected six-minute
observations, all usable by this conservative decoder, with no missing
timestamps. The native Harvester archived the original response; independent
decoder replay reproduced the same manifest. No original observation bytes
or private Vault contents are committed to the repository. The result is a
successful data pipeline validation, not a new law of the ocean.

## Dedicated engine extensions

The [dedicated universe engines](DEDICATED_UNIVERSE_ENGINES.md) add scoped
Schwarzschild geometry, two-state quantum motion, flat cosmic expansion and
abstract marine resource cycling. Comprehensive coverage remains future work.

## Open research reach

These are candidate future extensions beyond the scoped implementations:

- Marine circulation, vertical profiles, bathymetry, waves, sea ice, coastal
  flooding, deep-ocean geochemistry and ecosystem dynamics, with independent
  observed benchmarks.
- General relativity, gravitational waves, galaxies, stellar evolution,
  cosmology and alternative spacetime hypotheses, with domain-specific
  observational and formal challenges.
- Quantum mechanics, condensed matter, thermodynamics, chemical and material
  structure, with appropriate physical measurements and validation.
- Links between observations, counterfactual models and equations; no simulated
  output can be relabeled as an actual observation.

Contributors should use inert typed inputs, bounded registered solvers,
versioned provenance, a separately checkable validator and reproducible tests.
Broader domain coverage is incremental and must not be advertised as universal
scientific competence before evidence supports it.
