# Contributing

TerraMind welcomes reproducible, falsifiable research and engineering contributions.

1. Create a focused branch and explain the problem, assumptions and limits.
2. Add regression tests using explicitly identified fixtures; do not represent
   synthetic data as observations.
3. Run `python -m unittest discover -s tests -q`. Report optional-dependency
   skips, and run the relevant optional engine tests when modifying those engines.
4. Preserve archive schemas or provide versioned replay compatibility. Include
   negative controls, independent baselines and frozen evaluation sets when
   modifying scientific algorithms.
5. Keep private observations, credentials and research Vault contents outside Git.
   Respect dataset licenses, provider rate limits and responsible research review.

The repository uses Apache-2.0. Contributions must be yours to license.
