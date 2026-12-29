"""Comparative observational longevity research, not a biological intervention engine.

DREAM compares prespecified statistical models. EAGLE EYE audits missingness and
sampling structure. CHALLENGER freezes entire taxonomic orders out of model
selection and checks predictions with a second regression implementation.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import hashlib
import io
import json
import math
from pathlib import Path
from statistics import mean, median
import zipfile

from .vault import Vault, canonical, digest, IntegrityError

SOURCE = "https://genomics.senescence.info/species/dataset.zip"
CITATION = "AnAge build 15, HAGR, https://genomics.senescence.info/species/"
LICENSE = "CC BY 3.0, https://genomics.senescence.info/legal.html"
MAX_ARCHIVE = 2 * 1024 * 1024
MAX_DATA = 4 * 1024 * 1024
MAX_ROWS = 10000
SCHEMA = "terramind.comparative-longevity.v1"
SCOPE = (
    "Retrospective species-level life-history associations only. Maximum recorded lifespan "
    "is not individual life expectancy, rejuvenation, cancer resistance, or evidence of therapy. "
    "Order blocking is not a full phylogenetic correction."
)
FOCUS = (
    ("Turritopsis", "dohrnii"),
    ("Ambystoma", "mexicanum"),
    ("Hydra", "vulgaris"),
    ("Schmidtea", "mediterranea"),
    ("Heterocephalus", "glaber"),
    ("Balaena", "mysticetus"),
    ("Mellivora", "capensis"),
    ("Didelphis", "virginiana"),
    ("Loxodonta", "africana"),
)
FIELDS = (
    "HAGRID",
    "Kingdom",
    "Phylum",
    "Class",
    "Order",
    "Family",
    "Genus",
    "Species",
    "Common name",
    "Adult weight (g)",
    "Maximum longevity (yrs)",
    "Specimen origin",
    "Sample size",
    "Data quality",
    "References",
)
MODELS = ("constant", "mass", "class_mass")


@dataclass(frozen=True)
class Row:
    taxon: tuple[str, str]
    cls: str
    order: str
    family: str
    weight: float | None
    lifespan: float | None
    quality: str
    sample: str
    origin: str


def positive(value):
    if not value:
        return None
    try:
        number = float(value)
    except ValueError:
        raise IntegrityError("Invalid numeric life-history value") from None
    if not math.isfinite(number) or not 0 < number <= 1e12:
        raise IntegrityError("Invalid life-history measurement range")
    return number


def parse(raw):
    if not 0 < len(raw) <= MAX_ARCHIVE:
        raise IntegrityError("Archive exceeds access budget")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            names = z.namelist()
            if names.count("anage_data.txt") != 1 or len(names) > 8:
                raise IntegrityError("Unexpected AnAge archive layout")
            data = z.getinfo("anage_data.txt")
            if not 0 < data.file_size <= MAX_DATA:
                raise IntegrityError("AnAge data exceeds extraction budget")
            with z.open(data) as f:
                payload = f.read(MAX_DATA + 1)
    except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
        raise IntegrityError("Invalid AnAge archive") from exc
    if len(payload) > MAX_DATA:
        raise IntegrityError("AnAge data exceeds extraction budget")
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""), delimiter="\t")
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise IntegrityError("Missing or duplicate source columns")
    if not set(FIELDS) <= set(reader.fieldnames):
        raise IntegrityError("Unknown source schema")
    rows, seen = [], set()
    for record in reader:
        if len(rows) >= MAX_ROWS or None in record or any(record[k] is None for k in FIELDS):
            raise IntegrityError("Malformed or oversized source")
        taxon = record["Genus"], record["Species"]
        if not all(taxon) or taxon in seen:
            raise IntegrityError("Missing or duplicate taxon")
        seen.add(taxon)
        rows.append(
            Row(
                taxon,
                record["Class"],
                record["Order"],
                record["Family"],
                positive(record["Adult weight (g)"]),
                positive(record["Maximum longevity (yrs)"]),
                record["Data quality"],
                record["Sample size"],
                record["Specimen origin"],
            )
        )
    return rows


def eligible(r):
    return (
        r.weight is not None
        and r.lifespan is not None
        and bool(r.order and r.family and r.cls)
        and r.quality in {"high", "acceptable"}
        and r.sample in {"medium", "large", "huge"}
    )


def split(rows):
    groups = sorted({(r.cls, r.order) for r in rows})
    assignment = {}
    # Within each class freeze complete order groups before seeing outcomes.
    for cls in sorted({c for c, _ in groups}):
        members = sorted(
            (g for g in groups if g[0] == cls),
            key=lambda g: hashlib.sha256(("order-block-v1|" + "|".join(g)).encode()).digest(),
        )
        if len(members) < 5:
            continue
        for i, group in enumerate(members):
            assignment[group] = "holdout" if i % 5 == 0 else "selection" if i % 5 == 1 else "fit"
    return {
        part: [r for r in rows if assignment.get((r.cls, r.order)) == part]
        for part in ("fit", "selection", "holdout")
    }


def regression(rows, method):
    points = [(math.log(r.weight), math.log(r.lifespan)) for r in rows]
    n = len(points)
    if n < 5:
        raise IntegrityError("Too few complete observations")
    if method == "centered":
        mx, my = mean(x for x, _ in points), mean(y for _, y in points)
        var = math.fsum((x - mx) ** 2 for x, _ in points)
        if var <= 1e-12:
            raise IntegrityError("Degenerate predictor")
        slope = math.fsum((x - mx) * (y - my) for x, y in points) / var
        return my - slope * mx, slope
    # Independent normal equations, no centered products.
    sx, sy = math.fsum(x for x, _ in points), math.fsum(y for _, y in points)
    sxx, sxy = math.fsum(x * x for x, _ in points), math.fsum(x * y for x, y in points)
    denom = n * sxx - sx * sx
    if denom <= 1e-12:
        raise IntegrityError("Degenerate predictor")
    return (sxx * sy - sx * sxy) / denom, (n * sxy - sx * sy) / denom


def fit(rows, model, method):
    if model == "constant":
        return {"*": (median(math.log(r.lifespan) for r in rows), 0.0)}
    base = {"*": regression(rows, method)}
    if model == "class_mass":
        for c in sorted({r.cls for r in rows}):
            subset = [r for r in rows if r.cls == c]
            if len(subset) >= 15:
                try:
                    base[c] = regression(subset, method)
                except IntegrityError:
                    pass
    return base


def scores(rows, model):
    blocks = defaultdict(list)
    for r in rows:
        a, b = model.get(r.cls, model["*"])
        blocks[(r.cls, r.order)].append(abs(a + b * math.log(r.weight) - math.log(r.lifespan)))
    return {"/".join(key): mean(values) for key, values in sorted(blocks.items())}


def verified_scores(train, test, name):
    x = scores(test, fit(train, name, "centered"))
    y = scores(test, fit(train, name, "normal"))
    if x.keys() != y.keys() or any(abs(x[k] - y[k]) > 1e-9 for k in x):
        raise IntegrityError("Independent model calculations disagree")
    return x


def fmt(x):
    return round(x, 8)


def describe(raw):
    rows = parse(raw)
    qualified = [r for r in rows if eligible(r)]
    parts = split(qualified)
    if any(len(v) < 20 or len({(r.cls, r.order) for r in v}) < 3 for v in parts.values()):
        raise IntegrityError("Insufficient independent order groups for evaluation")
    # DREAM sees only fitting and selection partitions.
    selection = {
        m: mean(verified_scores(parts["fit"], parts["selection"], m).values()) for m in MODELS
    }
    chosen = min(MODELS, key=lambda m: (fmt(selection[m]), MODELS.index(m)))
    train = parts["fit"] + parts["selection"]
    hold = parts["holdout"]
    candidate = verified_scores(train, hold, chosen)
    baseline = verified_scores(train, hold, "constant")
    mass_baseline = verified_scores(train, hold, "mass")
    # EAGLE EYE retains every observed group, including negative groups.
    gaps = {k: fmt(candidate[k] - mass_baseline[k]) for k in candidate}
    group_deltas = sorted(gaps.values())
    supported = (
        chosen != "constant"
        and mean(candidate.values()) < mean(baseline.values())
        and (chosen == "mass" or mean(candidate.values()) < mean(mass_baseline.values()))
    )
    details = {r.taxon: r for r in rows}
    focus = []
    for taxon in FOCUS:
        r = details.get(taxon)
        focus.append(
            {
                "taxon": " ".join(taxon),
                "record": "MISSING"
                if r is None
                else ("NO_LIFESPAN" if r.lifespan is None else "PRESENT"),
                "recorded_maximum_years": None if r is None else r.lifespan,
                "quality": None if r is None else r.quality,
                "sample_size": None if r is None else r.sample,
            }
        )
    return {
        "schema": SCHEMA,
        "source": SOURCE,
        "source_sha256": digest(raw),
        "citation": CITATION,
        "license": LICENSE,
        "scope": SCOPE,
        "eagle_eye": {
            "records": len(rows),
            "missing_mass": sum(r.weight is None for r in rows),
            "missing_lifespan": sum(r.lifespan is None for r in rows),
            "quality": dict(sorted(Counter(r.quality for r in rows).items())),
            "eligible": len(qualified),
            "not_evaluated": len(rows) - sum(map(len, parts.values())),
            "focus_records": focus,
            "order_delta_vs_mass": gaps,
        },
        "dream": {
            "models": list(MODELS),
            "selection_order_mae": {m: fmt(v) for m, v in selection.items()},
            "selected": chosen,
        },
        "challenger": {
            "partition_records": {k: len(v) for k, v in parts.items()},
            "partition_orders": {
                k: sorted({r.cls + "/" + r.order for r in v}) for k, v in parts.items()
            },
            "heldout_order_count": len(candidate),
            "heldout_candidate_mae": fmt(mean(candidate.values())),
            "heldout_constant_mae": fmt(mean(baseline.values())),
            "heldout_mass_mae": fmt(mean(mass_baseline.values())),
            "observed_delta_range_vs_mass": [group_deltas[0], group_deltas[-1]],
            "uncertainty": "Observed range of held-out order errors; not a population confidence interval.",
            "outcome": "OBSERVATIONAL_MODEL_SUPPORTED" if supported else "NOT_SUPPORTED",
            "human_therapy_status": "NOT_EVALUATED",
        },
    }


def run(vault, raw):
    report = describe(raw)
    vault.put(raw)
    return vault.put(canonical(report))


def verify(vault, ref):
    raw_report = vault.get(ref)
    report = json.loads(raw_report)
    if report.get("schema") != SCHEMA or raw_report != canonical(
        describe(vault.get(report["source_sha256"]))
    ):
        raise IntegrityError("Comparative research report does not reproduce")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, required=True)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--archive", type=Path)
    operation.add_argument("--verify")
    args = parser.parse_args(argv)
    vault = Vault(args.vault)
    if args.archive:
        with args.archive.open("rb") as stream:
            raw = stream.read(MAX_ARCHIVE + 1)
        ref = run(vault, raw)
    else:
        ref = args.verify
    print(
        json.dumps({"report_sha256": ref, "report": verify(vault, ref)}, indent=2, sort_keys=True)
    )


if __name__ == "__main__":
    main()
