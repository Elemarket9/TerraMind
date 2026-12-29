"""Failure-driven world evolution with frozen model-relative prediction records.

A new claim or a repaired equation never rewrites a prior adjudication.
Worlds stay in their original evidence lane, and transfer checks are simulations.
"""

from __future__ import annotations
from datetime import datetime, timezone
from fractions import Fraction
import math

from .vault import canonical, digest, IntegrityError
from .invention import keys, require, refs, address, exact_int, timestamp, text
from . import worlds
from . import math_world as mw
from . import physics_world as pw
from . import earth_world as ew

PLAN = "terramind.world-evolution-plan.v1"
OUTCOME = "terramind.world-evolution-outcome.v1"
CHAIN = "terramind.world-evolution-chain.v1"
PREDICTION = "terramind.world-prediction.v1"
AUDIT = "terramind.world-repair-audit.v1"
SCHEMAS = {PLAN, OUTCOME, CHAIN, PREDICTION, AUDIT}
LEGACY_ALGORITHM = "evolution.world-revisions.v1"
ALGORITHM = "evolution.world-revisions.v2"
ALGORITHMS = (LEGACY_ALGORITHM, ALGORITHM)
PREDICTOR = "oracle.local-model-sensitivity.v1"
KINDS = (
    "NUMERICAL_REFINEMENT",
    "FORMAL_BUDGET",
    "FORMAL_REPAIR",
    "MODEL_TRANSFER",
    "NO_APPLICABLE_REVISION",
)
DECISIONS = (
    "NUMERICAL_RESOLUTION",
    "FORMAL_RESOLUTION",
    "FORMAL_REPAIR_ESTABLISHED",
    "MODEL_TRANSFER_SUPPORTED",
    "NO_PROMOTION",
    "NO_APPLICABLE_REVISION",
)
TRANSFER_STATUSES = (
    "SUPPORTED_AND_BEATS_PERSISTENCE",
    "SUPPORTED_NO_GAIN",
    "CONTRADICTED",
    "INCONCLUSIVE",
)
RESULT_STATUSES = (
    *worlds.VERDICTS,
    *TRANSFER_STATUSES,
    "REJECTED_TAUTOLOGICAL_REPAIR",
    "REJECTED_NO_MEANINGFUL_REWRITE",
)


def valid_attempt(a):
    return (
        keys(a, "operation status candidate prediction reason")
        and text(a["operation"], 100)
        and text(a["reason"], 500)
        and a["status"] in ("PROPOSED", "SKIPPED")
        and (
            (address(a["candidate"]) and (a["prediction"] is None or address(a["prediction"])))
            if a["status"] == "PROPOSED"
            else a["candidate"] is None and a["prediction"] is None
        )
    )


def proposed(plan):
    return [a for a in plan["attempts"] if a["status"] == "PROPOSED"]


def validate(m):
    k = m.get("schema")
    require(isinstance(k, str) and k in SCHEMAS, "Unknown world evolution schema")
    if k == PLAN:
        require(
            keys(m, "schema algorithm source_report source_world created_at seed kind attempts")
            and m["algorithm"] in ALGORITHMS
            and address(m["source_report"])
            and address(m["source_world"])
            and timestamp(m["created_at"])
            and exact_int(m["seed"], 0, 2**63 - 1)
            and m["kind"] in KINDS
            and isinstance(m["attempts"], list)
            and len(m["attempts"]) <= 8
            and all(valid_attempt(a) for a in m["attempts"]),
            "Invalid world evolution plan",
        )
        a = proposed(m)
        require(
            len({r["candidate"] for r in a}) == len(a)
            and len({r["operation"] for r in m["attempts"]}) == len(m["attempts"]),
            "Duplicate revision",
        )
        require(
            all((r["prediction"] is not None) == (m["kind"] == "MODEL_TRANSFER") for r in a),
            "Prediction scope mismatch",
        )
    elif k == PREDICTION:
        require(
            keys(
                m,
                "schema algorithm source_report world issued_at lane target unit center lower upper baseline_center minimum_gain",
            )
            and m["algorithm"] == PREDICTOR
            and address(m["source_report"])
            and address(m["world"])
            and timestamp(m["issued_at"])
            and m["lane"] == "SIMULATION"
            and (m["target"], m["unit"])
            in (("analytic_terminal_position_m", "m"), ("terminal_anomaly_k", "K"))
            and all(
                worlds.number(m[x], -10000, 10000)
                for x in ("center", "lower", "upper", "baseline_center")
            )
            and m["lower"] < m["center"] < m["upper"]
            and m["minimum_gain"] == 0.05,
            "Invalid model-relative prediction",
        )
    elif k == OUTCOME:
        require(
            keys(m, "schema algorithm plan results selected decision")
            and m["algorithm"] in ALGORITHMS
            and address(m["plan"])
            and m["decision"] in DECISIONS
            and (m["selected"] is None or address(m["selected"]))
            and isinstance(m["results"], list)
            and len(m["results"]) <= 8
            and all(
                keys(r, "candidate report prediction verdict status comparison")
                and address(r["candidate"])
                and address(r["report"])
                and (r["prediction"] is None or address(r["prediction"]))
                and r["verdict"] in worlds.VERDICTS
                and r["status"] in RESULT_STATUSES
                and isinstance(r["comparison"], dict)
                and len(canonical(r["comparison"])) <= 2048
                for r in m["results"]
            ),
            "Invalid world evolution outcome",
        )
        require(
            (m["selected"] is None)
            == (m["decision"] in ("NO_PROMOTION", "NO_APPLICABLE_REVISION")),
            "Invalid evolution selection",
        )
    elif k == AUDIT:
        require(
            keys(m, "schema algorithm outcome records")
            and m["algorithm"] == ALGORITHM
            and address(m["outcome"])
            and isinstance(m["records"], list)
            and 0 <= len(m["records"]) <= 8
            and all(
                keys(r, "report formal_verdict status gate")
                and address(r["report"])
                and r["formal_verdict"] in worlds.VERDICTS
                and r["status"] in RESULT_STATUSES
                and isinstance(r["gate"], dict)
                for r in m["records"]
            ),
            "Invalid repair audit",
        )
    else:
        require(
            keys(m, "schema algorithm source_report outcomes max_generations stop_reason")
            and m["algorithm"] in ALGORITHMS
            and address(m["source_report"])
            and refs(m["outcomes"], 5)
            and m["outcomes"]
            and exact_int(m["max_generations"], 1, 5)
            and len(m["outcomes"]) <= m["max_generations"]
            and m["stop_reason"] in ("NO_SELECTED_REVISION", "GENERATION_BUDGET"),
            "Invalid evolution chain",
        )


def manifest_refs(m):
    k = m["schema"]
    if k == PREDICTION:
        return [m["source_report"], m["world"]]
    if k == PLAN:
        return [
            m["source_report"],
            m["source_world"],
            *[a["candidate"] for a in proposed(m)],
            *[a["prediction"] for a in proposed(m) if a["prediction"]],
        ]
    if k == OUTCOME:
        return [m["plan"], *[r["report"] for r in m["results"]]]
    if k == AUDIT:
        return [m["outcome"]]
    return [m["source_report"], *m["outcomes"]]


def source(vault, report):
    r = vault.verify(report)
    require(r["schema"] == worlds.REPORT, "Expected a challenged source world")
    w = vault.manifest(r["world"])
    require(w["schema"] == worlds.WORLD, "Invalid source world")
    return r, w


def attempt(operation, reason, world=None, prediction=None):
    return (
        {
            "operation": operation,
            "reason": reason,
            "status": "PROPOSED",
            "candidate": digest(canonical(world)),
            "prediction": digest(canonical(prediction)) if prediction else None,
        }
        if world is not None
        else {
            "operation": operation,
            "reason": reason,
            "status": "SKIPPED",
            "candidate": None,
            "prediction": None,
        }
    )


def proposal_definition(w, ts, seed, parent, parameters=None, protocol=None, claim=None):
    return worlds.definition(
        w["model"],
        w["parameters"] if parameters is None else parameters,
        w["protocol"] if protocol is None else protocol,
        w["claim"] if claim is None else claim,
        ts,
        seed,
        parent,
    )


def polynomial_ast(poly):
    """An exact correction as inert polynomial AST; refuse unregistered shapes."""
    terms = []
    for (i, j), v in sorted(poly.items()):
        require(
            i <= 8
            and j <= 8
            and -1000000 <= v.numerator <= 1000000
            and 1 <= v.denominator <= 1000000,
            "Correction outside registered grammar",
        )
        node = ["const", v.numerator, v.denominator]
        if i:
            node = mw.mul(node, mw.power(["var", "x"], i))
        if j:
            node = mw.mul(node, mw.power(["var", "y"], j))
        terms.append(node)
    if not terms:
        return mw.const(0)
    # Balanced addition avoids artificially deep ASTs.
    while len(terms) > 1:
        terms = [
            mw.add(terms[i], terms[i + 1]) if i + 1 < len(terms) else terms[i]
            for i in range(0, len(terms), 2)
        ]
    return terms[0]


def transfer_candidate(r, w, ts, seed, factor):
    """Predict from prior result only. No child solver is called before issuance."""
    p = dict(w["parameters"])
    s = w["protocol"]
    metrics = r["metrics"]
    if w["model"] == pw.MODEL:
        x, v, k, m = (
            p[k] for k in ("position_m", "velocity_m_per_s", "stiffness_n_per_m", "mass_kg")
        )
        omega = math.sqrt(k / m)
        t = s["horizon_s"]
        baseline = metrics["analytic_terminal_position_m"]
        derivative = -x * t * math.sin(omega * t) + v * (
            t * math.cos(omega * t) / omega - math.sin(omega * t) / omega**2
        )
        center = baseline + derivative * omega * (factor - 1) / 2
        half = max(0.05, 5 * s["state_tolerance"] * max(1.0, math.hypot(x, v / omega)))
        p["stiffness_n_per_m"] = k * factor
        claim = {
            "kind": "terminal_position_interval",
            "lower_m": center - half,
            "upper_m": center + half,
        }
        target, unit = "analytic_terminal_position_m", "m"
    elif w["model"] == ew.MODEL:
        f, l, c, t0 = (
            p[k]
            for k in (
                "forcing_w_m2",
                "feedback_w_m2_k",
                "heat_capacity_j_m2_k",
                "initial_anomaly_k",
            )
        )
        t = s["horizon_days"] * ew.DAY
        decay = math.exp(-l * t / c)
        eq = f / l
        baseline = metrics["terminal_anomaly_k"]
        derivative = -f / l**2 * (1 - decay) - (t0 - eq) * t / c * decay
        center = baseline + derivative * l * (factor - 1)
        half = max(0.05, 5 * s["state_tolerance"] * max(1.0, abs(eq), abs(t0)))
        p["feedback_w_m2_k"] = l * factor
        claim = {
            "kind": "terminal_anomaly_interval",
            "lower_k": center - half,
            "upper_k": center + half,
        }
        target, unit = "terminal_anomaly_k", "K"
    else:
        raise IntegrityError("Unsupported transfer model")
    new = proposal_definition(w, ts, seed, r["world"], parameters=p, claim=claim)
    prediction = {
        "schema": PREDICTION,
        "algorithm": PREDICTOR,
        "source_report": digest(canonical(r)),
        "world": digest(canonical(new)),
        "issued_at": ts,
        "lane": "SIMULATION",
        "target": target,
        "unit": unit,
        "center": center,
        "lower": center - half,
        "upper": center + half,
        "baseline_center": baseline,
        "minimum_gain": 0.05,
    }
    validate(prediction)
    return new, prediction


def generate_attempts(r, w, ts, seed, algorithm=ALGORITHM):
    records = []
    definitions = []
    predictions = []
    seen = set()

    def add(operation, reason, make):
        try:
            candidate, pred = make()
            identity = digest(canonical(candidate))
            if identity in seen:
                records.append(attempt(operation, "Duplicate revision; retained as skipped."))
                return
            seen.add(identity)
            records.append(attempt(operation, reason, candidate, pred))
            definitions.append(candidate)
            if pred is not None:
                predictions.append(pred)
        except (ValueError, ArithmeticError) as exc:
            records.append(
                attempt(operation, ("Not generated within registered bounds: " + str(exc))[:490])
            )

    if w["model"] == mw.MODEL and r["verdict"] == "CONTRADICTED_IN_SCOPE":
        kind = "FORMAL_REPAIR"
        witness = r["metrics"].get("counterexample")
        if not isinstance(witness, dict):
            return (
                kind,
                [attempt("exact_witness_repair", "No exact witness remains available.")],
                [],
                [],
            )
        difference = Fraction(*witness["left"]) - Fraction(*witness["right"])
        left = w["parameters"]["left"]
        right = w["parameters"]["right"]

        def constant_fix(sign):
            q = difference * sign
            return proposal_definition(
                w,
                ts,
                seed,
                r["world"],
                parameters={
                    "left": left,
                    "right": mw.add(right, ["const", q.numerator, q.denominator]),
                },
            ), None

        add(
            "witness_residual",
            "Repair the exact witnessed residual; entire revised identity must still be proved.",
            lambda: constant_fix(1),
        )
        add(
            "opposite_residual_control",
            "Competing opposite-sign correction used as a negative control.",
            lambda: constant_fix(-1),
        )

        def full_fix():
            limit = w["protocol"]["coefficient_bit_limit"]
            difference_poly = mw.plus(
                mw.polynomial(left, limit),
                {k: -v for k, v in mw.polynomial(right, limit).items()},
                limit,
            )
            delta = polynomial_ast(difference_poly)
            return proposal_definition(
                w, ts, seed, r["world"], parameters={"left": left, "right": mw.add(right, delta)}
            ), None

        if algorithm == ALGORITHM:
            from .world_repair import independent_rewrites

            for rule, rhs in independent_rewrites(left):
                add(
                    rule,
                    "Apply an independent registered structural algebraic rule; formal proof and usefulness must both pass.",
                    lambda rhs=rhs: (
                        proposal_definition(
                            w, ts, seed, r["world"], parameters={"left": left, "right": rhs}
                        ),
                        None,
                    ),
                )
        add(
            "symbolic_residual",
            "Construct correction from exact polynomial residual, then verify revised claim independently.",
            full_fix,
        )
    elif w["model"] == mw.MODEL and r["verdict"] == "INCONCLUSIVE":
        kind = "FORMAL_BUDGET"
        p = w["protocol"]
        if p == mw.protocol():
            records.append(
                attempt("registered_proof_budget", "Already at registered exact proof bounds.")
            )
        else:
            add(
                "registered_proof_budget",
                "Expand search budget only; leave the mathematical statement unchanged.",
                lambda: (
                    proposal_definition(w, ts, seed, r["world"], protocol=mw.protocol()),
                    None,
                ),
            )
    elif w["model"] in (pw.MODEL, ew.MODEL) and r["verdict"] == "INCONCLUSIVE":
        kind = "NUMERICAL_REFINEMENT"
        for factor in (2, 4, 8, 16, 32, 64, 128, 256):
            n = w["protocol"]["steps"] * factor
            if n > 4096:
                records.append(
                    attempt(
                        "steps_x" + str(factor),
                        "Refinement exceeds registered evolution trace budget.",
                    )
                )
                continue
            add(
                "steps_x" + str(factor),
                "Refine only time resolution; same world, claim, tolerance and horizon.",
                lambda n=n: (
                    proposal_definition(
                        w, ts, seed, r["world"], protocol={**w["protocol"], "steps": n}
                    ),
                    None,
                ),
            )
    elif w["model"] in (pw.MODEL, ew.MODEL) and r["verdict"] in (
        "SIMULATION_SUPPORTED",
        "CONTRADICTED_IN_SCOPE",
    ):
        kind = "MODEL_TRANSFER"
        factors = (0.98, 1.02, 1.10) if w["model"] == pw.MODEL else (0.8, 1.1, 1.25)
        for f in factors:
            add(
                "parameter_x" + str(f),
                "Freeze a local sensitivity prediction for a changed model parameter; compare with persistence.",
                lambda f=f: transfer_candidate(r, w, ts, seed, f),
            )
    else:
        kind = "NO_APPLICABLE_REVISION"
        records.append(
            attempt(
                "preserve_source", "No registered revision needed or supported for this verdict."
            )
        )
    return kind, records, definitions, predictions


def expected_plan(r, w, ts, seed, algorithm=ALGORITHM):
    kind, attempts, definitions, predictions = generate_attempts(r, w, ts, seed, algorithm)
    return (
        {
            "schema": PLAN,
            "algorithm": algorithm,
            "source_report": digest(canonical(r)),
            "source_world": r["world"],
            "created_at": ts,
            "seed": seed,
            "kind": kind,
            "attempts": attempts,
        },
        definitions,
        predictions,
    )


def prediction_links(vault, m):
    r, w = source(vault, m["source_report"])
    c = vault.verify(m["world"])
    require(
        c["schema"] == worlds.WORLD
        and c["parent"] == r["world"]
        and c["model"] == w["model"]
        and c["lane"] == "SIMULATION"
        and c["created_at"] == m["issued_at"]
        and r["metrics"].get(m["target"]) == m["baseline_center"],
        "Prediction lineage mismatch",
    )
    claim = c["claim"]
    expected = (
        {"kind": "terminal_position_interval", "lower_m": m["lower"], "upper_m": m["upper"]}
        if m["unit"] == "m"
        else {"kind": "terminal_anomaly_interval", "lower_k": m["lower"], "upper_k": m["upper"]}
    )
    require(claim == expected, "Prediction does not bind frozen interval")


def verify_links(vault, m):
    k = m["schema"]
    if k == PREDICTION:
        prediction_links(vault, m)
        return
    if k == PLAN:
        r, w = source(vault, m["source_report"])
        expected, _, _ = expected_plan(r, w, m["created_at"], m["seed"], m["algorithm"])
        require(expected == m, "Evolution plan differs from deterministic revision generation")
        for a in proposed(m):
            c = vault.verify(a["candidate"])
            require(
                c["schema"] == worlds.WORLD
                and c["parent"] == r["world"]
                and c["lane"] == w["lane"],
                "Revision lineage mismatch",
            )
            if a["prediction"]:
                pred = vault.verify(a["prediction"])
                require(
                    pred["schema"] == PREDICTION and pred["world"] == a["candidate"],
                    "Prediction candidate mismatch",
                )
        return
    if k == OUTCOME:
        plan = vault.verify(m["plan"])
        require(
            plan["schema"] == PLAN
            and plan["algorithm"] == m["algorithm"]
            and len(proposed(plan)) == len(m["results"]),
            "Evolution outcome denominator mismatch",
        )
        for a, r in zip(proposed(plan), m["results"]):
            report = vault.verify(r["report"])
            require(
                r["candidate"] == a["candidate"]
                and r["prediction"] == a["prediction"]
                and report["schema"] == worlds.REPORT
                and report["world"] == r["candidate"]
                and report["verdict"] == r["verdict"],
                "Revision outcome mismatch",
            )
        require(
            m["selected"] is None or m["selected"] in [r["report"] for r in m["results"]],
            "Outcome selected a non-candidate",
        )
        return
    if k == AUDIT:
        require(compute_audit(vault, m["outcome"]) == m, "Repair audit mismatch")
        return
    current = m["source_report"]
    for i, o in enumerate(m["outcomes"]):
        outcome = vault.verify(o)
        require(
            outcome["schema"] == OUTCOME and outcome["algorithm"] == m["algorithm"],
            "Invalid chain outcome",
        )
        plan = vault.manifest(outcome["plan"])
        require(plan["source_report"] == current, "Evolution chain lineage mismatch")
        current = outcome["selected"]
        require(
            current is not None or i == len(m["outcomes"]) - 1, "Chain continued without selection"
        )
    if current is None:
        require(m["stop_reason"] == "NO_SELECTED_REVISION", "Chain stop mismatch")
    else:
        require(
            m["stop_reason"] == "GENERATION_BUDGET" and len(m["outcomes"]) == m["max_generations"],
            "Chain stopped before budget without reason",
        )


def plan(vault, report, seed=0, created_at=None):
    ts = created_at or datetime.now(timezone.utc).isoformat()
    require(timestamp(ts) and exact_int(seed, 0, 2**63 - 1), "Invalid evolution timestamp or seed")
    r, w = source(vault, report)
    worlds.replay(vault, report)
    m, definitions, predictions = expected_plan(r, w, ts, seed)
    for d in definitions:
        worlds.create(vault, d)
    # Publish each immutable prediction before any candidate is challenged.
    for p in predictions:
        validate(p)
        prediction_links(vault, p)
        vault.publish_manifest(p)
    validate(m)
    verify_links(vault, m)
    return vault.publish_manifest(m)


def score_prediction(vault, pred, r):
    p = vault.verify(pred)
    require(
        p["schema"] == PREDICTION and r["world"] == p["world"] and r["lane"] == "SIMULATION",
        "Prediction resolution refers to wrong world",
    )
    actual = r["metrics"].get(p["target"])
    if actual is None or r["verdict"] not in ("SIMULATION_SUPPORTED", "CONTRADICTED_IN_SCOPE"):
        return "INCONCLUSIVE", {"reason": "Candidate not numerically/interval resolved"}
    require(worlds.number(actual, -10000, 10000), "Invalid model-relative outcome")
    error = abs(actual - p["center"])
    base = abs(actual - p["baseline_center"])
    gain = (base - error) / base if base > 1e-12 else None
    status = (
        "CONTRADICTED"
        if r["verdict"] == "CONTRADICTED_IN_SCOPE"
        else "SUPPORTED_AND_BEATS_PERSISTENCE"
        if r["verdict"] == "SIMULATION_SUPPORTED" and gain is not None and gain >= p["minimum_gain"]
        else "SUPPORTED_NO_GAIN"
    )
    return status, {
        "actual": actual,
        "prediction_error": error,
        "persistence_error": base,
        "relative_improvement": gain,
        "target": p["target"],
        "unit": p["unit"],
        "scope": "SIMULATION_ONLY",
    }


def compute_outcome(vault, plan_id):
    m = vault.verify(plan_id)
    require(m["schema"] == PLAN, "Expected evolution plan")
    worlds.replay(vault, m["source_report"])
    results = []
    for a in proposed(m):
        r_id = worlds.challenge(vault, a["candidate"])
        r = vault.manifest(r_id)
        status, comparison = (
            score_prediction(vault, a["prediction"], r) if a["prediction"] else (r["verdict"], {})
        )
        if (
            m["algorithm"] == ALGORITHM
            and m["kind"] == "FORMAL_REPAIR"
            and r["verdict"] == "FORMALLY_ESTABLISHED"
        ):
            from .world_repair import gate

            source_world = vault.manifest(m["source_world"])
            revision = vault.manifest(r["world"])
            comparison = {
                "usefulness_gate": gate(
                    source_world["parameters"], revision["parameters"], a["operation"]
                )
            }
            if not comparison["usefulness_gate"]["accepted"]:
                status = gate_status(comparison["usefulness_gate"])
        results.append(
            {
                "candidate": a["candidate"],
                "report": r_id,
                "prediction": a["prediction"],
                "verdict": r["verdict"],
                "status": status,
                "comparison": comparison,
            }
        )
    kind = m["kind"]
    winner = None
    decision = "NO_PROMOTION" if results else "NO_APPLICABLE_REVISION"
    if kind == "NUMERICAL_REFINEMENT":
        eligible = [
            r for r in results if r["verdict"] in ("SIMULATION_SUPPORTED", "CONTRADICTED_IN_SCOPE")
        ]
        if eligible:
            winner = min(
                eligible, key=lambda r: vault.manifest(r["candidate"])["protocol"]["steps"]
            )
            decision = "NUMERICAL_RESOLUTION"
    elif kind == "FORMAL_BUDGET":
        eligible = [
            r for r in results if r["verdict"] in ("FORMALLY_ESTABLISHED", "CONTRADICTED_IN_SCOPE")
        ]
        if eligible:
            winner = eligible[0]
            decision = "FORMAL_RESOLUTION"
    elif kind == "FORMAL_REPAIR":
        eligible = [
            r
            for r in results
            if r["verdict"] == "FORMALLY_ESTABLISHED"
            and (m["algorithm"] == LEGACY_ALGORITHM or r["status"] == "FORMALLY_ESTABLISHED")
        ]
        if eligible:
            winner = min(
                eligible,
                key=lambda r: (
                    mw.degree(vault.manifest(r["candidate"])["parameters"]["right"])[1],
                    r["candidate"],
                ),
            )
            decision = "FORMAL_REPAIR_ESTABLISHED"
    elif (
        kind == "MODEL_TRANSFER"
        and len(results) == len(m["attempts"]) == 3
        and all(r["status"] == "SUPPORTED_AND_BEATS_PERSISTENCE" for r in results)
    ):
        winner = max(
            results, key=lambda r: (r["comparison"]["relative_improvement"], r["candidate"])
        )
        decision = "MODEL_TRANSFER_SUPPORTED"
    return {
        "schema": OUTCOME,
        "algorithm": m["algorithm"],
        "plan": plan_id,
        "results": results,
        "selected": winner["report"] if winner else None,
        "decision": decision,
    }


def assess(vault, plan_id):
    m = compute_outcome(vault, plan_id)
    validate(m)
    verify_links(vault, m)
    return vault.publish_manifest(m)


def run(vault, report, generations=1, seed=0, created_at=None):
    require(exact_int(generations, 1, 5), "Generation budget must be 1–5")
    require(exact_int(seed, 0, 2**63 - generations), "Seed range plus generation budget exceeded")
    current = report
    outcomes = []
    for i in range(generations):
        ts = created_at or datetime.now(timezone.utc).isoformat()
        p = plan(vault, current, seed + i, ts)
        outcome = assess(vault, p)
        outcomes.append(outcome)
        current = vault.manifest(outcome)["selected"]
        if current is None:
            break
    result = {
        "schema": CHAIN,
        "algorithm": ALGORITHM,
        "source_report": report,
        "outcomes": outcomes,
        "max_generations": generations,
        "stop_reason": "NO_SELECTED_REVISION" if current is None else "GENERATION_BUDGET",
    }
    validate(result)
    verify_links(vault, result)
    return vault.publish_manifest(result)


def gate_status(gate_result):
    return (
        "REJECTED_TAUTOLOGICAL_REPAIR"
        if gate_result["reason"]
        in ("FULL_RESIDUAL_ADDBACK", "STRUCTURAL_TAUTOLOGY", "ORIGINAL_LEFT_COPIED_IN_RIGHT")
        else "REJECTED_NO_MEANINGFUL_REWRITE"
    )


def compute_audit(vault, outcome_id):
    from .world_repair import gate

    outcome = vault.verify(outcome_id)
    require(outcome["schema"] == OUTCOME, "Expected repair outcome")
    p = vault.manifest(outcome["plan"])
    require(p["kind"] == "FORMAL_REPAIR", "Audit only applies to formal repair outcomes")
    original = vault.manifest(p["source_world"])
    records = []
    for a, r in zip(proposed(p), outcome["results"]):
        result = vault.manifest(r["report"])
        if result["verdict"] == "FORMALLY_ESTABLISHED":
            review = gate(
                original["parameters"],
                vault.manifest(result["world"])["parameters"],
                a["operation"],
            )
            status = "FORMALLY_ESTABLISHED" if review["accepted"] else gate_status(review)
        else:
            review = {"accepted": False, "reason": "FORMAL_PROOF_NOT_ESTABLISHED"}
            status = result["verdict"]
        records.append(
            {
                "report": r["report"],
                "formal_verdict": result["verdict"],
                "status": status,
                "gate": review,
            }
        )
    return {"schema": AUDIT, "algorithm": ALGORITHM, "outcome": outcome_id, "records": records}


def audit(vault, outcome_id):
    replay(vault, outcome_id)
    result = compute_audit(vault, outcome_id)
    validate(result)
    return vault.publish_manifest(result)


def replay(vault, address_):
    m = vault.verify(address_)
    if m["schema"] == OUTCOME:
        require(
            compute_outcome(vault, m["plan"]) == m, "World evolution outcome does not reproduce"
        )
    elif m["schema"] == CHAIN:
        for o in m["outcomes"]:
            replay(vault, o)
    elif m["schema"] == AUDIT:
        replay(vault, m["outcome"])
        require(compute_audit(vault, m["outcome"]) == m, "Repair audit does not reproduce")
    else:
        raise ValueError("Replay an evolution outcome or chain")
    return address_
