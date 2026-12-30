# BARSACK gap-directed reference discovery

TerraMind now has a fifth independent service, reference discovery. It does not
wait for DREAM or Sentinel; the service searches registered public providers,
archives bounded source responses locally, and reconstructs every reference
receipt through an independent replay step. It can operate alongside the
existing BARSACK evidence index.

## Run and inspect

```sh
terramind-discover --vault ./reference-vault --knowledge-vault ./knowledge-vault --once
terramind-discover --vault ./reference-vault --topics hiv_biology cancer_biology --once
terramind-discover --vault ./reference-vault --query hiv_biology
terramind-learn --vault ./knowledge-vault query cancer_biology --reference-vault ./reference-vault
```

The final command reports two distinct layers. BARSACK's existing observation,
simulation and formal evidence states are unchanged. A separate reference
section reports source outlines and literature identities. A reference hit
cannot close a validated-evidence gap, confirm a treatment or establish a law.
Cancer biology now has its own competency. Clinical evidence, actual disease
biology, comparative observations and validated cell repair remain unverified
unless appropriate independently replayable measurements are added.

The gap-driven scheduler prioritizes known missing competencies, then rotates
registered search families and bounded annual windows; it samples at most ten
bibliographic results per query (more results are explicitly marked). Initial
HIV and cancer reference lanes retrieve the official NIH HIVinfo and NCI
educational pages; only bounded main-content outlines and excerpts are retained
as background reference material, not as novel discoveries. The official
pages' identities and raw bytes are archived. Europe PMC's documented lite
search returns only publication metadata, not experiments, full text, dosing,
or medical instructions. Search families cover public health, cancer
epidemiology, general HIV education, comparative longevity, regeneration
reviews, measurement reproducibility, astronomy, the oceans, weather,
biodiversity and materials. New operator-reviewed adapters can be added without
altering the underlying analysis engines.

## Reliability and provenance

- Local SQLite state persists topic position, next retry and independent
  provider cooldown. Each successful response is content-addressed and replayed.
- The worker is isolated from DREAM, the scientific source service and sky
  survey. A provider 429 delays only that provider; a malformed response
  remains an explicit failure and cannot be published as valid.
- Fixed HTTPS endpoints, no redirects or arbitrary extracted URLs; retrieved
  content is inert data, never instructions. No credentials, patient records,
  automatic article execution or autonomous experiments.
- Bounded page count, bytes, storage and retry cadence. Private reference
  evidence cannot be shared via the peer exchange while source rights are
  unreviewed. DOI/PMID identity deduplicates within a topic, not a measure of
  independent validation. Sampled windows are not exhaustive.
- A published article title, educational passage or access to a catalogue is
  not proof. New hypotheses require distinct observational/experimental or
  formal validation using appropriate domain models.

Source documentation: [Europe PMC REST API](https://europepmc.org/RestfulWebService),
[NIH HIV basics](https://hivinfo.nih.gov/understanding-hiv/fact-sheets/hiv-and-aids-basics),
[NCI cancer basics](https://www.cancer.gov/about-cancer/understanding/what-is-cancer).
