"""GENESIS symbolic regression: bounded data-driven, inspectable formula search.

Expression grammar is deliberately dimensionless and non-executable. Learned
equations map normalized observations to a target unit. These are empirical
candidate formulas, not proof of new physical laws.
"""

from datetime import date, timedelta
from math import isfinite, sqrt
from statistics import median
import json
from itertools import product
from .oracle import read_daily, np_module
from .vault import canonical, IntegrityError

ALGORITHM = "genesis.symbolic-regression.v1"
CHALLENGE = "challenger.symbolic-holdout.v1"
DAY = timedelta(days=1)
LEAVES = ("x0", "x1", "x7", "xmed")
UNARY = ("square", "logabs", "sroot")
BINARY = ("add", "sub", "mul", "pdiv")
MAX_OUTPUT = 64 * 1024 * 1024


def tree_size(tree):
    if isinstance(tree, str) and tree in LEAVES:
        return 1
    if not isinstance(tree, (tuple, list)) or not tree:
        raise ValueError("Invalid symbolic expression")
    op = tree[0]
    if op in UNARY and len(tree) == 2:
        return 1 + tree_size(tree[1])
    if op in BINARY and len(tree) == 3:
        return 1 + tree_size(tree[1]) + tree_size(tree[2])
    raise ValueError("Unknown or malformed symbolic operation")


def key(expr):
    return canonical(expr)


def normalize_tree(tree):
    """Canonicalize commutative/associative forms before the beam sees them."""
    if isinstance(tree, str):
        tree_size(tree)
        return tree
    tree_size(tree)
    op = tree[0]
    children = [normalize_tree(t) for t in tree[1:]]
    if op in ("add", "mul"):
        flat = []

        def collect(t):
            if not isinstance(t, str) and t[0] == op:
                for child in t[1:]:
                    collect(child)
            else:
                flat.append(t)

        for child in children:
            collect(child)
        flat.sort(key=key)
        acc = flat[0]
        for child in flat[1:]:
            acc = (op, acc, child)
        return acc
    return (op, *children)


def pretty(tree):
    if isinstance(tree, str):
        if tree not in LEAVES:
            raise ValueError("Unknown symbolic variable")
        return tree
    tree_size(tree)
    op = tree[0]
    a = pretty(tree[1])
    if op == "square":
        return f"({a})²"
    if op == "logabs":
        return f"log(1+abs({a}))"
    if op == "sroot":
        return f"signed_sqrt({a})"
    b = pretty(tree[2])
    if op == "pdiv":
        return f"pdiv({a}, {b})"
    return f"({a} { {'add': '+', 'sub': '-', 'mul': '×'}[op] } {b})"


def expression(tree, x, np):
    # No exec, eval, arbitrary Python, shell, or unsafe literal interpretation.
    if tree_size(tree) > 15:
        raise ValueError("Expression tree exceeds bound")
    return _compute(tree, x, np)


def _compute(tree, x, np):
    if isinstance(tree, str):
        return x[:, LEAVES.index(tree)]
    op = tree[0]
    a = _compute(tree[1], x, np)
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        if op == "square":
            return a * a
        if op == "logabs":
            return np.log1p(np.abs(a))
        if op == "sroot":
            return np.sign(a) * np.sqrt(np.abs(a))
        b = _compute(tree[2], x, np)
        if op == "add":
            return a + b
        if op == "sub":
            return a - b
        if op == "mul":
            return a * b
        if op == "pdiv":
            return a * b / (1 + b * b)  # smooth protected division on dimensionless inputs
    raise ValueError("Unknown operation")


def features(left, when):
    days = (when, when - DAY, when - 7 * DAY)
    if any(d not in left for d in days):
        return None
    recent = [left[when - i * DAY] for i in range(7) if when - i * DAY in left]
    if len(recent) < 5:
        return None
    return [left[d] for d in days] + [float(median(recent))]


def paired(left, right, lo, hi):
    rows = []
    for day in sorted(d for d in right if lo <= d < hi):
        x = features(left, day)
        if x is not None and day - DAY in right:
            rows.append((day, x, right[day], right[day - DAY]))
    return rows


def arrays(rows, np):
    return (
        np.asarray([r[1] for r in rows], dtype=float),
        np.asarray([r[2] for r in rows], dtype=float),
        np.asarray([r[3] for r in rows], dtype=float),
    )


def score(actual, pred, np):
    if len(actual) != len(pred) or not len(actual) or not np.isfinite(pred).all():
        raise ValueError("Invalid symbolic predictions")
    err = actual - pred
    rmse = float(np.sqrt(np.mean(err * err)))
    mae = float(np.mean(np.abs(err)))
    if not isfinite(rmse) or not isfinite(mae):
        raise ValueError("Nonfinite symbolic score")
    return {"rmse": rmse, "mae": mae}


def model_fit(trees, x, y, np):
    columns = []
    for tree in trees:
        v = expression(tree, x, np)
        if not np.isfinite(v).all() or np.max(np.abs(v)) > 1e6 or float(np.std(v)) < 1e-10:
            return None
        columns.append(v)
    a = np.column_stack([np.ones(len(y)), *columns])
    coef, _, rank, singular = np.linalg.lstsq(a, y, rcond=None)
    if (
        rank != a.shape[1]
        or not np.isfinite(coef).all()
        or singular[-1] <= 0
        or singular[0] / singular[-1] > 1e8
    ):
        return None
    complexity = sum(tree_size(t) for t in trees) + max(0, len(trees) - 1)
    return {
        "trees": list(trees),
        "coefficients": coef.tolist(),
        "complexity": complexity,
        "train": score(y, a @ coef, np),
    }


def predict(model, x, np):
    a = np.column_stack([np.ones(len(x)), *[expression(t, x, np) for t in model["trees"]]])
    # Outside a numeric validity bound, abstain rather than saturate.
    good = np.isfinite(a).all(axis=1) & (np.abs(a) <= 1e6).all(axis=1)
    with np.errstate(over="ignore", invalid="ignore"):
        y = a @ np.asarray(model["coefficients"])
    return np.where(good & np.isfinite(y), y, np.nan)


def formula(model):
    parts = [f"{model['coefficients'][0]:.8g}"]
    for c, t in zip(model["coefficients"][1:], model["trees"]):
        parts.append(f"({c:.8g}) × {pretty(t)}")
    return " + ".join(parts)


def normalize(train, np):
    mean = train.mean(axis=0)
    scale = train.std(axis=0)
    if not np.isfinite(mean).all() or not np.isfinite(scale).all():
        raise ValueError("Invalid symbolic input normalization")
    scale = np.where(scale > 1e-12, scale, 1.0)
    return mean, scale


def generate(
    vault,
    left,
    right,
    fit_start,
    fit_end,
    selection_end,
    left_element=None,
    right_element=None,
    max_nodes=7,
    beam=12,
    penalty=0.005,
    minimum=180,
):
    np = np_module()
    a, b, c = map(date.fromisoformat, (fit_start, fit_end, selection_end))
    if not date(1900, 1, 1) <= a < b < c <= date(2100, 1, 1) or (c - a).days > 36525:
        raise ValueError("Invalid chronological symbolic partitions")
    if (
        type(max_nodes) is not int
        or not 3 <= max_nodes <= 9
        or type(beam) is not int
        or not 4 <= beam <= 20
        or not 0 < penalty <= 0.1
        or type(minimum) is not int
        or not 30 <= minimum <= 10000
    ):
        raise ValueError("Invalid bounded symbolic search")
    left_id, lunit, L, _ = read_daily(vault, left, left_element)
    right_id, runit, R, _ = read_daily(vault, right, right_element)
    if left_id == right_id:
        raise ValueError("Distinct input and target observation streams required")
    train, select = paired(L, R, a, b), paired(L, R, b, c)
    if min(len(train), len(select)) < minimum:
        raise ValueError("Insufficient matched fit/selection observations")
    tx, ty, tp = arrays(train, np)
    vx, vy, vp = arrays(select, np)
    mean, scale = normalize(tx, np)
    tx = (tx - mean) / scale
    vx = (vx - mean) / scale
    target_scale = max(float(np.std(ty)), 1e-9)
    evaluated = 0
    rejected = 0
    audit = bytearray()
    seen = set()

    def trial(trees):
        nonlocal evaluated, rejected
        k = key(trees)
        if k in seen:
            return None
        seen.add(k)
        evaluated += 1
        if evaluated > 25000:
            raise ValueError("Search budget exceeded; lower grammar bounds")
        model = model_fit(trees, tx, ty, np)
        if model is None:
            rejected += 1
            row = {"trees": trees, "status": "rejected_numeric_or_rank"}
        else:
            model["train_objective"] = (
                model["train"]["rmse"] + penalty * target_scale * model["complexity"]
            )
            row = {
                "trees": trees,
                "status": "evaluated",
                "train_objective": model["train_objective"],
                "train": model["train"],
            }
        audit.extend(canonical(row))
        if len(audit) > MAX_OUTPUT:
            raise ValueError("Symbolic search trace exceeds bound")
        return model

    levels = {}
    for n in range(1, max_nodes + 1):
        proposals = []
        if n == 1:
            proposals = list(LEAVES)
        else:
            proposals.extend((op, t) for op, t in product(UNARY, levels.get(n - 1, [])))
            for l in range(1, n - 1):
                r = n - 1 - l
                for op, x, y in product(BINARY, levels.get(l, []), levels.get(r, [])):
                    if op in ("add", "mul") and key(x) > key(y):
                        continue
                    if op == "sub" and key(x) == key(y):
                        continue
                    proposals.append((op, x, y))
        ranked = []
        for t in proposals:
            t = normalize_tree(t)
            m = trial([t])
            if m is not None:
                ranked.append(m)
        ranked.sort(key=lambda m: (m["train_objective"], key(m["trees"])))
        levels[n] = [m["trees"][0] for m in ranked[:beam]]
    # Refit the retained training frontier (no validation used to generate).
    finalists = [model_fit([t], tx, ty, np) for group in levels.values() for t in group]
    finalists = [m for m in finalists if m is not None]

    def ranking(m):
        return (m["train"]["rmse"] + penalty * target_scale * m["complexity"], key(m["trees"]))

    finalists.sort(key=ranking)
    # Sparse combinations of generated expressions via bounded beam expansion.
    pool = [m["trees"][0] for m in finalists[: beam * 2]]
    current = finalists[:beam]
    for terms in (2, 3):
        additions = []
        for prev in current:
            for t in pool:
                if any(key(t) == key(s) for s in prev["trees"]):
                    continue
                trees = sorted([*prev["trees"], t], key=key)
                if sum(tree_size(s) for s in trees) + terms - 1 > max_nodes * 2:
                    continue
                m = trial(trees)
                if m is not None:
                    additions.append(m)
        additions.sort(key=ranking)
        current = additions[:beam]
        finalists.extend(current)
        if not current:
            break
    # Fixed baseline formulas are included regardless of training frontier.
    simple = model_fit(["x0"], tx, ty, np)
    constant = model_fit([], tx, ty, np)
    if simple is None or constant is None:
        raise ValueError("Input/target does not support a simple baseline")
    baselines = {"constant": constant, "affine": simple}
    models = []
    for m in finalists:
        pred = predict(m, vx, np)
        if not np.isfinite(pred).all():
            rejected += 1
            audit.extend(canonical({"trees": m["trees"], "status": "rejected_selection_domain"}))
            continue
        m["selection"] = score(vy, pred, np)
        m["selection_objective"] = m["selection"]["mae"] + penalty * target_scale * m["complexity"]
        m["formula"] = formula(m)
        models.append(m)
    # Always include the constant and affine candidate, preserving simple
    # alternatives even if every complex formula is worse.
    for name, m in baselines.items():
        m["selection"] = score(vy, predict(m, vx, np), np)
        m["formula"] = formula(m)
        if not any(key(x["trees"]) == key(m["trees"]) for x in models):
            models.append(
                {
                    **m,
                    "selection_objective": m["selection"]["mae"]
                    + penalty * target_scale * m["complexity"],
                }
            )
    models.sort(key=lambda m: (m["selection_objective"], m["complexity"], key(m["trees"])))
    # Selection chooses only from frozen training candidates. Limit later
    # testing to fixed top candidates; no holdout-based candidate selection.
    report = {
        "schema": "terramind.symbolic-proposal.v1",
        "algorithm": ALGORITHM,
        "inputs": [left, right],
        "series": [{"id": left_id, "unit": lunit}, {"id": right_id, "unit": runit}],
        "parameters": {
            "fit_start": fit_start,
            "fit_end": fit_end,
            "selection_end": selection_end,
            "left_element": left_element,
            "right_element": right_element,
            "max_nodes": max_nodes,
            "beam": beam,
            "penalty": penalty,
            "minimum": minimum,
        },
        "normalization": {"features": list(LEAVES), "mean": mean.tolist(), "scale": scale.tolist()},
        "software": {"numpy": np.__version__},
        "counts": {
            "fit": len(train),
            "selection": len(select),
            "tested": evaluated,
            "rejected": rejected,
            "finalists": len(models),
        },
        "models": models[:20],
        "baselines": baselines,
        "selection_persistence": score(vy, vp, np),
        "search_trace": {"sha256": vault.put(bytes(audit)), "count": len(audit.splitlines())},
        "interpretation": "Empirical dimensionless expression grammar, fitted affine coefficients, training-only beam search and chronological selection. x0=current left, x1=prior day, x7=prior week, xmed=trailing seven-day median, each normalized on fit data. Calendar-day association, not a prospective forecast or causal law.",
    }
    return vault.publish_manifest(report)


def replay_symbolic(vault, address):
    m = vault.verify(address)
    if (
        m["schema"] != "terramind.symbolic-proposal.v1"
        or generate(vault, *m["inputs"], **m["parameters"]) != address
    ):
        raise IntegrityError("Symbolic formula generation replay mismatch")
    return address


def challenge(vault, proposal, end, minimum_improvement=0.05, minimum_coverage=0.7):
    np = np_module()
    m = vault.verify(proposal)
    if m["schema"] != "terramind.symbolic-proposal.v1":
        raise ValueError("Expected symbolic proposal")
    replay_symbolic(vault, proposal)
    p = m["parameters"]
    lo = date.fromisoformat(p["selection_end"])
    hi = date.fromisoformat(end)
    if (
        not lo < hi <= date(2100, 1, 1)
        or not 0 < minimum_improvement <= 0.5
        or not 0.5 <= minimum_coverage <= 1
    ):
        raise ValueError("Invalid later symbolic challenge bounds")
    _, _, L, _ = read_daily(vault, m["inputs"][0], p["left_element"])
    _, _, R, _ = read_daily(vault, m["inputs"][1], p["right_element"])
    # Same dates for actual inputs and predeclared shifted-input controls.
    # Shifted-date controls are descriptive counterfactuals, not forecasts.
    shifts = (-90, -30, 0, 30, 90)
    start = lo + 97 * DAY
    stop = hi - 90 * DAY
    possible = max(0, (stop - start).days)
    common = []
    missing = 0
    for i in range(possible):
        day = start + i * DAY
        if day not in R or day - DAY not in R:
            missing += 1
            continue
        x = [features(L, day + k * DAY) for k in shifts]
        if any(z is None for z in x):
            missing += 1
            continue
        common.append((day, x, R[day], R[day - DAY]))
    models = m["models"]
    selected = models[0]
    coverage = len(common) / possible if possible else 0.0
    reports = {
        "matched": len(common),
        "possible": possible,
        "coverage": coverage,
        "missing": missing,
    }
    output = bytearray()
    verdict = "insufficient_evidence"
    if len(common) >= p["minimum"] and coverage >= minimum_coverage:
        mean = np.asarray(m["normalization"]["mean"])
        scale = np.asarray(m["normalization"]["scale"])
        datasets = {
            k: (np.asarray([r[1][i] for r in common]) - mean) / scale for i, k in enumerate(shifts)
        }
        target = np.asarray([r[2] for r in common])
        prev = np.asarray([r[3] for r in common])
        primary = predict(selected, datasets[0], np)
        alternative = [predict(v, datasets[0], np) for v in models]
        baseline = {k: predict(v, datasets[0], np) for k, v in m["baselines"].items()}
        baseline["persistence"] = prev
        controls = {k: predict(selected, datasets[k], np) for k in shifts if k}
        valid = np.isfinite(primary)
        # Equal support across candidate/baseline/control comparators.
        for v in [*alternative, *baseline.values(), *controls.values()]:
            valid &= np.isfinite(v)
        count = int(valid.sum())
        reports["valid_common"] = count
        reports["numeric_exclusions"] = len(common) - count
        if count >= p["minimum"] and count / possible >= minimum_coverage:
            y = target[valid]
            base_scores = {k: score(y, v[valid], np) for k, v in baseline.items()}
            alt_scores = [
                {"index": i, "formula": model["formula"], **score(y, v[valid], np)}
                for i, (model, v) in enumerate(zip(models, alternative))
            ]
            ctrl = {str(k): score(y, v[valid], np) for k, v in controls.items()}
            chosen = score(y, primary[valid], np)
            best_base = min(s["mae"] for s in base_scores.values())
            best_ctrl = min(s["mae"] for s in ctrl.values())
            improvement = 1 - chosen["mae"] / best_base if best_base > 0 else 0.0
            control_improvement = 1 - chosen["mae"] / best_ctrl if best_ctrl > 0 else 0.0
            better = any(
                row["mae"] < chosen["mae"] * (1 - minimum_improvement) for row in alt_scores[1:]
            )
            reports.update(
                selected=chosen,
                baselines=base_scores,
                alternatives=alt_scores,
                controls=ctrl,
                improvement_vs_best_baseline=improvement,
                improvement_vs_best_shift=control_improvement,
                competing_formula_outperforms=better,
            )
            simple = selected["trees"] in ([], ["x0"])
            verdict = (
                "no_complex_formula_selected"
                if simple
                else "survives_registered_checks"
                if improvement >= minimum_improvement
                and control_improvement >= minimum_improvement
                and not better
                else "criteria_not_met"
            )
            for index in np.flatnonzero(valid):
                day = common[int(index)][0]
                output.extend(
                    canonical(
                        {
                            "date": day.isoformat(),
                            "actual": float(target[index]),
                            "selected": float(primary[index]),
                            "baselines": {k: float(v[index]) for k, v in baseline.items()},
                            "shifted": {str(k): float(v[index]) for k, v in controls.items()},
                        }
                    )
                )
                if len(output) > MAX_OUTPUT:
                    raise ValueError("Symbolic challenge evidence exceeds bound")
    return vault.publish_manifest(
        {
            "schema": "terramind.symbolic-challenge.v1",
            "algorithm": CHALLENGE,
            "proposal": proposal,
            "start": lo.isoformat(),
            "end": end,
            "parameters": {
                "minimum_improvement": minimum_improvement,
                "minimum_coverage": minimum_coverage,
            },
            "report": reports,
            "verdict": verdict,
            "rows": {"sha256": vault.put(bytes(output)), "count": len(output.splitlines())},
            "interpretation": "Frozen empirical formula compared with simple affine, constant, persistence, alternative formulas and fixed shifted-date controls on shared later observations. No automatic acceptance as causal law, significance or operational forecast.",
        }
    )


def replay_challenge(vault, address):
    m = vault.verify(address)
    if (
        m["schema"] != "terramind.symbolic-challenge.v1"
        or challenge(vault, m["proposal"], m["end"], **m["parameters"]) != address
    ):
        raise IntegrityError("Symbolic challenge replay changed its address")
    return address
