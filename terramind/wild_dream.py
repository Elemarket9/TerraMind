"""Wide DREAM explores mathematical and conceptual speculation.

COLD screening and confirmation are separate artifacts. Expressions are
data interpreted by a bounded numerical grammar, never executable code.
"""

from itertools import product
from math import isfinite
import json
import random
import numpy as np  # optional astronomy environment
from .astronomy import dependencies, replay_kepler, load_photometry
from .dream import distinct_peaks, loss
from .vault import canonical, IntegrityError

WILD = "dream.wide-search.v1"
SCREEN = "challenger.cold-screen.v1"
CONFIRM = "challenger.cold-confirm.v1"
UNARY = ("sin", "cos", "tanh", "exp", "logabs", "log", "sqrt", "square", "cube", "abs", "neg")
BINARY = ("add", "sub", "mul", "div", "pdiv", "min", "max")
MAX_OUTPUT = 64 * 1024 * 1024


def key(x):
    return canonical(x)


def size(t):
    if isinstance(t, str):
        return 1
    return 1 + sum(size(c) for c in t[1:])


def operation_paths(tree, path=()):
    if isinstance(tree, str):
        yield path
    else:
        for child in tree[1:]:
            yield from operation_paths(child, (*path, tree[0]))


def has_ordered_chain(paths, chain):
    for path in paths:
        i = 0
        for op in path:
            if op in chain[i]:
                i += 1
                if i == len(chain):
                    return True
    return False


def display(t):
    if isinstance(t, str):
        return t
    return t[0] + "(" + ", ".join(display(c) for c in t[1:]) + ")"


def array(t, features):
    if isinstance(t, str):
        if t not in features:
            raise ValueError("Unknown wide-DREAM input")
        return features[t]
    if not isinstance(t, (list, tuple)) or not t:
        raise ValueError("Invalid wide expression")
    op = t[0]
    if op in UNARY and len(t) == 2:
        a = array(t[1], features)
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            if op == "sin":
                return np.sin(a)
            if op == "cos":
                return np.cos(a)
            if op == "tanh":
                return np.tanh(a)
            # Exact exp within a numerical domain; outside abstain, never clip.
            if op == "exp":
                return np.where(np.abs(a) <= 20, np.exp(a), np.nan)
            if op == "logabs":
                return np.log1p(np.abs(a))
            if op == "log":
                return np.where(a > 1e-12, np.log(a), np.nan)
            if op == "sqrt":
                return np.where(a >= 0, np.sqrt(a), np.nan)
            if op == "square":
                return a * a
            if op == "cube":
                return a * a * a
            if op == "abs":
                return np.abs(a)
            if op == "neg":
                return -a
    if op in BINARY and len(t) == 3:
        a, b = array(t[1], features), array(t[2], features)
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            if op == "add":
                return a + b
            if op == "sub":
                return a - b
            if op == "mul":
                return a * b
            if op == "div":
                return np.where(np.abs(b) > 1e-6, a / b, np.nan)
            if op == "pdiv":
                return a * b / (1 + b * b)
            if op == "min":
                return np.minimum(a, b)
            if op == "max":
                return np.maximum(a, b)
    raise ValueError("Unknown wide-DREAM operation")


def random_tree(rng, leaves, depth):
    if depth <= 0 or rng.random() < 0.28:
        return rng.choice(leaves)
    if rng.random() < 0.60:
        return (rng.choice(UNARY), random_tree(rng, leaves, depth - 1))
    return (
        rng.choice(BINARY),
        random_tree(rng, leaves, depth - 1),
        random_tree(rng, leaves, depth - 1),
    )


def mutate(rng, terms, leaves, depth, max_terms):
    out = list(terms)
    mode = rng.randrange(4)
    i = rng.randrange(len(out))
    if mode == 0 and len(out) < max_terms:
        out.append(random_tree(rng, leaves, rng.randint(1, depth)))
    elif mode == 1 and len(out) > 1:
        out.pop(i)
    elif mode == 2 and size(out[i]) < 24:
        out[i] = (rng.choice(UNARY), out[i])
    else:
        out[i] = random_tree(rng, leaves, rng.randint(1, depth))
    return out


def canonical_terms(trees):
    return sorted({key(t): t for t in trees}.values(), key=key)


def feature_map(t, origin, span, seeds):
    x = (t - origin) / span
    features = {"t": x}
    for i, f in enumerate(seeds["frequencies"]):
        features["s" + str(i)] = np.sin(2 * np.pi * f * (t - origin))
        features["c" + str(i)] = np.cos(2 * np.pi * f * (t - origin))
    for i, box in enumerate(seeds["boxes"]):
        p, epoch, duration = box["period"], box["epoch"], box["duration"]
        delta = (t - epoch + p / 2) % p - p / 2
        features["b" + str(i)] = (np.abs(delta) <= duration / 2).astype(float)
    return features


def fit(features, y, trees):
    if not trees:
        return {
            "trees": [],
            "means": [],
            "scales": [],
            "coefficients": [float(y.mean())],
            "complexity": 0,
            "fit_rmse": float(np.std(y)),
        }
    columns = []
    for t in trees:
        v = array(t, features)
        if not np.isfinite(v).all() or np.max(np.abs(v)) > 1e6 or np.std(v) < 1e-10:
            return None
        columns.append(v)
    A = np.column_stack(columns)
    mu = A.mean(axis=0)
    sd = A.std(axis=0)
    Z = (A - mu) / sd
    center = float(y.mean())
    beta = np.linalg.solve(Z.T @ Z + 1e-4 * len(y) * np.eye(len(trees)), Z.T @ (y - center))
    pred = center + Z @ beta
    if not np.isfinite(pred).all() or not np.isfinite(beta).all():
        return None
    return {
        "trees": trees,
        "means": mu.tolist(),
        "scales": sd.tolist(),
        "coefficients": [center, *beta.tolist()],
        "complexity": sum(size(t) for t in trees) + max(0, len(trees) - 1),
        "fit_rmse": loss(y, pred, np)["rmse"],
    }


def predict(features, model):
    count = len(features["t"])
    if not model["trees"]:
        return np.full(count, model["coefficients"][0])
    A = np.column_stack([array(t, features) for t in model["trees"]])
    ok = np.isfinite(A).all(axis=1) & (np.abs(A) <= 1e6).all(axis=1)
    with np.errstate(over="ignore", invalid="ignore"):
        Z = (A - np.asarray(model["means"])) / np.asarray(model["scales"])
        p = model["coefficients"][0] + Z @ np.asarray(model["coefficients"][1:])
    return np.where(ok & np.isfinite(p), p, np.nan)


def speculation_docket():
    # Ideas, not assertions. Light curves alone cannot distinguish them.
    components = [
        ("two blended objects", "spatially resolved imaging and centroid tests"),
        ("interacting galaxies", "resolved imaging, redshift and spectroscopy"),
        ("accretion-flow variability", "independent optical/X-ray spectra and timing"),
        ("periodic companion or occultation", "independent transit/radial-velocity or imaging"),
        ("instrument/aperture effects", "engineering pixels, comparison stars and calibration"),
    ]
    modifiers = [
        ("short-lived flare", "time-resolved multi-band monitoring"),
        ("changing extinction", "multi-band color and extinction measurements"),
        ("stochastic red noise", "long-baseline correlated-noise model and controls"),
        ("amplitude modulation", "multi-epoch waveform and independent instrument"),
    ]
    extras = [
        ("additional periodic component", "replicated phase coherence"),
        ("slow drift", "multi-quarter calibration and baseline"),
        ("sporadic transient", "independent time-coincident observations"),
    ]
    return [
        {
            "question": f"What if {a[0]} combines with {b[0]} and {c[0]}?",
            "required_evidence": [a[1], b[1], c[1]],
            "status": "speculation_not_tested",
        }
        for a, b, c in product(components, modifiers, extras)
    ]


def seeds_from_fit(t, y, e, origin, span, min_period, max_period):
    _, _, _, BLS = dependencies()
    from astropy.timeseries import LombScargle

    max_period = min(max_period, span / 3)
    if max_period <= min_period:
        raise ValueError("Not enough training cycles")
    freq = np.linspace(1 / max_period, 1 / min_period, 8000)
    ls = LombScargle(t - origin, y)
    power = ls.power(freq, method="fast")
    frequencies = distinct_peaks(freq, power, 1 / span, np, 3)
    step = float(freq[1] - freq[0])
    refined = []
    for q in frequencies:
        fine = np.linspace(max(freq[0], q - 2 * step), min(freq[-1], q + 2 * step), 101)
        p = ls.power(fine, method="fast")
        if np.isfinite(p).any():
            refined.append(float(fine[np.argmax(np.where(np.isfinite(p), p, -np.inf))]))
    duration = [d for d in (0.04, 0.06, 0.08, 0.12) if d < min_period / 2]
    boxes = []
    if duration:
        bls = BLS(t - origin, y, e)
        peak = bls.power(1 / freq, np.array(duration), method="fast", objective="likelihood")
        for q in distinct_peaks(freq, peak.power, 1 / span, np, 2):
            f = np.linspace(max(freq[0], q - 2 * step), min(freq[-1], q + 2 * step), 101)
            p = bls.power(1 / f, np.array(duration), method="fast", objective="likelihood")
            if np.isfinite(p.power).any():
                i = int(np.argmax(np.where(np.isfinite(p.power), p.power, -np.inf)))
                boxes.append(
                    {
                        "period": float(p.period[i]),
                        "epoch": float(p.transit_time[i]) + origin,
                        "duration": float(p.duration[i]),
                    }
                )
    return {"frequencies": refined, "boxes": boxes, "effective_max_period": max_period}


def propose(
    vault,
    training,
    count=1200,
    seed=1729,
    max_terms=10,
    max_depth=6,
    max_nodes=160,
    fit_fraction=0.7,
    min_period=0.2,
    max_period=15.0,
    channel="sap",
):
    if (
        type(count) is not int
        or not 100 <= count <= 5000
        or type(seed) is not int
        or not 0 <= seed <= 2**32 - 1
        or any(type(n) is not int for n in (max_terms, max_depth, max_nodes))
        or not 1 <= max_terms <= 10
        or not 2 <= max_depth <= 8
        or not 20 <= max_nodes <= 240
        or not 0.55 <= fit_fraction <= 0.8
        or not 0.1 <= min_period < max_period <= 30
        or channel not in ("sap", "pdc")
    ):
        raise ValueError("Invalid wide-DREAM experiment resource bounds")
    replay_kepler(vault, training)
    m, t, f, e = load_photometry(vault, training, channel)
    if len(t) < 500:
        raise ValueError("Insufficient training observations")
    origin = float(t[0])
    split = origin + (t[-1] - origin) * fit_fraction
    mask = t < split
    tr, tf = t[mask], f[mask]
    if len(tr) < 300 or int((~mask).sum()) < 100:
        raise ValueError("Insufficient chronological support")
    span = float(tr[-1] - tr[0])
    scale = float(np.median(tf))
    y = tf / scale - 1.0
    seeds = seeds_from_fit(tr, y, e[mask] / scale, origin, span, min_period, max_period)
    feats = feature_map(tr, origin, span, seeds)
    leaves = sorted(feats)
    base_specs = (
        [[], ["t"]]
        + [["s" + str(i), "c" + str(i)] for i in range(len(seeds["frequencies"]))]
        + [["b" + str(i)] for i in range(len(seeds["boxes"]))]
    )
    baseline = [fit(feats, y, trees) for trees in base_specs]
    baseline = [m for m in baseline if m is not None]
    rng = random.Random(seed)
    seen = set()
    elite = []
    trace = bytearray()
    counts = {
        "proposed": 0,
        "fitted": 0,
        "invalid_domain_or_rank": 0,
        "mutated": 0,
        "max_terms_observed": 0,
        "max_nodes_observed": 0,
        "nested_exp_log_sin": 0,
        "log_exp_sin_chain": 0,
        "exp_log_sin_cooccurrence": 0,
    }
    attempts = 0
    while counts["proposed"] < count:
        attempts += 1
        if attempts > count * 100:
            raise ValueError("Unique hypothesis generation budget exhausted")
        mutated = bool(elite and counts["proposed"] >= count // 3 and rng.random() < 0.6)
        if mutated:
            trees = mutate(rng, rng.choice(elite)[1]["trees"], leaves, max_depth, max_terms)
        else:
            n = rng.randint(1, max_terms)
            trees = [random_tree(rng, leaves, rng.randint(1, max_depth)) for _ in range(n)]
        trees = canonical_terms(trees)
        nodes = sum(size(t) for t in trees)
        k = key(trees)
        if not trees or nodes > max_nodes or k in seen:
            continue
        seen.add(k)
        counts["proposed"] += 1
        counts["mutated"] += mutated
        counts["max_terms_observed"] = max(counts["max_terms_observed"], len(trees))
        counts["max_nodes_observed"] = max(counts["max_nodes_observed"], nodes)
        # Record explicitly nested exp/log/sin structures in the search space.
        paths = [path for t in trees for path in operation_paths(t)]
        counts["exp_log_sin_cooccurrence"] += any(
            all(w in display(t) for w in ("exp(", "log", "sin(")) for t in trees
        )
        counts["nested_exp_log_sin"] += any(
            "exp" in path and "sin" in path and ("log" in path or "logabs" in path)
            for path in paths
        )
        counts["log_exp_sin_chain"] += has_ordered_chain(
            paths, ({"log", "logabs"}, {"exp"}, {"sin"})
        )
        model = fit(feats, y, trees)
        row = {
            "index": counts["proposed"] - 1,
            "origin": "mutation" if mutated else "random",
            "trees": trees,
            "terms": len(trees),
            "nodes": nodes,
            "status": "fitted" if model is not None else "invalid_domain_or_rank",
        }
        if model is not None:
            counts["fitted"] += 1
            row["model"] = model
            rank = model["fit_rmse"] + 0.0005 * float(np.std(y)) * model["complexity"]
            elite.append((rank, model))
            elite.sort(key=lambda e: (e[0], key(e[1]["trees"])))
            elite = elite[:16]
        else:
            counts["invalid_domain_or_rank"] += 1
        trace.extend(canonical(row))
        if len(trace) > MAX_OUTPUT:
            raise ValueError("Wide-DREAM trace exceeds resource bound")
    return vault.publish_manifest(
        {
            "schema": "terramind.wild-dream.v1",
            "algorithm": WILD,
            "training": training,
            "target": m["target"],
            "quarter": m["quarter"],
            "fit_end": split,
            "origin": origin,
            "span": span,
            "scale": scale,
            "training_end": float(t[-1]),
            "fit_samples": len(tr),
            "seeds": seeds,
            "baselines": baseline,
            "counts": counts,
            "parameters": {
                "count": count,
                "seed": seed,
                "max_terms": max_terms,
                "max_depth": max_depth,
                "max_nodes": max_nodes,
                "fit_fraction": fit_fraction,
                "min_period": min_period,
                "max_period": max_period,
                "channel": channel,
            },
            "trace": {"sha256": vault.put(bytes(trace)), "count": counts["proposed"]},
            "speculation": speculation_docket(),
            "interpretation": "Speculative mathematical search and untested physical questions. Only fitting prefix used; no physical story has been verified.",
        }
    )


def replay_wild(vault, address):
    m = vault.verify(address)
    if (
        m["schema"] != "terramind.wild-dream.v1"
        or propose(vault, m["training"], **m["parameters"]) != address
    ):
        raise IntegrityError("Wide-DREAM replay mismatch")
    return address


def screen(vault, proposal, min_gain=0.05, max_finalists=3):
    if not 0 < min_gain <= 0.5 or type(max_finalists) is not int or not 1 <= max_finalists <= 5:
        raise ValueError("Invalid cold-screen criteria")
    m = vault.verify(proposal)
    if m["schema"] != "terramind.wild-dream.v1":
        raise ValueError("Expected wide-DREAM proposal")
    replay_wild(vault, proposal)
    _, t, f, _ = load_photometry(vault, m["training"], m["parameters"]["channel"])
    test = t >= m["fit_end"]
    tv = t[test]
    y = f[test] / m["scale"] - 1.0
    if len(tv) < 100:
        raise ValueError("Insufficient cold-screen support")
    feats = feature_map(tv, m["origin"], m["span"], m["seeds"])
    baseline = [loss(y, predict(feats, b), np) for b in m["baselines"]]
    best = min(x["rmse"] for x in baseline)
    survivors = []
    out = bytearray()
    counts = {
        "tested": 0,
        "invalid_fit": 0,
        "outside_domain": 0,
        "baseline_failed": 0,
        "screen_passed": 0,
    }
    for line in vault.get(m["trace"]["sha256"]).splitlines():
        row = json.loads(line)
        counts["tested"] += 1
        result = {"index": row["index"]}
        if row["status"] != "fitted":
            counts["invalid_fit"] += 1
            result["status"] = "invalid_fit"
        else:
            p = predict(feats, row["model"])
            if not np.isfinite(p).all():
                counts["outside_domain"] += 1
                result["status"] = "outside_domain"
            else:
                metrics = loss(y, p, np)
                gain = 1 - metrics["rmse"] / best if best > 0 else 0.0
                result.update(metrics=metrics, gain_vs_best_baseline=gain)
                if gain >= min_gain:
                    counts["screen_passed"] += 1
                    result["status"] = "screen_passed"
                    survivors.append(
                        {
                            "index": row["index"],
                            "model": row["model"],
                            "screen": metrics,
                            "gain": gain,
                            "rank": metrics["rmse"]
                            + 0.0005 * float(np.std(y)) * row["model"]["complexity"],
                        }
                    )
                else:
                    counts["baseline_failed"] += 1
                    result["status"] = "baseline_failed"
        out.extend(canonical(result))
    survivors.sort(key=lambda x: (x["rank"], x["index"]))
    selected = survivors[:max_finalists]
    counts["shortlisted"] = len(selected)
    return vault.publish_manifest(
        {
            "schema": "terramind.wild-screen.v1",
            "algorithm": SCREEN,
            "proposal": proposal,
            "parameters": {"min_gain": min_gain, "max_finalists": max_finalists},
            "counts": counts,
            "baseline": baseline,
            "screen_samples": len(tv),
            "shortlist": selected,
            "rows": {"sha256": vault.put(bytes(out)), "count": counts["tested"]},
            "interpretation": "Cold validation screens every candidate including invalid ones. Only fixed shortlist eligible for a further independent-period challenge; no claim of discovery.",
        }
    )


def replay_screen(vault, address):
    m = vault.verify(address)
    if (
        m["schema"] != "terramind.wild-screen.v1"
        or screen(vault, m["proposal"], **m["parameters"]) != address
    ):
        raise IntegrityError("Cold screening replay mismatch")
    return address


def confirm(vault, screen_address, holdouts, minimum_gain=0.05, minimum_coverage=0.5):
    if (
        not 1 <= len(holdouts) <= 8
        or len(set(holdouts)) != len(holdouts)
        or not 0 < minimum_gain <= 0.5
        or not 0.5 <= minimum_coverage <= 1
    ):
        raise ValueError("Invalid cold confirmation bounds")
    s = vault.verify(screen_address)
    if s["schema"] != "terramind.wild-screen.v1":
        raise ValueError("Expected cold-screen shortlist")
    replay_screen(vault, screen_address)
    m = vault.verify(s["proposal"])
    results = []
    seen = set()
    intervals = []
    candidates = s["shortlist"]
    for ref in holdouts:
        replay_kepler(vault, ref)
        h = vault.verify(ref)
        low, high = h["metadata"]["TSTART"], h["metadata"]["TSTOP"]
        if (
            h["target"] != m["target"]
            or h["quarter"] <= m["quarter"]
            or h["quarter"] in seen
            or low <= m["training_end"]
        ):
            raise ValueError("Cold confirmation requires same target, distinct later quarters")
        intervals.append((low, high))
        seen.add(h["quarter"])
        # No finalist may be manufactured merely to run a confirmation.
        for candidate in candidates:
            for channel in ("pdc", "sap"):
                _, t, f, e = load_photometry(vault, ref, channel)
                prefix = t < low + 0.15 * (high - low)
                tc, fc = t[prefix], f[prefix]
                te, fe = t[~prefix], f[~prefix]
                expected = (
                    (high - low) * 0.85 / 0.0204336
                )  # nominal long cadence approximate; conservative
                coverage = len(te) / expected if expected > 0 else 0.0
                row = {
                    "index": candidate["index"],
                    "holdout": ref,
                    "quarter": h["quarter"],
                    "channel": channel,
                    "evaluation_samples": len(te),
                    "coverage": coverage,
                }
                if len(tc) < 30 or len(te) < 100 or coverage < minimum_coverage:
                    results.append({**row, "status": "insufficient"})
                    continue
                scale = float(np.median(fc))
                yc = fc / scale - 1.0
                ye = fe / scale - 1.0

                def score_model(model, shift=0.0):
                    c = predict(feature_map(tc + shift, m["origin"], m["span"], m["seeds"]), model)
                    p = predict(feature_map(te + shift, m["origin"], m["span"], m["seeds"]), model)
                    if not np.isfinite(c).all() or not np.isfinite(p).all():
                        return None
                    offset = float(np.median(yc - c))
                    return loss(ye, p + offset, np)

                chosen = score_model(candidate["model"])
                bases = [score_model(x) for x in m["baselines"]]
                dominant = 1 / m["seeds"]["frequencies"][0] if m["seeds"]["frequencies"] else None
                controls = (
                    [score_model(candidate["model"], dominant * k) for k in (0.25, 0.5, 0.75)]
                    if dominant
                    else []
                )
                if chosen is None or any(x is None for x in [*bases, *controls]) or not controls:
                    results.append({**row, "status": "domain_or_control_failure"})
                    continue
                base = min(x["rmse"] for x in bases)
                ctrl = min(x["rmse"] for x in controls)
                gain = 1 - chosen["rmse"] / base if base > 0 else 0.0
                cg = 1 - chosen["rmse"] / ctrl if ctrl > 0 else 0.0
                # Fixed margin is descriptive, not a formal multiple-comparison
                # correction or significance test.
                required = minimum_gain
                status = "supports" if gain >= required and cg >= required else "challenges"
                results.append(
                    {
                        **row,
                        "status": status,
                        "candidate": chosen,
                        "baselines": bases,
                        "phase_controls": controls,
                        "gain_vs_best_baseline": gain,
                        "gain_vs_best_control": cg,
                    }
                )
    intervals.sort()
    if any(b[0] <= a[1] for a, b in zip(intervals, intervals[1:])):
        raise ValueError("Overlapping cold holdouts")
    survived = []
    for c in candidates:
        matches = [r for r in results if r["index"] == c["index"]]
        if matches and all(r["status"] == "supports" for r in matches):
            survived.append(c["index"])
    return vault.publish_manifest(
        {
            "schema": "terramind.wild-confirmation.v1",
            "algorithm": CONFIRM,
            "screen": screen_address,
            "holdouts": list(holdouts),
            "parameters": {"minimum_gain": minimum_gain, "minimum_coverage": minimum_coverage},
            "results": results,
            "surviving_indices": survived,
            "verdict": "candidate_survives_checks" if survived else "no_confirmed_candidate",
            "interpretation": "Later-quarter confirmation of a fixed shortlist; every finalist must beat simple learned baselines and shifted controls in all supplied channels and periods. Speculative physical stories remain untested; no confirmed physical law or significance claim.",
        }
    )


def replay_confirm(vault, address):
    m = vault.verify(address)
    if (
        m["schema"] != "terramind.wild-confirmation.v1"
        or confirm(vault, m["screen"], m["holdouts"], **m["parameters"]) != address
    ):
        raise IntegrityError("Cold confirmation replay mismatch")
    return address
