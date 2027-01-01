"""Bounded symbolic mechanics discovery for local force equilibria.

DREAM explores inert polynomial net-force laws, not real device designs. An
independent exact CHALLENGER checks the first nonzero local coefficient and
certifies its sign in an open rational neighbourhood. A model proof is not
proof that a force law can be physically realized or that a person can float.
"""

from __future__ import annotations

from fractions import Fraction
from itertools import product
from math import comb, factorial
import re

MODEL = "mechanics.polynomial-local-equilibrium.v1"
SCOPE = (
    "Formal one-dimensional static equilibrium and local force-direction checks for "
    "hypothetical dimensionless polynomial net forces. No measured force, physical "
    "mechanism, human safety, full dynamic stability, novel theorem or gravity modification "
    "is established."
)
LABELS = ("NOT_EQUILIBRIUM", "RESTORING", "REPELLING", "ONE_SIDED", "NEUTRAL")


def applicable(question):
    """Recognize a supported mechanics *subproblem*, not an answer or entity."""
    q = question.casefold()
    if re.search(
        r"\b(?:chemical|chemistry|thermodynamic|thermal|economic|market|clinical|"
        r"disease|pathogen|biological|orbital|orbit|weapon|missile|attack|drone|"
        r"explosive|projectile)\b",
        q,
    ):
        return False
    return bool(
        re.search(
            r"\b(?:levitat\w*|hover\w*|restoring force|mechanical equilibrium|"
            r"static equilibrium|force balance|suspend\w* in (?:the )?air)\b",
            q,
        )
    )


def design(snapshot):
    return {
        "schema": "terramind.mechanics-design.v1",
        "model": MODEL,
        "snapshot": snapshot,
        "coefficient_values": [-2, 0, 2],
        "maximum_degree": 3,
        "candidate_positions": [-2, -1, 0, 1, 2],
        "scope": SCOPE,
    }


def _label(local):
    for n, value in enumerate(local):
        if value:
            if n == 0:
                return LABELS[0]
            if n % 2 == 0:
                return LABELS[3]
            return LABELS[1] if value < 0 else LABELS[2]
    return LABELS[4]


def dream(protocol, design_ref):
    """Produce hypotheses from exact binomial shifts; no observed data are invented."""
    proposals = []
    for coefficients in product(
        protocol["coefficient_values"], repeat=protocol["maximum_degree"] + 1
    ):
        for position in protocol["candidate_positions"]:
            local = [
                sum(
                    comb(j, k) * coefficients[j] * position ** (j - k)
                    for j in range(k, len(coefficients))
                )
                for k in range(len(coefficients))
            ]
            proposals.append(
                {"force": list(coefficients), "position": position, "claim": _label(local)}
            )
    # Deliberately false alternatives are explicit controls, never discoveries.
    controls = []
    for label in LABELS:
        representative = next((p for p in proposals if p["claim"] == label), None)
        if representative:
            controls.append(
                {**representative, "claim": LABELS[(LABELS.index(label) + 1) % len(LABELS)]}
            )
    return {
        "schema": "terramind.mechanics-proposal.v1",
        "model": MODEL,
        "design": design_ref,
        "hypotheses": proposals,
        "negative_controls": controls,
        "scope": SCOPE,
    }


def _horner(coefficients, point):
    result = Fraction(0)
    for coefficient in reversed(coefficients):
        result = result * point + coefficient
    return result


def _fraction(value):
    return [value.numerator, value.denominator]


def prove(candidate):
    """Independent derivative/Horner proof, including a nonzero-neighbourhood bound.

    For polynomial F(p+h)=a_k*h**k + ..., choose radius r <= 1 with
    r*sum(abs(a_j), j>k) <= abs(a_k)/2. The sign of F on either side
    of p then follows exactly from the leading term. For k=0 the point
    itself is an exact counterexample to equilibrium. This proves only
    force direction within the specified model, not real-world stability.
    """
    coefficients = candidate["force"]
    position = candidate["position"]
    if (
        not isinstance(coefficients, list)
        or not 1 <= len(coefficients) <= 9
        or any(type(c) is not int or abs(c) > 1000000 for c in coefficients)
        or type(position) is not int
        or abs(position) > 1000000
        or candidate["claim"] not in LABELS
    ):
        raise ValueError("Invalid bounded inert mechanics candidate")
    derivative = [Fraction(c) for c in coefficients]
    local = []
    while derivative:
        local.append(_horner(derivative, Fraction(position)) / factorial(len(local)))
        derivative = [i * derivative[i] for i in range(1, len(derivative))]
    leading = next((i for i, a in enumerate(local) if a), None)
    if leading is None:
        actual = "NEUTRAL"
        radius = Fraction(1)
        signs = [0, 0]
    else:
        term = local[leading]
        tail = sum(abs(a) for a in local[leading + 1 :])
        radius = min(Fraction(1), abs(term) / (2 * tail)) if tail else Fraction(1)
        right = 1 if term > 0 else -1
        left = right if leading % 2 == 0 else -right
        signs = [left, right]
        actual = (
            "NOT_EQUILIBRIUM"
            if leading == 0
            else "RESTORING"
            if signs == [1, -1]
            else "REPELLING"
            if signs == [-1, 1]
            else "ONE_SIDED"
        )
    return {
        "actual": actual,
        "claim_verified": actual == candidate["claim"],
        "point_force": _fraction(local[0]),
        "leading_order": leading,
        "local_coefficients": [_fraction(a) for a in local],
        "certified_radius": _fraction(radius),
        "left_right_force_sign": signs,
    }


def challenge(proposal, protocol):
    """Rebuild the complete search denominator independent of DREAM's shift algorithm."""
    expected = {
        (c, p)
        for c in product(protocol["coefficient_values"], repeat=protocol["maximum_degree"] + 1)
        for p in protocol["candidate_positions"]
    }
    hypotheses = proposal["hypotheses"]
    seen = [(tuple(h["force"]), h["position"]) for h in hypotheses]
    if len(seen) != len(expected) or set(seen) != expected:
        raise ValueError("Missing, duplicate or foreign model hypotheses")
    results = [prove(h) for h in hypotheses]
    counts = {label: sum(r["actual"] == label for r in results) for label in LABELS}
    controls = proposal["negative_controls"]
    # Each declared control must be from the original frozen denominator and
    # cover a different actual class. No controls may silently disappear.
    if any((tuple(h["force"]), h["position"]) not in expected for h in controls):
        raise ValueError("Foreign negative control")
    control_results = [prove(h) for h in controls]
    control_classes = [r["actual"] for r in control_results]
    if len(control_classes) != len(set(control_classes)) or set(control_classes) != {
        label for label, count in counts.items() if count
    }:
        raise ValueError("Incomplete negative controls")
    passed = all(r["claim_verified"] for r in results) and not any(
        r["claim_verified"] for r in control_results
    )
    return {
        "schema": "terramind.mechanics-challenge.v1",
        "model": MODEL,
        "status": "FORMAL_MODEL_CHECKED" if passed else "FORMAL_MODEL_CHECK_FAILED",
        "model_hypotheses": len(results),
        "counts": counts,
        "verified_hypotheses": sum(r["claim_verified"] for r in results),
        "negative_controls_rejected": sum(not r["claim_verified"] for r in control_results),
        "negative_control_count": len(control_results),
        "proofs": results,
        "control_proofs": control_results,
        "evidence_lane": "FIRST_PRINCIPLES_MODEL_ONLY",
        "scientific_discovery": "NOT_ESTABLISHED",
        "scope": SCOPE,
    }
