# Virtual Preclinical Lab — reference cohort qualification

This laboratory is a real, versioned TerraMind research module, automatically
included in the DREAM worker registry. Its first validated **software** scope
is a normalized, inert-marker reference simulation. It is **not** a validated
physiological human/animal digital twin. The separate human-study and
animal-study reference scenarios deliberately use dimensionless mathematical
stress parameters, not biological scaling or observed species parameters.

## Scientific design

- Two explicitly separated research contexts, with five reference members
  in each control and marker arm. Fixed scenario variation probes the model's
  sensitivity; it is not an estimate of biological population variability.
- A matched zero-marker arm and normalized marker arm in a closed inventory
  model. Three quantities represent central, peripheral and removed marker.
  No actual substance identity, human/animal administration, dose, disease,
  efficacy, toxicity endpoint, organ targeting or experimental procedure is
  defined or accepted.
- DREAM freezes each mathematical claim and protocol. An independent analytic
  solution checks the numerical RK4 solver across all reference members and
  three discretizations. CHALLENGER checks positivity, conservation,
  convergence, matched controls, complete denominators and exact claim scope.
- Contradictions, incomplete checks and all traces remain in Vault. A changed
  parameter is a different research scenario, not a repair of a clinical
  result. No empirical verdict, safety endorsement, therapeutic claim or
  human/animal dosing guidance can be issued by this registered model.

## Execute with the deployed node

```sh
terramind world-capabilities
terramind-dream --vault ./dream-vault \
  --models biology.virtual-preclinical-reference.v1 --workers 1 --rounds 20
terramind-dream --vault ./dream-vault --verify
```

By default all 25 registered laboratories run through the existing concurrent
worker pool, with per-lab checkpoints. The general research service likewise
uses the expanded registry on new cycles; previously frozen 24-lab plans
remain unchanged and resume to completion. Source acquisition is independent.
A complete reference campaign has ten frozen scenarios (five per context);
six agreement claims and four deliberately falsifiable counterclaims. Each
scenario retains 330 trace rows for its two five-member arms. Numerical results
are reproducible using the existing world replay and peer evidence systems.

## Scientist-facing validation requirements

Each report explicitly records zero real subjects and an unvalidated species
status. Before species-specific or clinical interpretation, independently
establish the intended application, reference material, lawful de-identified
measurements, model structure and parameter provenance, independent validation
data for the relevant species, uncertainty/sensitivity assessment, and human
scientific and ethical review. Do not transfer animal predictions directly
to humans. A normalized simulation does not replace experimental toxicology
or establish the safety or efficacy of a plant–mineral combination.

The design is informed by the distinction between numerical verification and
purpose-specific empirical validation in the [OECD PBK model assessment
guidance](https://www.oecd.org/en/publications/guidance-document-on-the-characterisation-validation-and-reporting-of-physiologically-based-kinetic-pbk-models-for-regulatory-purposes_d0de241f-en.html)
and [FDA PBPK reporting guidance](https://www.fda.gov/regulatory-information/search-fda-guidance-documents/physiologically-based-pharmacokinetic-analyses-format-and-content-guidance-industry).
This module does not assert regulatory acceptance or compliance with a
particular preclinical testing standard.
