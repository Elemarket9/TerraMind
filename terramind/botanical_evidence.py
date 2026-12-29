"""Independent, provenance-aware food-composition evidence audit.

This, intentionally, does not infer effects on human health or formulate therapies.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import io
import json
import math
from pathlib import Path, PurePosixPath
import re
from statistics import fmean
import zipfile

from .vault import Vault, IntegrityError, canonical, digest

SOURCE = (
    "https://www.fao.org/food-composition/tables-and-databases/detail/food-composition-tables/en"
)
SHEET = "06 NV_stat_57 (per 100g EP)"
SCHEMA = "terramind.botanical-composition-audit.v1"
MINERALS = ("CA", "FE", "MG", "P", "K", "NA", "ZN", "CU")
FIELDS = (*MINERALS, "PHYTCPP")
PAIRS = (("CA", "MG"), ("FE", "ZN"), ("PHYTCPP", "FE"), ("PHYTCPP", "ZN"))
MAX_BYTES = 8 * 1024**2
SCOPE = (
    "Compiled food-composition reference values only. No medicinal efficacy, nutrient "
    "absorption, mixture effect, toxicity or clinical inference. Sample descriptions "
    "are not advice to eat raw plants. An unmarked source is not independently proven local."
)


def open_sheet(raw):
    if not 0 < len(raw) <= MAX_BYTES:
        raise IntegrityError("Workbook byte budget exceeded")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            items = z.infolist()
            if (
                len(items) > 1000
                or len({x.filename for x in items}) != len(items)
                or sum(x.file_size for x in items) > 64 * 1024**2
                or any(
                    PurePosixPath(x.filename).is_absolute()
                    or ".." in PurePosixPath(x.filename).parts
                    or x.flag_bits & 1
                    for x in items
                )
            ):
                raise IntegrityError("Unexpected or oversized workbook ZIP")
        try:
            import openpyxl
            import defusedxml  # noqa: F401 -- require secure XML parser support
        except ImportError as exc:
            raise IntegrityError("Install requirements-botanical.txt") from exc
        if not openpyxl.DEFUSEDXML:
            raise IntegrityError("Secure workbook XML processing is required")
        book = openpyxl.load_workbook(
            io.BytesIO(raw), read_only=True, data_only=True, keep_links=False
        )
        try:
            s = book[SHEET]
            if not (4 <= s.max_row <= 10000 and 5 <= s.max_column <= 100):
                raise IntegrityError("Unexpected sheet dimensions")
            return list(s.iter_rows(values_only=True, max_row=s.max_row, max_col=s.max_column))
        finally:
            book.close()
    except (zipfile.BadZipFile, KeyError, ValueError, OSError, TypeError) as exc:
        if isinstance(exc, IntegrityError):
            raise
        raise IntegrityError("Invalid WAFCT workbook") from exc


def genus_of(description):
    # Do not assign ambiguous multi-species/multi-genus records to false groups.
    taxa = [x.strip().split() for x in description.split("/")]
    if not all(t and re.fullmatch(r"[A-Z][a-z]+", t[0]) for t in taxa):
        return None
    groups = {t[0] for t in taxa}
    return next(iter(groups)) if len(groups) == 1 else None


def numeric(x):
    return type(x) in (int, float) and math.isfinite(x) and x >= 0


def parse(raw):
    rows = open_sheet(raw)
    if tuple(rows[0][:5]) != (
        "Code",
        "Food name in English",
        "Food name in French",
        "Scientific name",
        "BiblioID/Source",
    ):
        raise IntegrityError("Unexpected WAFCT header")
    tags = {}
    for i, name in enumerate(rows[2]):
        tag = str(name).strip()
        if tag in FIELDS:
            if tag in tags:
                raise IntegrityError("Duplicate nutrient field")
            tags[tag] = i
    if set(tags) != set(FIELDS):
        raise IntegrityError("Missing nutrient source fields")
    result = {}
    for i, row in enumerate(rows):
        if not (
            isinstance(row[0], str)
            and re.fullmatch(r"04_\d+", row[0])
            and isinstance(row[1], str)
            and re.search(r"\bleaves\b.*\bfresh\b.*\braw\b", row[1], re.I)
            and not re.search(r"average|calc\.", row[1], re.I)
            and isinstance(row[3], str)
            and row[3].strip()
        ):
            continue
        if row[0] in result or len(result) >= 1000:
            raise IntegrityError("Duplicate or oversized food reference records")
        metadata = {}
        for following in rows[i + 1 : i + 8]:
            key = following[0]
            if key not in ("Non-African data", "n", "SD", "min", "max", "median"):
                break
            if key in metadata:
                raise IntegrityError("Duplicate source metadata row")
            metadata[key] = following
        cells = {}
        for tag, j in tags.items():
            value = row[j]
            flag = metadata.get("Non-African data")
            n = metadata.get("n")
            count = None if n is None else n[j]
            cells[tag] = (
                float(value) if numeric(value) else None,
                None if flag is None else flag[j] not in (None, ""),
                int(count) if numeric(count) and int(count) == count else None,
            )
        result[row[0]] = (genus_of(row[3]), cells)
    if not result:
        raise IntegrityError("No matching food reference records")
    return result


def eligible(cell):
    return cell[0] is not None and cell[1] is False and cell[2] is not None and cell[2] >= 2


def ranks_one(x):
    order = sorted(range(len(x)), key=x.__getitem__)
    out = [0.0] * len(x)
    i = 0
    while i < len(x):
        j = i + 1
        while j < len(x) and x[order[i]] == x[order[j]]:
            j += 1
        for k in order[i:j]:
            out[k] = (i + j + 1) / 2
        i = j
    return out


def ranks_two(x):
    return [1 + sum(y < v for y in x) + (sum(y == v for y in x) - 1) / 2 for v in x]


def corr(points):
    if len(points) < 3:
        return None
    x, y = zip(*points)

    def coefficient(rank):
        a, b = rank(x), rank(y)
        a, b = [v - fmean(a) for v in a], [v - fmean(b) for v in b]
        den = math.sqrt(math.fsum(v * v for v in a) * math.fsum(v * v for v in b))
        return math.fsum(v * w for v, w in zip(a, b)) / den if den else None

    one, two = coefficient(ranks_one), coefficient(ranks_two)
    if (one is None) != (two is None) or (one is not None and abs(one - two) > 1e-12):
        raise IntegrityError("Independent rank calculations disagree")
    return one


def fold(genus):
    return (
        int.from_bytes(hashlib.sha256(("plant-groups-v1|" + genus).encode()).digest()[:8], "big")
        % 3
    )


def summarize_pair(records, a, b):
    groups = defaultdict(list)
    for genus, cells in records.values():
        if genus is not None and eligible(cells[a]) and eligible(cells[b]):
            groups[genus].append((cells[a][0], cells[b][0]))
    # Collapse each genus to a single group-average point; never split related
    # species between discovery and holdout or boost sample size by repetition.
    points = {k: tuple(map(fmean, zip(*v))) for k, v in groups.items()}
    discover = [v for k, v in sorted(points.items()) if fold(k) != 0]
    holdout = [v for k, v in sorted(points.items()) if fold(k) == 0]
    exploratory = corr(list(points.values()))
    sel = corr(discover)
    test = corr(holdout)
    result = {
        "pair": [a, b],
        "eligible_food_records": sum(
            eligible(c[a]) and eligible(c[b]) for _, c in records.values()
        ),
        "eligible_genus_groups": len(points),
        "exploratory_rho": None if exploratory is None else round(exploratory, 8),
        "discovery_groups": len(discover),
        "holdout_groups": len(holdout),
        "verdict": "INSUFFICIENT_INDEPENDENT_GROUPS",
    }
    if len(discover) >= 8 and len(holdout) >= 8 and sel is not None and test is not None:
        loo = [corr(holdout[:i] + holdout[i + 1 :]) for i in range(len(holdout))]
        result.update(
            discovery_rho=round(sel, 8),
            heldout_rho=round(test, 8),
            holdout_leave_one_group_range=(
                [round(min(loo), 8), round(max(loo), 8)]
                if all(v is not None for v in loo)
                else None
            ),
            verdict="OBSERVATIONAL_ASSOCIATION_SUPPORTED"
            if abs(sel) >= 0.5
            and all(v is not None and sel * v > 0 for v in loo)
            and abs(test) >= 0.5
            else "NOT_SUPPORTED",
        )
    return result


def describe(raw):
    rows = parse(raw)
    summary = {}
    for tag in FIELDS:
        cells = [r[tag] for _, r in rows.values()]
        summary[tag] = {
            "numeric": sum(c[0] is not None for c in cells),
            "flagged_non_african": sum(c[1] is True for c in cells),
            "provenance_row_missing": sum(c[1] is None for c in cells),
            "eligible": sum(eligible(c) for c in cells),
        }
    return {
        "schema": SCHEMA,
        "scope": SCOPE,
        "source": SOURCE,
        "source_sha256": digest(raw),
        "citation": "FAO/INFOODS Food Composition Table for Western Africa (2019), Vincent et al., © FAO 2020",
        "license_note": "Private research copy only; obtain your own authorized workbook and respect FAO terms.",
        "eagle_eye": {
            "food_reference_records": len(rows),
            "genus_group_count": len({g for g, _ in rows.values() if g is not None}),
            "ambiguous_genus_records": sum(g is None for g, _ in rows.values()),
            "mineral_cells": len(rows) * len(MINERALS),
            "non_african_flagged_mineral_cells": sum(
                summary[t]["flagged_non_african"] for t in MINERALS
            ),
            "coverage": summary,
        },
        "dream": {
            "prespecified_pairs": [list(p) for p in PAIRS],
            "group_split": "genus-disjoint, hash-frozen",
        },
        "challenger": {
            "pairs": [summarize_pair(rows, *p) for p in PAIRS],
            "uncertainty": "Leave-one-genus sensitivity range if sufficient held-out groups; not a clinical or population interval.",
            "human_therapy_status": "NOT_EVALUATED",
        },
    }


def run(vault, raw):
    report = describe(raw)
    vault.put(raw)
    return vault.put(canonical(report))


def verify(vault, ref):
    payload = vault.get(ref)
    try:
        r = json.loads(payload)
        if r["schema"] != SCHEMA or payload != canonical(describe(vault.get(r["source_sha256"]))):
            raise IntegrityError("Botanical evidence report does not reproduce")
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise IntegrityError("Malformed botanical report") from exc
    return r


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, required=True)
    op = parser.add_mutually_exclusive_group(required=True)
    op.add_argument("--workbook", type=Path)
    op.add_argument("--verify")
    args = parser.parse_args(argv)
    vault = Vault(args.vault)
    if args.workbook:
        with args.workbook.open("rb") as stream:
            ref = run(vault, stream.read(MAX_BYTES + 1))
    else:
        ref = args.verify
    print(json.dumps({"report_sha256": ref, "report": verify(vault, ref)}, indent=2))


if __name__ == "__main__":
    main()
