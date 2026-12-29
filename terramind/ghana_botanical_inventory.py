"""Ghana botanical collection and West African plant-food measurement coverage audit.

Input is metadata and count-only GBIF facets; no occurrence locations, people,
medicinal intervention candidates, or raw plant recipes are returned.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from itertools import combinations
import json
from pathlib import Path
import re
from urllib.parse import urlparse

from .botanical_evidence import (
    FIELDS,
    MINERALS,
    MAX_BYTES,
    open_sheet,
    numeric,
    eligible,
    genus_of,
    SOURCE as WAFCT_SOURCE,
)
from .vault import Vault, IntegrityError, canonical, digest

SCHEMA = "terramind.ghana-botanical-inventory.v1"
DATASETS = {
    "480d9ab0-c682-4cd6-ba78-38cf9ef91087": "Plants of Ghana",
    "4faff7c0-b7f3-442b-88ec-b87d3e0721a3": "Ghana Herbarium medicinal and associated collections",
    "7d0795c4-a685-4ab1-9fd6-71737a87fe8c": "Centre for Plant Medicine Research herbarium",
}
MAX_JSON = 2 * 1024 * 1024
FACET_LIMIT = 1000
PLANT_GROUPS = {
    "01": "cereals",
    "02": "roots_and_tubers",
    "03": "legumes",
    "04": "vegetables",
    "05": "fruits",
    "06": "nuts_and_seeds",
}
SCOPE = (
    "Public collection inventory counts and compiled food reference measurements, not "
    "species abundance, national completeness, medicinal efficacy or safety. GBIF facets may "
    "omit records and taxa. Collections can overlap and must not be summed as unique specimens. "
    "West African workbook is regional, not exclusively Ghanaian. No treatment, recipe, geographic "
    "occurrence coordinates or taxon-specific ranking is reported."
)


def json_object(raw):
    if not 0 < len(raw) <= MAX_JSON:
        raise IntegrityError("Snapshot byte budget exceeded")
    try:
        result = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise IntegrityError("Malformed snapshot") from exc
    if not isinstance(result, dict):
        raise IntegrityError("Expected snapshot object")
    return result


def provenance_url(key):
    return (
        f"https://api.gbif.org/v1/occurrence/search?dataset_key={key}"
        f"&limit=0&facet=datasetKey&facet=speciesKey&facetLimit={FACET_LIMIT}"
    )


def collection(key, meta_raw, counts_raw):
    if key not in DATASETS:
        raise IntegrityError("Unrecognized collection")
    metadata, counts = json_object(meta_raw), json_object(counts_raw)
    try:
        license_url = urlparse(metadata["license"])
        if (
            metadata["key"] != key
            or metadata["type"] != "OCCURRENCE"
            or not isinstance(metadata["doi"], str)
            or not re.fullmatch(r"10\.15468/[a-z0-9]+", metadata["doi"], re.I)
            or license_url.hostname != "creativecommons.org"
            or license_url.scheme not in ("http", "https")
            or license_url.path.rstrip("/")
            not in (
                "/licenses/by/4.0/legalcode",
                "/licenses/by/4.0",
                "/publicdomain/zero/1.0/legalcode",
                "/publicdomain/zero/1.0",
            )
        ):
            raise ValueError
        total = counts["count"]
        if (
            type(total) is not int
            or not 0 < total <= 10**10
            or counts["limit"] != 0
            or counts["offset"] != 0
            or counts["results"] != []
            or not isinstance(counts["facets"], list)
            or len(counts["facets"]) != 2
        ):
            raise ValueError
        facets = {x["field"]: x["counts"] for x in counts["facets"]}
        if facets.get("DATASET_KEY") != [{"name": key, "count": total}]:
            raise ValueError
        species = facets["SPECIES_KEY"]
        if not isinstance(species, list) or not 1 <= len(species) <= FACET_LIMIT:
            raise ValueError
        observed = {}
        for item in species:
            k, n = item["name"], item["count"]
            if not isinstance(k, str) or not re.fullmatch(r"[1-9][0-9]{0,11}", k):
                raise ValueError
            if k in observed or type(n) is not int or not 1 <= n <= total:
                raise ValueError
            observed[k] = n
        represented = sum(observed.values())
        if represented > total:
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise IntegrityError("Invalid, unbound or unlicensed GBIF count snapshot") from exc

    return observed, {
        "collection": DATASETS[key],
        "dataset_key": key,
        "doi": metadata["doi"],
        "license": metadata["license"],
        "metadata_source": f"https://api.gbif.org/v1/dataset/{key}",
        "count_source": provenance_url(key),
        "metadata_sha256": digest(meta_raw),
        "counts_sha256": digest(counts_raw),
        "indexed_occurrence_count": total,
        "observed_species_keys": len(observed),
        "occurrences_represented_in_species_facets": represented,
        "occurrences_not_represented_in_returned_facets": total - represented,
        "facet_limit_reached": len(observed) == FACET_LIMIT,
        "coverage_of_returned_facets": round(represented / total, 8),
        "interpretation": "Lower-bound inventory; unrepresented does not mean an unidentified species.",
    }


def preparation(text):
    if re.search(r"\bdried\b|\bdehydrated\b", text, re.I):
        return "dried_reference"
    if re.search(r"\bboiled\b|\bcooked\b|\bsteamed\b|\broasted\b|\bfried\b", text, re.I):
        return "processed_reference"
    if re.search(r"\bfresh\b", text, re.I) and re.search(r"\braw\b", text, re.I):
        return "fresh_raw_reference"
    return "other_or_unspecified"


def food_coverage(raw):
    rows = open_sheet(raw)
    if tuple(rows[0][:5]) != (
        "Code",
        "Food name in English",
        "Food name in French",
        "Scientific name",
        "BiblioID/Source",
    ):
        raise IntegrityError("Unexpected composition table header")
    tags = {}
    for i, name in enumerate(rows[2]):
        tag = str(name).strip()
        if tag in FIELDS:
            if tag in tags:
                raise IntegrityError("Duplicate nutrient column")
            tags[tag] = i
    if set(tags) != set(FIELDS):
        raise IntegrityError("Missing nutrient columns")
    strata = defaultdict(Counter)
    known = set()
    independent = Counter()
    for i, row in enumerate(rows):
        if not (
            isinstance(row[0], str)
            and re.fullmatch(r"\d\d_\d+", row[0])
            and row[0][:2] in PLANT_GROUPS
            and isinstance(row[1], str)
            and isinstance(row[3], str)
            and row[3].strip()
            and not re.search(r"average|calc\.|\brecipe\b", row[1], re.I)
        ):
            continue
        if row[0] in known or len(known) >= 1000:
            raise IntegrityError("Duplicate or oversized food inventory")
        known.add(row[0])
        key = PLANT_GROUPS[row[0][:2]], preparation(row[1])
        stats = strata[key]
        stats["reference_records"] += 1
        stats["ambiguous_genus"] += genus_of(row[3]) is None
        source = {}
        for follow in rows[i + 1 : i + 8]:
            label = follow[0]
            if label not in ("Non-African data", "n", "SD", "min", "max", "median"):
                break
            if label in source:
                raise IntegrityError("Duplicate provenance metadata")
            source[label] = follow
        for tag in MINERALS:
            j = tags[tag]
            value = row[j]
            flag = source.get("Non-African data")
            n = source.get("n")
            marker = None if flag is None else flag[j] not in (None, "")
            count = None if n is None else n[j]
            cell = (
                float(value) if numeric(value) else None,
                marker,
                int(count) if numeric(count) and int(count) == count else None,
            )
            stats["mineral_cells"] += 1
            # Mutually exclusive classification, allowing a rigorous accounting
            # invariant independent of the aggregated stratum counters.
            state = (
                "missing_or_non_numeric"
                if cell[0] is None
                else "flagged_non_african"
                if cell[1] is True
                else "unknown_provenance"
                if cell[1] is None
                else "quality_qualified"
                if eligible(cell)
                else "insufficient_sample_count"
            )
            stats[state] += 1
            independent[state] += 1
    if not known:
        raise IntegrityError("No botanical reference records")
    totals = Counter()
    strata_rows = []
    for key, c in sorted(strata.items()):
        if c["mineral_cells"] != c["reference_records"] * len(MINERALS) or (
            sum(
                c[k]
                for k in (
                    "missing_or_non_numeric",
                    "flagged_non_african",
                    "unknown_provenance",
                    "quality_qualified",
                    "insufficient_sample_count",
                )
            )
            != c["mineral_cells"]
        ):
            raise IntegrityError("Stratum coverage fails accounting")
        totals.update(c)
        strata_rows.append({"food_group": key[0], "preparation_label": key[1], **dict(c)})
    if any(totals[k] != n for k, n in independent.items()) or totals["reference_records"] != len(
        known
    ):
        raise IntegrityError("Independent coverage totals disagree")
    return {
        "source": WAFCT_SOURCE,
        "source_sha256": digest(raw),
        "license_note": "FAO/INFOODS WAFCT 2019 private research copy only; no source rows redistributed.",
        "totals": dict(totals),
        "strata": strata_rows,
        "interpretation": "Food composition coverage only; no raw concentrations, species list, or clinical inference.",
    }


def describe(inputs, workbook):
    if set(inputs) != set(DATASETS):
        raise IntegrityError("All three approved collection snapshots are required")
    inventories, metadata = {}, []
    for key in sorted(inputs):
        values, summary = collection(key, *inputs[key])
        inventories[key] = set(values)
        metadata.append(summary)
    overlaps = []
    for a, b in combinations(sorted(inventories), 2):
        x, y = inventories[a], inventories[b]
        intersection = len(x & y)
        independent = sum(k in y for k in x)
        if independent != intersection or len(x | y) != len(x) + len(y) - intersection:
            raise IntegrityError("Independent overlap checks disagree")
        overlaps.append(
            {
                "collections": [a, b],
                "shared_returned_species_keys": intersection,
                "union_returned_species_keys": len(x | y),
                "observed_jaccard": round(intersection / len(x | y), 8),
                "scope": "Only returned facets; not a complete flora or evidence of medicine.",
            }
        )
    return {
        "schema": SCHEMA,
        "scope": SCOPE,
        "eagle_eye": {"collections": metadata, "comparison": overlaps},
        "botanical_measurements": food_coverage(workbook),
        "challenger": {
            "inventory_replay": "PASSED_DATASET_BINDING_AND_ARITHMETIC",
            "human_therapy_status": "NOT_EVALUATED",
            "ecological_completeness": "NOT_ESTABLISHED",
            "note": "Catalogue index facets are not independent experimental biological validation.",
        },
    }


def run(vault, inputs, workbook):
    report = describe(inputs, workbook)
    for meta, counts in inputs.values():
        vault.put(meta)
        vault.put(counts)
    vault.put(workbook)
    return vault.put(canonical(report))


def verify(vault, ref):
    payload = vault.get(ref)
    try:
        r = json.loads(payload)
        if r["schema"] != SCHEMA:
            raise IntegrityError("Wrong report type")
        inputs = {
            row["dataset_key"]: (vault.get(row["metadata_sha256"]), vault.get(row["counts_sha256"]))
            for row in r["eagle_eye"]["collections"]
        }
        if payload != canonical(
            describe(inputs, vault.get(r["botanical_measurements"]["source_sha256"]))
        ):
            raise IntegrityError("Inventory evidence does not reproduce")
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise IntegrityError("Malformed inventory report") from exc
    return r


def read(path, limit):
    with path.open("rb") as f:
        return f.read(limit + 1)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vault", type=Path, required=True)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--snapshots", type=Path)
    mode.add_argument("--verify")
    p.add_argument("--workbook", type=Path)
    a = p.parse_args(argv)
    v = Vault(a.vault)
    if a.snapshots:
        if not a.workbook:
            p.error("--workbook required with --snapshots")
        inputs = {
            k: (
                read(a.snapshots / (k + "-metadata.json"), MAX_JSON),
                read(a.snapshots / (k + "-bound.json"), MAX_JSON),
            )
            for k in DATASETS
        }
        ref = run(v, inputs, read(a.workbook, MAX_BYTES))
    else:
        if a.workbook:
            p.error("--workbook cannot be used with --verify")
        ref = a.verify
    print(json.dumps({"report_sha256": ref, "report": verify(v, ref)}, indent=2))


if __name__ == "__main__":
    main()
