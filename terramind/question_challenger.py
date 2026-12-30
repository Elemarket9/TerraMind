"""Independent descriptive challenge for a registered orbital-period catalogue model.

The holdout is a designation-ordered subset of the same catalogue, not a new
observing programme. No prediction of undiscovered planets, causal inference,
or scientific validation is claimed by this check.
"""

from __future__ import annotations

import math
import re
import statistics
import unicodedata
from itertools import combinations

MODEL = "catalogue.orbital-period-spacing.v1"
FAMILIES = ("constant_period", "linear_period", "geometric_period")
MIN_TRAINING = 3
MIN_HOLDOUT = 2
MAX_ROWS = 26
MAX_ORDINAL = 26
SCOPE = (
    "Descriptive same-catalogue comparison of frozen orbital-period models ordered by "
    "catalogue designation, not physical orbital rank. Selection effects, correlated "
    "periods and measurement uncertainty are not resolved by this comparison. It is "
    "neither independent replication nor evidence of causation, predictive validity or discovery."
)


def _number(value):
    if type(value) not in (int, float):
        raise ValueError("Expected a finite numeric period or coefficient")
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError("Expected a finite numeric period or coefficient") from exc
    if not math.isfinite(number):
        raise ValueError("Expected a finite numeric period or coefficient")
    return number


def _rows(rows):
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError("Invalid catalogue row budget")
    result = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"ordinal", "identity", "period_days"}:
            raise ValueError("Invalid catalogue row")
        ordinal, identity = row["ordinal"], row["identity"]
        if type(ordinal) is not int or not 1 <= ordinal <= MAX_ORDINAL:
            raise ValueError("Invalid catalogue ordinal")
        if (
            not isinstance(identity, str)
            or not 1 <= len(identity) <= 256
            or identity != identity.strip()
            or any(unicodedata.category(c).startswith("C") for c in identity)
        ):
            raise ValueError("Invalid catalogue identity")
        designation = re.fullmatch(r"(\S(?:.*\S)?) ([a-z])", identity)
        if designation is None or ordinal != ord(designation.group(2)) - ord("a") + 1:
            raise ValueError("Ordinal must match the exact lower-case designation suffix")
        normalized_identity = unicodedata.normalize("NFKC", identity).casefold()
        period = _number(row["period_days"])
        if period <= 0:
            raise ValueError("Orbital period must be positive")
        result.append((ordinal, normalized_identity, period))
    return result


def _check_partition(training, holdout):
    rows = training + holdout
    ordinals = [row[0] for row in rows]
    identities = [row[1] for row in rows]
    if len({identity.rsplit(" ", 1)[0] for identity in identities}) > 1:
        raise ValueError("Catalogue partition must contain planets of a single host")
    if len(set(identities)) != len(rows) or len(set(ordinals)) != len(rows):
        raise ValueError("Duplicate or overlapping catalogue rows")
    if ordinals and ordinals != list(range(ordinals[0], ordinals[0] + len(rows))):
        raise ValueError("Training and holdout must form an ordered, contiguous catalogue split")


def _regression(xs, ys):
    """Use the pairwise covariance identity, not the proposal's fit function."""
    terms = list(combinations(zip(xs, ys), 2))
    denominator = math.fsum((x2 - x1) ** 2 for (x1, _), (x2, _) in terms)
    numerator = math.fsum((x2 - x1) * (y2 - y1) for (x1, y1), (x2, y2) in terms)
    slope = numerator / denominator
    intercept = math.fsum((y - slope * x) / len(xs) for x, y in zip(xs, ys))
    return [_number(intercept), _number(slope)]


def _independent_fit(rows):
    xs = [row[0] for row in rows]
    ys = [row[2] for row in rows]
    try:
        return {
            "constant_period": [_number(math.fsum(y / len(ys) for y in ys))],
            "linear_period": _regression(xs, ys),
            "geometric_period": _regression(xs, [math.log(y) for y in ys]),
        }
    except (ArithmeticError, ValueError) as exc:
        raise ValueError("Independent fit cannot be computed on this numeric scale") from exc


def _check_hypotheses(hypotheses, expected):
    if not isinstance(hypotheses, list) or len(hypotheses) != len(FAMILIES):
        raise ValueError("Expected exactly the registered hypotheses")
    found = {}
    for hypothesis in hypotheses:
        if (
            not isinstance(hypothesis, dict)
            or hypothesis.get("family") not in FAMILIES
            or hypothesis["family"] in found
        ):
            raise ValueError("Missing, duplicate or unknown hypothesis")
        family = hypothesis["family"]
        coeffs = hypothesis.get("coefficients")
        if not isinstance(coeffs, list) or len(coeffs) != len(expected[family]):
            raise ValueError("Invalid frozen coefficients")
        coeffs = [_number(value) for value in coeffs]
        if any(
            not math.isclose(value, reference, rel_tol=1e-9, abs_tol=1e-12)
            for value, reference in zip(coeffs, expected[family])
        ):
            raise ValueError("Frozen coefficients do not reproduce independently from training")
        found[family] = coeffs
    return found


def _predict(family, coeffs, ordinal):
    if family == "constant_period":
        return coeffs[0]
    value = coeffs[0] + coeffs[1] * ordinal
    return math.exp(value) if family == "geometric_period" else value


def _score(predictions, observations):
    if any(not math.isfinite(p) or p <= 0 for p in predictions):
        raise ValueError("Model prediction is not finite and positive")
    errors = [p - y for p, y in zip(predictions, observations)]
    rmse = math.hypot(*(error / math.sqrt(len(errors)) for error in errors))
    mae = math.fsum(abs(error) / len(errors) for error in errors)
    if not all(math.isfinite(value) for value in (rmse, mae)):
        raise ValueError("Nonfinite holdout error")
    return {"rmse_days": rmse, "mae_days": mae}


def evaluate(proposal, holdout):
    """Verify frozen fits and score strictly disjoint held-out catalogue rows.

    Contract: each hypothesis has a family and coefficients, ordered as
    [mean] for constant, [intercept, slope] for linear, and
    [log_intercept, log_slope] for geometric. The latter predicts exp(a+b*x).
    No holdout-derived recalibration or inferential statistic is performed.
    """
    if not isinstance(proposal, dict) or proposal.get("model") != MODEL:
        raise ValueError("Unregistered question challenge model")
    training = _rows(proposal.get("training"))
    testing = _rows(holdout)
    _check_partition(training, testing)
    report = {
        "model": MODEL,
        "training_count": len(training),
        "holdout_count": len(testing),
        "hypotheses": [],
        "baselines": [],
        "replication": "NOT_INDEPENDENT_SAME_CATALOGUE",
        "scientific_discovery": "NOT_ESTABLISHED",
        "scope": SCOPE,
    }
    if len(training) < MIN_TRAINING or len(testing) < MIN_HOLDOUT:
        report["status"] = "INCONCLUSIVE_INSUFFICIENT_DATA"
        return report

    frozen = _check_hypotheses(proposal.get("hypotheses"), _independent_fit(training))
    observed = [row[2] for row in testing]
    baseline_values = {
        "last_training_period": training[-1][2],
        "median_training_period": statistics.median(row[2] for row in training),
    }
    for family, value in baseline_values.items():
        report["baselines"].append({"family": family, **_score([value] * len(observed), observed)})
    for family in FAMILIES:
        try:
            predictions = [_predict(family, frozen[family], row[0]) for row in testing]
            scores = _score(predictions, observed)
        except (ArithmeticError, ValueError):
            report["hypotheses"].append(
                {
                    "family": family,
                    "status": "INVALID_PREDICTION",
                    "rmse_days": None,
                    "mae_days": None,
                    "beats_both_baselines": False,
                }
            )
            continue
        beats = all(
            scores["rmse_days"] < baseline["rmse_days"]
            and scores["mae_days"] < baseline["mae_days"]
            for baseline in report["baselines"]
        )
        report["hypotheses"].append(
            {
                "family": family,
                "status": "SCORED",
                **scores,
                "beats_both_baselines": beats,
            }
        )
    report["status"] = "DESCRIPTIVE_HOLDOUT_EVALUATED"
    return report
