"""Training-only comparison of observational morphology hypotheses.

No intervention or sequence hypotheses. The frozen outer holdout is evaluated
only for the selected model and its predeclared mean baseline.
"""

from fractions import Fraction
from . import bio_lab as lab
from .invention import address, keys, require

LEGACY_SCHEMA = "terramind.bio-discovery.v1"
SCHEMA = "terramind.bio-discovery.v2"
SCHEMAS = (LEGACY_SCHEMA, SCHEMA)
SCOPE = "Retrospective observational association search; no causal, novel biological, clinical or engineering claim."


def derive(vault, dataset, schema=SCHEMA):
    require(schema in SCHEMAS, "Unknown discovery algorithm version")
    s, rows = lab._rows(vault, dataset)
    outer = lab._plan(vault, dataset)
    candidates = sorted(k for k, _ in s.traits if k != s.y)

    def complete(i):
        return all(rows[i]["measurements"][k] is not None for k in (*candidates, s.y))

    training = [i for i in outer["train"] if complete(i)]
    holdout = [i for i in outer["holdout"] if complete(i)]

    def inner_validation(i):
        if s.split == "held-out-2009-v1":
            return rows[i]["year"] == 2008
        return int(lab.signature(rows[i])[8:16], 16) % 4 == 0

    selection = [i for i in training if inner_validation(i)]
    fitting = [i for i in training if not inner_validation(i)]
    if len(fitting) < 10 or len(selection) < 5 or len(holdout) < lab.MIN_HOLDOUT:
        raise lab.InsufficientEvidence(
            "Insufficient common complete measurements for discovery split"
        )

    def pairs(ids, predictor):
        return [
            (Fraction(rows[i]["measurements"][predictor]), Fraction(rows[i]["measurements"][s.y]))
            for i in ids
        ]

    def score(ids, predictor, coef):
        a, b, c = coef
        p = pairs(ids, predictor)
        return lab.mean([abs(a * x + b - y) for x, y in p]), lab.mean([abs(c - y) for _, y in p])

    results = []
    for predictor in candidates:
        try:
            a, b, c = lab.coefficients(pairs(fitting, predictor))
        except lab.InsufficientEvidence:
            results.append(
                {
                    "predictor": predictor,
                    "state": "DEGENERATE",
                    "selection_mae": None,
                    "selection_baseline": None,
                }
            )
            continue
        require(
            (a, b, c) == lab.coefficients(pairs(fitting, predictor), independent=True),
            "Independent candidate fit disagrees",
        )
        error, base = score(selection, predictor, (a, b, c))
        results.append(
            {
                "predictor": predictor,
                "state": "ASSESSED",
                "selection_mae": str(error),
                "selection_baseline": str(base),
            }
        )
    valid = [r for r in results if r["state"] == "ASSESSED"]
    if not valid:
        raise lab.InsufficientEvidence("No estimable morphology hypothesis")
    winner = min(valid, key=lambda r: (Fraction(r["selection_mae"]), r["predictor"]))
    chosen = winner["predictor"]
    coeff = lab.coefficients(pairs(training, chosen))
    require(
        coeff == lab.coefficients(pairs(training, chosen), independent=True),
        "Independent final fit disagrees",
    )
    error, base = score(holdout, chosen, coeff)
    passes_selection = Fraction(winner["selection_mae"]) < Fraction(winner["selection_baseline"])
    qualifies = error < base and (schema == LEGACY_SCHEMA or passes_selection)
    return {
        "schema": schema,
        "dataset": dataset,
        "target": s.y,
        "candidates": results,
        "fit_indices": fitting,
        "selection_indices": selection,
        "refit_indices": training,
        "holdout_indices": holdout,
        "excluded_indices": sorted(set(range(len(rows))) - set(training) - set(holdout)),
        "selected": chosen,
        "coefficients": [str(v) for v in coeff],
        "holdout_mae": str(error),
        "baseline_mae": str(base),
        "outcome": "FOLLOWUP_CANDIDATE" if qualifies else "REJECTED_BY_BASELINE",
        "scope": SCOPE,
    }


def discover(vault, dataset):
    return vault.publish_manifest(derive(vault, dataset))


def validate(m):
    require(
        keys(
            m,
            "schema dataset target candidates fit_indices selection_indices refit_indices holdout_indices excluded_indices selected coefficients holdout_mae baseline_mae outcome scope",
        )
        and m["schema"] in SCHEMAS
        and address(m["dataset"])
        and m["scope"] == SCOPE
        and m["outcome"] in ("FOLLOWUP_CANDIDATE", "REJECTED_BY_BASELINE"),
        "Invalid biological discovery manifest",
    )


def verify_links(vault, m):
    require(derive(vault, m["dataset"], m["schema"]) == m, "Biology discovery does not reproduce")


def replay(vault, ref):
    require(vault.manifest(ref)["schema"] in SCHEMAS, "Expected biology discovery report")
    vault.verify(ref)
    return ref
