# Disease evidence profile

A question lookup is not disease mastery. BARSACK's profile adapter keeps an
explicit coverage map and separates historical/evolutionary bibliography,
official educational references and independently replayed population estimates.
The first registered profile is malaria. Other health queries retain generic
MedlinePlus discovery and an explicit missing profile; new disease data
adapters can be registered without claiming universal knowledge.

```sh
terramind-profile --vault ./profile-vault --topic malaria
terramind-profile --vault ./profile-vault --latest malaria
terramind-profile --vault ./profile-vault --replay RECEIPT_SHA256
terramind-learn --vault ./knowledge-vault ask "malaria and its cure" --reference-vault ./reference-vault --profile-vault ./profile-vault
```

The profile uses:
- [WHO malaria fact sheet](https://www.who.int/news-room/fact-sheets/detail/malaria)
  for source coverage of transmission, severity, diagnosis, established
  treatment, prevention and treatment-efficacy surveillance, plus the
  publication's global case/death estimates if the expected statement is
  available.
- [CDC historical reference](https://wwwnc.cdc.gov/eid/article/12/7/ET-1207_article)
  and two Europe PMC bibliographic records (PMIDs 20864995 and 32905751).
  Publication metadata locates competing scientific background and origin
  literature; it does not establish an exact emergence date or reproduce
  the studies' original measurements. Discovery history and evolutionary
  history are separate fields.
- [WHO/World Bank malaria incidence](https://data.worldbank.org/indicator/SH.MLR.INCD.P3)
  across reporting economies, with country metadata, source identity, exact
  annual key deduplication, missing values, aggregate exclusions and
  independent exact/floating-point summary checks. Cases per 1,000 people at
  risk are not individual probability or an unweighted global rate.
- The generic public MedlinePlus question receipt, if available.

All source bytes and profile reports are archived in a private content-addressed
Vault. A missing/invalid fetch does not erase other verified sections. Latest
profiles are indexed without rewriting original immutable reports. Nothing
fetched is executed. No access to patient records, clinical decision-making,
pathogen engineering, therapeutic optimization, or automated exposure is
part of this adapter. Validated disease mechanisms and new therapies remain
explicit evidence gaps. These references can guide research questions; they
are not laboratory validation and cannot promote a therapy.

A real-data run captured WHO's 2025 estimates of 287 million cases and 634,000
deaths, CDC's historical 1880 discovery reference, both origin publications,
and 2,632 country-year incidence values from 2000–2024. In 2024, 105 of 217
economies had an estimate; the others were not imputed. Those are source
estimates and reference evidence, not a new malaria treatment or independently
reconstructed parasite evolutionary history.
