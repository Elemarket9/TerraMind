"""Mathematical universe: exact polynomial conjectures over Q.

An independent sparse polynomial normalizer plus direct exact rational
evaluation on a degree-complete grid provides a checkable identity certificate.
A single exact witness refutes a universal identity. Bounds are computational,
not mathematical contradictions.
"""

from __future__ import annotations

from fractions import Fraction
from itertools import product
from .vault import canonical, digest
from .invention import keys, require, exact_int
from .worlds import definition
from .physics_world import check

MODEL = "math.rational-polynomial-identity.v1"
GENERATOR = "dream.polynomial-conjecture-sweep.v1"
VALIDATOR = "challenger.exact-polynomial-proof.v1"
DOMAIN = "MATH_UNIVERSE"
LANE = "FIRST_PRINCIPLES"
EVIDENCE_KIND = "EXACT_FORMAL_COMPUTATION_NOT_OBSERVATION"
SCOPE = "Universal polynomial identity over rational x,y under rational ring axioms; no general theorem prover, empirical or physical claim."


class BudgetExceeded(ValueError):
    pass


def degree(ast, depth=0):
    """Independent syntactic upper bound on each variable degree and node count."""
    require(
        isinstance(ast, list) and ast and isinstance(ast[0], str) and depth <= 12,
        "Invalid or overdeep conjecture node",
    )
    op = ast[0]
    if op == "const":
        require(
            len(ast) == 3
            and exact_int(ast[1], -1000000, 1000000)
            and exact_int(ast[2], 1, 1000000),
            "Invalid rational constant",
        )
        return (0, 0), 1
    if op == "var":
        require(len(ast) == 2 and ast[1] in ("x", "y"), "Unknown polynomial variable")
        return ((1, 0) if ast[1] == "x" else (0, 1)), 1
    if op in ("neg", "pow"):
        require(len(ast) == (2 if op == "neg" else 3), "Invalid unary AST node")
        d, n = degree(ast[1], depth + 1)
        if op == "pow":
            require(exact_int(ast[2], 0, 8), "Unsupported polynomial exponent")
            return tuple(x * ast[2] for x in d), n + 1
        return d, n + 1
    require(op in ("add", "mul") and len(ast) == 3, "Unregistered mathematical operator")
    a, n = degree(ast[1], depth + 1)
    b, k = degree(ast[2], depth + 1)
    return (tuple(max(a[i], b[i]) if op == "add" else a[i] + b[i] for i in range(2)), n + k + 1)


def protocol():
    return {"maximum_degree": 16, "maximum_grid_points": 289, "coefficient_bit_limit": 4096}


def validate(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(p, "left right") and c == {"kind": "universal_rational_polynomial_identity"},
        "Unsupported mathematical conjecture",
    )
    _, a = degree(p["left"])
    _, b = degree(p["right"])
    require(a + b <= 128, "Conjecture exceeds AST node budget")
    require(
        keys(s, "maximum_degree maximum_grid_points coefficient_bit_limit")
        and exact_int(s["maximum_degree"], 1, 16)
        and exact_int(s["maximum_grid_points"], 1, 289)
        and exact_int(s["coefficient_bit_limit"], 64, 4096),
        "Invalid exact proof budget",
    )


def const(x):
    return ["const", x, 1]


def add(a, b):
    return ["add", a, b]


def mul(a, b):
    return ["mul", a, b]


def neg(a):
    return ["neg", a]


def power(a, k):
    return ["pow", a, k]


def generate(seed, ts):
    # Seeded symbolic compositions and their challenged mutations. These are
    # algebraic rediscovery/calibration candidates, not claimed new theorems.
    x = ["var", "x"]
    y = ["var", "y"]
    for i in range(6):
        h = int(digest(canonical([seed, i]))[:12], 16)
        a = i + 1
        b = 1 + (h // 5) % 5
        A = add(mul(const(a), x), const(b))
        B = add(mul(const(b), y), const(-a))
        if i % 3 == 0:
            left = power(add(A, B), 2)
            right = add(add(power(A, 2), mul(const(2), mul(A, B))), power(B, 2))
        elif i % 3 == 1:
            left = mul(add(A, B), add(A, neg(B)))
            right = add(power(A, 2), neg(power(B, 2)))
        else:
            C = add(x, y)
            left = mul(A, add(B, C))
            right = add(mul(A, B), mul(A, C))
        m = definition(
            MODEL,
            {"left": left, "right": right},
            protocol(),
            {"kind": "universal_rational_polynomial_identity"},
            ts,
            seed,
        )
        yield m
        # A small algebraic mutation is a distinct conjecture, not a changed proof.
        yield definition(
            MODEL,
            {"left": left, "right": add(right, const(1))},
            protocol(),
            {"kind": "universal_rational_polynomial_identity"},
            ts,
            seed,
            digest(canonical(m)),
        )
    high = power(power(add(x, y), 8), 8)
    yield definition(
        MODEL,
        {"left": high, "right": high},
        {**protocol(), "maximum_degree": 8},
        {"kind": "universal_rational_polynomial_identity"},
        ts,
        seed,
    )


def bounded(v, limit):
    if max(abs(v.numerator).bit_length(), v.denominator.bit_length()) > limit:
        raise BudgetExceeded("Exact rational bit budget exceeded")
    return v


def evaluate(ast, x, y, limit):
    """Direct recursive exact evaluation; does not use polynomial normalizer."""
    op = ast[0]
    if op == "const":
        return bounded(Fraction(ast[1], ast[2]), limit)
    if op == "var":
        return x if ast[1] == "x" else y
    a = evaluate(ast[1], x, y, limit)
    if op == "neg":
        return -a
    if op == "pow":
        return bounded(a ** ast[2], limit)
    b = evaluate(ast[2], x, y, limit)
    return bounded(a + b if op == "add" else a * b, limit)


def plus(a, b, limit):
    out = dict(a)
    for k, v in b.items():
        value = bounded(out.get(k, Fraction(0)) + v, limit)
        if value:
            out[k] = value
        else:
            out.pop(k, None)
    if len(out) > 512:
        raise BudgetExceeded("Polynomial term budget exceeded")
    return out


def times(a, b, limit):
    out = {}
    for (i, j), u in a.items():
        for (k, l), v in b.items():
            key = (i + k, j + l)
            value = bounded(out.get(key, Fraction(0)) + bounded(u * v, limit), limit)
            if value:
                out[key] = value
            else:
                out.pop(key, None)
            if len(out) > 512:
                raise BudgetExceeded("Polynomial term budget exceeded")
    return out


def polynomial(ast, limit):
    """Exact sparse-coefficient normalization, independently of point evaluation."""
    op = ast[0]
    if op == "const":
        q = bounded(Fraction(ast[1], ast[2]), limit)
        return {(0, 0): q} if q else {}
    if op == "var":
        return {(1, 0) if ast[1] == "x" else (0, 1): Fraction(1)}
    a = polynomial(ast[1], limit)
    if op == "neg":
        return {k: -v for k, v in a.items()}
    if op == "pow":
        out = {(0, 0): Fraction(1)}
        for _ in range(ast[2]):
            out = times(out, a, limit)
        return out
    b = polynomial(ast[2], limit)
    return plus(a, b, limit) if op == "add" else times(a, b, limit)


def rational(v):
    return [v.numerator, v.denominator]


def challenge(w):
    p, s = w["parameters"], w["protocol"]
    a, _ = degree(p["left"])
    b, _ = degree(p["right"])
    dx, dy = max(a[0], b[0]), max(a[1], b[1])
    grid = (dx + 1) * (dy + 1)
    metrics = {"degree_bounds": [dx, dy], "required_grid_points": grid, "checked_grid_points": 0}
    if max(dx, dy) > s["maximum_degree"] or grid > s["maximum_grid_points"]:
        return (
            "INCONCLUSIVE",
            [
                check(
                    "proof_resource_domain",
                    "INCONCLUSIVE",
                    "Degree-complete proof grid exceeds registered search budget.",
                )
            ],
            metrics,
            [],
        )
    rows = []
    limit = s["coefficient_bit_limit"]
    try:
        # For an identity over Q of bounded degrees dx,dy, vanishing at
        # dx+1 by dy+1 distinct rational points establishes zero polynomial
        # by the univariate root bound applied in each variable.
        for i, j in product(range(dx + 1), range(dy + 1)):
            left = evaluate(p["left"], Fraction(i), Fraction(j), limit)
            right = evaluate(p["right"], Fraction(i), Fraction(j), limit)
            row = {
                "kind": "exact_point",
                "x": i,
                "y": j,
                "left": rational(left),
                "right": rational(right),
                "evidence_kind": EVIDENCE_KIND,
            }
            rows.append(row)
            metrics["checked_grid_points"] += 1
            if left != right:
                metrics["counterexample"] = row
                return (
                    "CONTRADICTED_IN_SCOPE",
                    [
                        check(
                            "exact_counterexample",
                            "FAIL",
                            "One exact rational assignment falsifies the universal identity.",
                        )
                    ],
                    metrics,
                    rows,
                )
        left = polynomial(p["left"], limit)
        right = polynomial(p["right"], limit)
        if left != right:
            return (
                "INCONCLUSIVE",
                [
                    check(
                        "independent_normalization",
                        "INCONCLUSIVE",
                        "Exact checker disagreement; no proof issued.",
                    )
                ],
                metrics,
                rows,
            )
        metrics["coefficient_count"] = len(left)
        for (i, j), value in sorted(left.items()):
            rows.append(
                {
                    "kind": "normalized_coefficient",
                    "powers": [i, j],
                    "value": rational(value),
                    "evidence_kind": EVIDENCE_KIND,
                }
            )
    except BudgetExceeded as e:
        return (
            "INCONCLUSIVE",
            [check("exact_arithmetic_budget", "INCONCLUSIVE", str(e))],
            metrics,
            rows,
        )
    return (
        "FORMALLY_ESTABLISHED",
        [
            check(
                "degree_complete_grid",
                "PASS",
                "Exact equal values at dx+1 by dy+1 distinct rational points; polynomial root bound proves the identity.",
            ),
            check(
                "independent_normalization",
                "PASS",
                "Both expressions independently normalize to identical rational coefficients.",
            ),
        ],
        metrics,
        rows,
    )
