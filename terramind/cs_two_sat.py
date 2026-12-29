"""CS-01: deterministic 2-CNF solving and separate certificate verification.

The computational trials are exact Boolean instances, not observations.
No generated executable code, external calls or claims about general SAT.
"""

from __future__ import annotations

from collections import deque
from itertools import combinations
from hashlib import sha256

from .invention import exact_int, keys, require
from .physics_world import check
from .worlds import definition

MODEL = "cs.two-sat.v1"
GENERATOR = "dream.two-sat-calibration.v1"
VALIDATOR = "challenger.two-sat-certificates.v1"
DOMAIN = "COMPUTER_SCIENCE"
LANE = "FIRST_PRINCIPLES"
EVIDENCE_KIND = "EXACT_FORMAL_COMPUTATION_NOT_OBSERVATION"
SCOPE = (
    "Exact certificates for finite explicit 2-CNF instances; adjacency-list "
    "graph-work bound in the RAM model. Known 2-SAT theorem calibration, "
    "not a new theorem, general SAT algorithm or P versus NP result."
)
ALGORITHMS = ("scc", "single_implication_control", "inverted_assignment_control")
FAMILIES = ("canonical_two", "canonical_three", "seeded_large")
MAX_VARIABLES = 10000
MAX_CLAUSES = 50000


def validate_formula(formula):
    require(
        keys(formula, "variables clauses")
        and exact_int(formula["variables"], 0, MAX_VARIABLES)
        and isinstance(formula["clauses"], list)
        and len(formula["clauses"]) <= MAX_CLAUSES,
        "Invalid 2-CNF dimensions",
    )
    n = formula["variables"]
    for clause in formula["clauses"]:
        require(
            isinstance(clause, list)
            and len(clause) <= 2
            and all(exact_int(lit, -n, n) and lit != 0 for lit in clause),
            "Invalid 2-CNF clause or literal",
        )


def protocol():
    return {"oracle_max_variables": 8}


def validate(w):
    p, s, c = w["parameters"], w["protocol"], w["claim"]
    require(
        keys(s, "oracle_max_variables")
        and exact_int(s["oracle_max_variables"], 0, 8)
        and c == {"kind": "correct_decisions_on_frozen_instances"}
        and isinstance(p, dict)
        and p.get("algorithm") in ALGORITHMS,
        "Invalid CS-01 claim, algorithm or protocol",
    )
    if keys(p, "algorithm formula"):
        validate_formula(p["formula"])
    else:
        require(
            keys(p, "algorithm family") and p["family"] in FAMILIES,
            "Expected explicit 2-CNF or registered benchmark family",
        )


def literal_index(lit):
    return 2 * (abs(lit) - 1) + int(lit < 0)


def index_literal(i):
    return -(i // 2 + 1) if i % 2 else i // 2 + 1


def solve(formula, algorithm="scc"):
    """Iterative Kosaraju; record actual graph operations, no timing proxy."""
    validate_formula(formula)
    require(algorithm in ALGORITHMS, "Unknown 2-SAT algorithm")
    n, clauses = formula["variables"], formula["clauses"]
    work = dict(
        vertices=2 * n,
        clauses=len(clauses),
        edges_built=0,
        forward_vertices=0,
        forward_edges=0,
        reverse_vertices=0,
        reverse_edges=0,
        witness_edges=0,
    )
    for k, clause in enumerate(clauses):
        if not clause:
            return {"kind": "UNSAT_EMPTY_CLAUSE", "clause_index": k}, work
    adj = [[] for _ in range(2 * n)]
    rev = [[] for _ in adj]
    for clause in clauses:
        a, b = (literal_index(clause[0]), literal_index(clause[-1]))
        edges = [(a ^ 1, b), (b ^ 1, a)]
        if algorithm == "single_implication_control":
            edges = edges[:1]  # intentionally incomplete negative control
        for u, v in edges:
            adj[u].append(v)
            rev[v].append(u)
            work["edges_built"] += 1

    seen = bytearray(2 * n)
    finish = []
    for start in range(2 * n):
        if seen[start]:
            continue
        seen[start] = 1
        work["forward_vertices"] += 1
        stack = [(start, 0)]
        while stack:
            u, pos = stack[-1]
            if pos == len(adj[u]):
                finish.append(u)
                stack.pop()
                continue
            stack[-1] = (u, pos + 1)
            v = adj[u][pos]
            work["forward_edges"] += 1
            if not seen[v]:
                seen[v] = 1
                work["forward_vertices"] += 1
                stack.append((v, 0))

    comp = [-1] * (2 * n)
    next_component = 0
    for start in reversed(finish):
        if comp[start] != -1:
            continue
        comp[start] = next_component
        stack = [start]
        while stack:
            u = stack.pop()
            work["reverse_vertices"] += 1
            for v in rev[u]:
                work["reverse_edges"] += 1
                if comp[v] == -1:
                    comp[v] = next_component
                    stack.append(v)
        next_component += 1

    def path(start, end):
        parent = {start: None}
        queue = deque([start])
        while queue and end not in parent:
            u = queue.popleft()
            for v in adj[u]:
                work["witness_edges"] += 1
                if v not in parent:
                    parent[v] = u
                    queue.append(v)
        require(end in parent, "SCC witness construction failed")
        out = []
        v = end
        while v is not None:
            out.append(index_literal(v))
            v = parent[v]
        return list(reversed(out))

    for v in range(n):
        pos = 2 * v
        if comp[pos] == comp[pos + 1]:
            return {
                "kind": "UNSAT_PATHS",
                "variable": v + 1,
                "positive_to_negative": path(pos, pos + 1),
                "negative_to_positive": path(pos + 1, pos),
            }, work
    assignment = [comp[i] > comp[i + 1] for i in range(0, 2 * n, 2)]
    if algorithm == "inverted_assignment_control":
        assignment = [not b for b in assignment]
    return {"kind": "SAT", "assignment": assignment}, work


def verify_certificate(formula, cert):
    """Independent verifier works directly with original signed clauses.
    It never calls the SCC solver or trusts its labels or graph.
    """
    validate_formula(formula)
    if not isinstance(cert, dict):
        return False
    n, clauses = formula["variables"], formula["clauses"]
    kind = cert.get("kind")
    if kind == "SAT":
        if not keys(cert, "kind assignment"):
            return False
        a = cert["assignment"]
        return (
            isinstance(a, list)
            and len(a) == n
            and all(type(b) is bool for b in a)
            and all(any(a[abs(lit) - 1] == (lit > 0) for lit in clause) for clause in clauses)
        )
    if kind == "UNSAT_EMPTY_CLAUSE":
        k = cert.get("clause_index")
        return (
            keys(cert, "kind clause_index")
            and exact_int(k, 0, len(clauses) - 1)
            and clauses[k] == []
        )
    if kind != "UNSAT_PATHS" or not keys(
        cert, "kind variable positive_to_negative negative_to_positive"
    ):
        return False
    x = cert["variable"]
    if not exact_int(x, 1, n):
        return False
    edges = set()
    for c in clauses:
        if len(c) == 1:
            edges.add((-c[0], c[0]))
        elif len(c) == 2:
            edges.add((-c[0], c[1]))
            edges.add((-c[1], c[0]))

    def valid_path(p, start, end):
        return (
            isinstance(p, list)
            and 2 <= len(p) <= 2 * n
            and all(exact_int(v, -n, n) and v != 0 for v in p)
            and p[0] == start
            and p[-1] == end
            and len(set(p)) == len(p)
            and all((a, b) in edges for a, b in zip(p, p[1:]))
        )

    return valid_path(cert["positive_to_negative"], x, -x) and valid_path(
        cert["negative_to_positive"], -x, x
    )


def truth_table(formula, limit=8):
    """Independent exhaustive oracle; never returns guessed UNSAT."""
    validate_formula(formula)
    require(exact_int(limit, 0, 8), "Invalid exhaustive oracle budget")
    n = formula["variables"]
    if n > limit:
        return None
    for bits in range(1 << n):
        if all(
            any(bool(bits & (1 << (abs(lit) - 1))) == (lit > 0) for lit in c)
            for c in formula["clauses"]
        ):
            return True
    return False


def cases(family, seed):
    if family in ("canonical_two", "canonical_three"):
        n = 2 if family == "canonical_two" else 3
        literals = list(range(-n, 0)) + list(range(1, n + 1))
        clauses = [()] + [(lit,) for lit in literals] + list(combinations(literals, 2))
        groups = range(len(clauses) + 1) if n == 2 else range(4)
        for k in groups:
            for selection in combinations(clauses, k):
                yield {"variables": n, "clauses": [list(c) for c in selection]}
        # Noncanonical syntax and unused variables.
        yield {"variables": 0, "clauses": []}
        yield {"variables": 0, "clauses": [[]]}
        yield {"variables": n, "clauses": [[1, 1], [-1, 1], [1], [1]]}
        yield {"variables": n, "clauses": [[-1, -1], [1, 1]]}
        return
    require(family == "seeded_large", "Unknown benchmark family")
    # Versioned deterministic integer stream (independent of Python's RNG
    # implementation). This is a reproducibility tool, not a security RNG.
    counter = 0

    def choose(bound):
        nonlocal counter
        counter += 1
        return int.from_bytes(sha256(f"cs01-v1:{seed}:{counter}".encode()).digest(), "big") % bound

    for n in (16, 128, 1024, 4096):
        # SAT planted assignment with varying structure; exact certificate required.
        planted = [bool(choose(2)) for _ in range(n)]
        clauses = []
        for _ in range(4 * n):
            i, j = choose(n), choose(n)
            a = i + 1 if planted[i] else -(i + 1)
            b = (j + 1) * (-1, 1)[choose(2)]
            clauses.append([a, b] if choose(2) else [b, a])
        yield {"variables": n, "clauses": clauses}
        # Contradictory long implication chain: independent two-path witness.
        yield {"variables": n, "clauses": [[1], [-n]] + [[-i, i + 1] for i in range(1, n)]}


def graph_work_valid(formula, work, algorithm):
    n, m = formula["variables"], len(formula["clauses"])
    if any(not c for c in formula["clauses"]):
        return work["edges_built"] == 0 and all(
            work[k] == 0
            for k in (
                "forward_vertices",
                "forward_edges",
                "reverse_vertices",
                "reverse_edges",
                "witness_edges",
            )
        )
    expected = m if algorithm == "single_implication_control" else 2 * m
    return (
        work["edges_built"] == expected
        and work["forward_vertices"] == work["reverse_vertices"] == 2 * n
        and work["forward_edges"] == work["reverse_edges"] == expected
        and 0 <= work["witness_edges"] <= 2 * expected
    )


def challenge(w):
    p, alg = w["parameters"], w["parameters"]["algorithm"]
    suite = [p["formula"]] if "formula" in p else cases(p["family"], w["seed"])
    counts = dict(
        instances=0,
        sat=0,
        unsat=0,
        invalid_certificates=0,
        oracle_checked=0,
        oracle_disagreements=0,
        work_violations=0,
        max_variables=0,
        max_clauses=0,
        graph_edge_scans=0,
    )
    rows = []
    for f in suite:
        cert, work = solve(f, alg)
        valid = verify_certificate(f, cert)
        oracle = truth_table(f, w["protocol"]["oracle_max_variables"])
        sat = cert["kind"] == "SAT"
        bounded = graph_work_valid(f, work, alg)
        counts["instances"] += 1
        counts["sat" if sat else "unsat"] += 1
        counts["invalid_certificates"] += int(not valid)
        counts["oracle_checked"] += int(oracle is not None)
        counts["oracle_disagreements"] += int(oracle is not None and oracle != sat)
        counts["work_violations"] += int(not bounded)
        counts["max_variables"] = max(counts["max_variables"], f["variables"])
        counts["max_clauses"] = max(counts["max_clauses"], len(f["clauses"]))
        counts["graph_edge_scans"] += (
            work["forward_edges"] + work["reverse_edges"] + work["witness_edges"]
        )
        rows.append(
            {
                "formula": f,
                "certificate": cert,
                "certificate_valid": valid,
                "exhaustive_oracle": oracle,
                "work": work,
                "work_within_bound": bounded,
            }
        )
    checks = [
        check(
            "independent_certificate",
            "FAIL" if counts["invalid_certificates"] else "PASS",
            "Check each SAT assignment or UNSAT implication-path/empty-clause witness against original clauses.",
        ),
        check(
            "truth_table_oracle",
            "FAIL"
            if counts["oracle_disagreements"]
            else "PASS"
            if counts["oracle_checked"]
            else "INCONCLUSIVE",
            "Exact enumeration within the declared variable budget; no extrapolation.",
        ),
        check(
            "linear_graph_work",
            "FAIL" if counts["work_violations"] else "PASS",
            "Two SCC passes scan each directed edge once; at most two witness searches scan at most all edges each.",
        ),
    ]
    bad = any(
        counts[k] for k in ("invalid_certificates", "oracle_disagreements", "work_violations")
    )
    # The negative controls cannot promote even if a selected case passes.
    verdict = (
        "CONTRADICTED_IN_SCOPE"
        if bad
        else "FORMALLY_ESTABLISHED"
        if alg == "scc"
        else "CONSISTENCY_CHECKED"
    )
    return verdict, checks, counts, rows


def generate(seed, ts):
    for f, algorithm in (
        ("canonical_two", "scc"),
        ("canonical_three", "scc"),
        ("seeded_large", "scc"),
        ("canonical_two", "single_implication_control"),
        ("canonical_two", "inverted_assignment_control"),
    ):
        yield definition(
            MODEL,
            {"family": f, "algorithm": algorithm},
            protocol(),
            {"kind": "correct_decisions_on_frozen_instances"},
            ts,
            seed,
        )
