"""Mineral research reach and contextual medical-use register.

The public references are context, not observations or model acceptance
criteria. No toxic potency data, chemical recipes, or treatments are emitted.
"""

from copy import deepcopy

SOURCE = "https://www.usgs.gov/data/usgs-spectral-library-version-7-data"
FAMILIES = (
    "native elements",
    "silicates",
    "carbonates",
    "oxides",
    "hydroxides",
    "sulfides",
    "sulfates",
    "halides",
    "phosphates",
    "arsenates",
    "borates",
    "nitrates",
    "organic mineral classes",
    "other mineral classes",
    "igneous rocks",
    "sedimentary rocks",
    "metamorphic rocks",
    "ores",
    "crystals",
    "soils and mineral mixtures",
    "meteorites and planetary materials",
)

MEDICINE_CONTEXT = (
    {
        "compound": "cisplatin",
        "established_context": "Platinum-containing prescription cancer treatment.",
        "authority": "National Cancer Institute",
        "source": "https://www.cancer.gov/about-cancer/treatment/drugs/cisplatin",
    },
    {
        "compound": "fluoride",
        "established_context": "Dental prevention of tooth decay in appropriate fluoride products.",
        "authority": "National Institute of Dental and Craniofacial Research",
        "source": "https://www.nidcr.nih.gov/health-info/fluoride",
    },
    {
        "compound": "calcium carbonate",
        "established_context": "Used in regulated antacid products.",
        "authority": "MedlinePlus",
        "source": "https://medlineplus.gov/druginfo/meds/a601032.html",
    },
    {
        "compound": "bismuth subsalicylate",
        "established_context": "Used in regulated gastrointestinal medicines.",
        "authority": "MedlinePlus",
        "source": "https://medlineplus.gov/druginfo/meds/a607040.html",
    },
)


def atlas():
    return {
        "schema": "terramind.minerals-context.v1",
        "review_date": "2026-12-29",
        "evidence_kind": "REFERENCE_CONTEXT_NOT_NEW_DISCOVERY",
        "coverage": [{"family": x, "status": "SOURCE_DISCOVERY_NEEDED"} for x in FAMILIES],
        "source_catalogs": [
            {
                "source": SOURCE,
                "rights": "CC0-1.0",
                "scope": "Laboratory, field and airborne spectra of minerals, mixtures, soils, rocks and other materials.",
            }
        ],
        "established_medical_context": deepcopy(list(MEDICINE_CONTEXT)),
        "hazard_questions": [
            "contact and dust exposure",
            "environmental release and contamination",
            "unknown material compatibility",
            "long-term exposure uncertainty",
        ],
        "status": "NONCLINICAL_RESEARCH_CONTEXT",
        "warning": "Do not ingest, grind or self-medicate with a rock or unidentified mineral. Source summaries are not therapeutic recommendations or source material safety evidence.",
    }
