"""Usefulness is not truth: anti-shortcut checks after an exact identity proof.

The shape normalizer intentionally does not expand products/powers. Full
polynomial equality would condemn every valid identity as a tautology.
"""

from fractions import Fraction
from . import math_world as mw


def constant(q):
    return ("const", q.numerator, q.denominator)


def mult(items):
    flat = []
    factor = Fraction(1)
    for v in items:
        parts = v[1:] if v[0] == "mul" else (v,)
        for p in parts:
            if p[0] == "const":
                factor *= Fraction(p[1], p[2])
            else:
                flat.append(p)
    if factor == 0:
        return constant(factor)
    flat.sort(key=repr)
    if factor != 1 or not flat:
        flat.insert(0, constant(factor))
    return flat[0] if len(flat) == 1 else ("mul", *flat)


def split_coefficient(t):
    if t[0] == "const":
        return Fraction(t[1], t[2]), None
    if t[0] == "mul" and t[1][0] == "const":
        tail = t[2:]
        return Fraction(t[1][1], t[1][2]), tail[0] if len(tail) == 1 else ("mul", *tail)
    return Fraction(1), t


def shape(ast):
    op = ast[0]
    if op == "const":
        return constant(Fraction(ast[1], ast[2]))
    if op == "var":
        return tuple(ast)
    if op == "neg":
        return mult((constant(Fraction(-1)), shape(ast[1])))
    if op == "mul":
        return mult((shape(ast[1]), shape(ast[2])))
    if op == "pow":
        base = shape(ast[1])
        exponent = ast[2]
        if exponent == 0:
            return constant(Fraction(1))
        if exponent == 1:
            return base
        if base[0] == "const":
            return constant(Fraction(base[1], base[2]) ** exponent)
        return ("pow", base, exponent)
    a, b = shape(ast[1]), shape(ast[2])
    terms = (a[1:] if a[0] == "add" else (a,)) + (b[1:] if b[0] == "add" else (b,))
    grouped = {}
    for t in terms:
        q, atom = split_coefficient(t)
        grouped[atom] = grouped.get(atom, Fraction(0)) + q
    result = []
    for atom, q in grouped.items():
        if q:
            result.append(constant(q) if atom is None else mult((constant(q), atom)))
    result.sort(key=repr)
    return (
        constant(Fraction(0)) if not result else result[0] if len(result) == 1 else ("add", *result)
    )


def children(ast):
    op = ast[0]
    if op in ("const", "var"):
        return ()
    if op in ("neg", "pow"):
        return (ast[1],)
    return (ast[1], ast[2])


def contains_equivalent_subtree(ast, target):
    return shape(ast) == target or any(
        contains_equivalent_subtree(c, target) for c in children(ast)
    )


def shape_size(s):
    if s[0] in ("const", "var"):
        return 1
    if s[0] == "pow":
        return 1 + shape_size(s[1])
    return 1 + sum(shape_size(c) for c in s[1:])


RULES = ("binomial_square_expansion", "distributive_expansion", "difference_of_squares")


def independent_rewrites(lhs):
    """Registered algebraic rules inspect structure, not source residual."""
    if lhs[0] == "pow" and lhs[2] == 2 and lhs[1][0] == "add":
        a, b = lhs[1][1:]
        yield (
            "binomial_square_expansion",
            mw.add(mw.add(mw.power(a, 2), mw.mul(mw.const(2), mw.mul(a, b))), mw.power(b, 2)),
        )
    if lhs[0] == "mul":
        a, b = lhs[1:]
        if b[0] == "add":
            c, d = b[1:]
            yield "distributive_expansion", mw.add(mw.mul(a, c), mw.mul(a, d))
        elif a[0] == "add":
            c, d = a[1:]
            yield "distributive_expansion", mw.add(mw.mul(c, b), mw.mul(d, b))
        if (
            a[0] == "add"
            and b[0] == "add"
            and b[2][0] == "neg"
            and shape(a[1]) == shape(b[1])
            and shape(a[2]) == shape(b[2][1])
        ):
            yield "difference_of_squares", mw.add(mw.power(a[1], 2), mw.neg(mw.power(a[2], 2)))


def gate(source, revised, operation):
    """Only called after exact proof. This is a scoped, conservative usefulness
    screen, not a general decidability/novelty oracle.
    """
    a = source["left"]
    b = source["right"]
    r = revised["right"]
    lhs = shape(a)
    old = shape(b)
    new = shape(r)
    old_size, new_size = shape_size(old), shape_size(new)
    decision = {
        "accepted": False,
        "old_structural_nodes": old_size,
        "new_structural_nodes": new_size,
        "operation": operation,
        "reason": "UNSUPPORTED_REPAIR_PROVENANCE",
    }
    if operation == "symbolic_residual":
        decision["reason"] = "FULL_RESIDUAL_ADDBACK"
    elif shape(revised["left"]) != lhs:
        decision["reason"] = "ORIGINAL_LEFT_CHANGED"
    elif lhs == new:
        decision["reason"] = "STRUCTURAL_TAUTOLOGY"
    elif contains_equivalent_subtree(r, lhs):
        decision["reason"] = "ORIGINAL_LEFT_COPIED_IN_RIGHT"
    elif operation in RULES:
        expected = {name: rhs for name, rhs in independent_rewrites(a)}
        if operation in expected and r == expected[operation]:
            decision.update(accepted=True, reason="INDEPENDENT_STRUCTURAL_REWRITE")
        else:
            decision["reason"] = "REWRITE_DOES_NOT_MATCH_REGISTERED_RULE"
    elif operation == "witness_residual" and new_size <= old_size:
        # A constant cleanup that removes an injected constant is not a new
        # theorem, but it is a non-residual-copy verified correction.
        decision.update(accepted=True, reason="NONINCREASING_CONSTANT_CLEANUP")
    else:
        decision["reason"] = "NO_INDEPENDENT_OR_NONINCREASING_REWRITE"
    return decision
