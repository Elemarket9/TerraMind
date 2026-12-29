# Nature-inspired comparative biology and rejuvenation

The research mission is to learn from natural resilience without assuming that a
phenomenon in one species is transferable to people. In this first empirical
track, only species-level life history measurements are used. No genomic
engineering, pathogen or toxin resistance optimization, therapeutic design,
combination screening, dosing, or clinical prediction is implemented.

## Evidence map (human-reviewed public research, not TerraMind discoveries)

| Organism | Documented observation or research direction | Challenger boundary |
|---|---|---|
| Turritopsis dohrnii | Life-cycle reversal and comparative molecular studies of developmental plasticity, DNA maintenance, and telomeres ([Pascual-Torner et al. 2022](https://pubmed.ncbi.nlm.nih.gov/36037356/)). | The ability to return to a polyp does not prove infinite survival, whole-animal age resetting in mammals, or clinical efficacy. AnAge lacks a numeric record for this species. |
| Axolotl | Limb regeneration involves cell populations with restricted developmental potential ([Kragl et al. 2009](https://www.nature.com/articles/nature08152)). | Tissue restoration need not involve total reprogramming; regeneration of a limb is not reversal of organismal ageing. |
| Hydra | Long-term observations found low, approximately age-independent mortality in the observed colonies ([Schaible et al. 2015](https://pubmed.ncbi.nlm.nih.gov/26644561/)). | Finite observations and particular laboratory conditions do not establish immortality. |
| Planarian | Evidence supports adult stem-cell-dependent regeneration ([Wagner et al. 2011](https://pubmed.ncbi.nlm.nih.gov/21566185/)). | Regeneration in flatworms does not establish safe cell proliferation in human tissues. |
| Naked mole-rat | Remarkable longevity; actual cancer cases have been documented ([Delaney et al. 2016](https://pubmed.ncbi.nlm.nih.gov/26846576/)). | Reject "cancer-proof"; case reports alone cannot estimate prevalence. |
| Bowhead whale | Comparative genomic evidence and experimental cell research support genome-maintenance research ([Keane et al. 2015](https://pubmed.ncbi.nlm.nih.gov/25565328/); [Nature 2025](https://www.nature.com/articles/s41586-025-09694-5)). | No human therapy or indefinitely extended lifespan demonstrated. |

Broader research context: honey badgers, mongooses and opossums (ecological
observations of natural tolerance); bats (observational health and disease
surveillance); elephants (comparative longevity and cancer epidemiology);
plants and microorganisms (nonhazardous ecology and comparative resilience).
These are evidence-review questions, not active molecular-design campaigns.
Separate claims by observed resistance, genomic association, cellular
phenomenon, animal evidence and human clinical evidence. Always account for
counterexamples, species differences, sample size and bias. No inference that
combining mechanisms improves outcomes. No clinical release on simulated
effects, markers, or cell proliferation alone.

## Replayable initial empirical research

Download the public [HAGR AnAge dataset](https://genomics.senescence.info/species/)
in accordance with [CC BY 3.0 attribution terms](https://genomics.senescence.info/legal.html).
Cite HAGR and de Magalhaes et al. 2024, *Nucleic Acids Research* 52(D1):D900-D908;
AnAge de Magalhaes & Costa 2009, DOI 10.1111/j.1420-9101.2009.01783.x.
The remote bytes are not committed; archives and results are local content-addressed objects.

```sh
python -m terramind.comparative_biology --vault local-vault --archive dataset.zip
python -m terramind.comparative_biology --vault local-vault --verify REPORT_SHA256
```

DREAM compares constant, mass-only and class-conditioned mass models using
fitting and model-selection orders only. Entire order groups are held out
within each taxonomic class; the response is natural log of recorded maximum
lifespan. EAGLE EYE records missingness, quality, excluded records, requested
species presence, and every held-out order's difference in error.
CHALLENGER independently verifies centered least squares against normal
equations, requires held-out performance against both relevant baselines,
and retains negative results. Replay recomputes the complete report from
the immutable source bytes. Species with missing or low-quality observations
are not treated as infinitely long-lived.

The group-blocking approach reduces close-taxonomic leakage; it is not a
substitute for a fully specified phylogenetic comparative model. Maximum
recorded lifespan depends on observation effort and captivity. Descriptive
order-level error spread is not a confidence interval for a population.
The reports do not estimate genetic mechanisms, disease resistance,
treatment efficacy or toxicity. Human compatibility, immune reactions,
genomic stability and tumour risk remain untested; no human interventions
are proposed. Researchers must independently validate any candidate,
with appropriate ethical and biosafety review.

Initial replay (2026-12-29; AnAge archive SHA-256
e3ddb66e32e973a79932859ba53013e8f60d957c6ec01c6eb573e3ea3018d630):
4,645 records, 982 missing mass, 504 missing lifespan, 2,107 quality-qualified.
1,887 records in classes with sufficient order groups; 305 in 20 held-out
order groups. Class-conditioned mass selected on validation, but held-out
mean order log-error 0.45937 versus 0.45591 for mass-only (constant 0.55384).
The richer model is NOT_SUPPORTED. This is a real negative observational
result, not a new biological mechanism.
