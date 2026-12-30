# Preclinical evidence sufficiency

The existing preclinical worlds verify a numerical solver against an analytic
reference using dimensionless inert markers. They are not calibrated animals or
humans. This separate bridge verifies performance against actual compiled
**nutritional-reference measurements**, not drug effects, toxicology, disease
mechanisms, clinical outcomes or intervention combinations.

## Run and replay

Install the optional botanical requirements; obtain an authorized copy of the
FAO/INFOODS Food Composition Table for Western Africa, 2019. Do not publish the
workbook or private vault.

```sh
python -m pip install -r requirements-botanical.txt
python -m terramind.preclinical_evidence --vault private/preclinical-evidence --workbook WAFCT_2019.xlsx
python -m terramind.preclinical_evidence --vault private/preclinical-evidence --verify <report_sha256>
python -m terramind.dream_loop --vault private/dream --lab-report \
  --preclinical-vault private/preclinical-evidence --preclinical-report <report_sha256>
```

The report hash binds the source workbook and deterministic report; verification
recomputes the entire result. The lab report verifies the supplied receipt before
reporting readiness. An absent, forged or mismatched reference cannot create a
physical-evidence pass. The legacy DREAM receipt format and simulation results
are not changed.

## Benchmark and limitation

Select botanically identified reference entries from the six plant-food groups
and exclude summary values, ambiguous genus identifiers and missing, flagged or
under-replicated nutrient cells. Provenance eligibility requires numeric values,
an unflagged provenance marker and two or more reported source observations; it
does not independently certify local origin or the reliability of each source.
Counts reconcile by exclusion reason. No nutrient concentrations, species
rankings or treatment suggestions are exported.

Use a fixed SHA-256 genus split into training (60%) and holdout (40%), collapsing
multiple entries per genus to one mean point in log1p space. The two prespecified
endpoints predict compiled calcium from magnesium and compiled iron from zinc.
A training-only regression competes with the training median. Report MAE,
relative gain and leave-one-genus-out sensitivity on the held-out groups.
Require eight groups per partition, at least 5% MAE improvement, and consistent
positive gain through every holdout group omission. Constant/insufficient
training data and failure of the baseline comparison stay unresolved or rejected.
The group split is a within-compilation benchmark, not independent clinical
replication, and no causal or therapeutic inference is possible.

Even a successful benchmark remains `BLOCKED_UNBOUND_BIOLOGICAL_ENDPOINT` for
the virtual preclinical model. Physical claims would need matching, independently
measured endpoints, controls, replication, uncertainty analysis and qualified
scientific review; this module does not accept a user-supplied approval flag.
