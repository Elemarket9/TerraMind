# TerraMind Mineral & Materials Lab

Research scope: **all mineral families and rock types**, including native
elements, ore minerals, crystals, silicates, carbonates, oxides, sulfides,
other mineral classes, igneous/sedimentary/metamorphic rocks, soil mixtures,
and extraterrestrial geological materials. Useful and harmful properties
both matter; a mineral is not intrinsically "good" or "bad." Its properties,
form, impurities, exposure and environment matter. Coverage must grow with
lawful new sources and evidence; the starter map is not an exhaustive
mineral inventory.

The lab has two distinct implemented entry points: a contextual source and
coverage register, and a purely virtual material-layout discovery engine.
Neither proposes an actual pharmaceutical composition or safe treatment.

## BARSACK — mineral source reach

```sh
python -m terramind mineral-atlas
```

The register includes 21 starter mineral/rock research categories,
documented source catalog and source-rights context, evidence gaps and four
established mineral/inorganic-compound medical contexts. Every coverage
entry begins **SOURCE_DISCOVERY_NEEDED** rather than falsely claiming it
was acquired. It is reference context, not measurement or proof. Potential
risks are recorded at a protective level: exposure, dust, contamination,
release and compatibility. No toxin potency ranking, extraction, enrichment,
chemical synthesis or medical preparation instructions.

The [USGS Spectral Library v7](https://www.usgs.gov/data/usgs-spectral-library-version-7-data)
describes instrument-measured reflectance spectra and associated sample data
from minerals, rocks, soils, mixtures, plants and additional materials, with
CC0 rights on that release. Its [ASCII data catalog](https://data.usgs.gov/datacatalog/data/USGS%3A586e8c88e4b0f5ce109fccae)
distinguishes measured, interpolated and resampled spectra. This supplies a
candidate lawful acquisition source, not a clinical data set. Raw spectral
adapters need instrument metadata, immutable original bytes, measurement
units, quality flags and explicit distinction between observations and
derived mixtures. Future acquisition should cover diverse mineral families,
including specimens with known protective handling concerns, while
respecting data terms and avoiding hazardous operational outputs.

The public catalog acquisition was attempted via Harvester on Dec 29. Both
the ScienceBase v7 metadata endpoint and the [older splib05a public table](https://pubs.usgs.gov/of/2003/ofr-03-395/datatable.html) did not return an
accepted complete HTTP 200. The failed acquisition attempts were retained;
**no real mineral spectra were acquired or analyzed in this milestone**.
The model-based claim below does not rely on them.

## Mineral-derived medicine context

Source-linked examples of regulated uses, not instructions or new treatment
predictions:

- [Cisplatin](https://www.cancer.gov/about-cancer/treatment/drugs/cisplatin):
  platinum-containing oncology medicine.
- [Fluoride](https://www.nidcr.nih.gov/health-info/fluoride): dental-use
  prevention of tooth decay with appropriate products.
- [Calcium carbonate](https://medlineplus.gov/druginfo/meds/a601032.html):
  used in antacids.
- [Bismuth subsalicylate](https://medlineplus.gov/druginfo/meds/a607040.html):
  used in gastrointestinal medicines.

A formulated medicine is not equivalent to an untreated natural specimen.
Do not ingest, grind or self-medicate with a stone or unidentified mineral.
Clinical research requires appropriate qualified review and independent
clinical evidence, not a virtual score. Follow [Plant Medicine Lab](PLANT_MEDICINE_LAB.md)
and [Bio Lab](BIO_LAB.md) for reviewed therapeutic research boundaries.
No hazardous composition, model-based toxicity engineering or candidate
chemical structure is generated.

## DREAM — hypothetical protective materials

The registered counterfactual world
`materials.virtual-mineral-capture.v1` explores non-reactive retention of
abstract, inert particulate tokens. Four fictional material archetypes have
normalized capacity, capture, retention and resistance proxies. These are
not assignments to real mineral types or measured material properties, and
cannot be used as a construction recipe. A four-stage layout has 256
possible combinations. Search all 168 arrangements with three or more
archetypes; compare against all 88 one- and two-type arrangements at no
greater resistance budget. Every layout has the same number of stages and
total virtual storage capacity.

Nine fictional environmental sequences include steady, pulsed, fluctuating,
sudden loads, disturbance, quiet, persistent loads, alternating and long-tail
conditions. No Earth measurements or source text serve as verdict criteria.
The model counts incoming tokens, local retention, release of previously
stored tokens, downstream recapture, final stored particles and outgoing
particles. An independent stage checker reconstructs each transition from
original model inputs; an aggregate check establishes conservation and
finite storage. This makes release and accumulation visible rather than
treating captured material as eliminated.

CHALLENGER has three claim types:

1. **Feasibility:** support a layout only within the declared model if all
   stage and whole-system stock/flow balances hold.
2. **Zero emission:** contradict if any abstract particles escape under the
   proposed environment. No "perfect barrier" claim from bookkeeping.
3. **Portable improvement:** test every complex layout in the three frozen
   training environments. Require at least 3% less cumulative outgoing
   material and no increase in outgoing peak, release peak, total release
   or resistance relative to the strongest matched simpler design.
   Only a fixed selected winner enters six other virtual environments.
   If no winner emerged, test the first pre-registered design as a negative
   control, never promote it.

```sh
python -m terramind --vault ./minerals-vault world-generate materials.virtual-mineral-capture.v1 --seed 20261229
python -m terramind --vault ./minerals-vault world-challenge CAMPAIGN_SHA
python -m terramind --vault ./minerals-vault world-replay SUMMARY_SHA
```

Actual Dec 29 seed 20261229 campaign: nine hypothetical feasibility
cases, all conservation-supported; two stronger claims contradicted
(zero emission and portable superiority). All 168 proposed layouts were
tested against 88 simpler baselines in three training environments
(504 complex layout-environment comparisons). No winning candidate passed.
A pre-registered negative control was tested in six additional worlds.
The persistent-load example retained 480 of 2,520 abstract incoming
particles and emitted 2,040; the ledger does not label retained particles
as destroyed. Replay reproduced the evidence root
`6d3820c76561d88e9186809b6084639e2c263b4116a97e27c3008c5575c6ad84`.

No real filter performance, drinking-water safety, prevention of infection,
medical efficacy, therapeutic novelty or material safety is established.
A real-world candidate would require appropriate measurements, contamination
and environmental safety assessment, independent qualified review,
countermeasures and controlled validation. No direct or automated use of
minerals in humans, animals or the environment is authorized.

Next steps: implement bounded spectral source adapters and provenance checks,
reproducible material property and safe protective-device research,
independent evidence and a wider experimentally supported materials registry.
