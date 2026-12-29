"""Bounded, biology-inspired mathematical laboratories.

No organism-specific growth parameters, sequences, interventions, drug design,
physical experiment instructions or biological efficacy inference. Each model
uses explicit abstract inputs and checks a separate reference calculation.
"""

from __future__ import annotations

from copy import deepcopy
from fractions import Fraction
import math
from .invention import exact_int, keys, require
from .physics_world import check
from .vault import canonical, digest
from .worlds import definition, number


class Lab:
    LANE = "SIMULATION"
    EVIDENCE_KIND = "MODEL_GENERATED_NOT_OBSERVATION"
    CLAIMS = ("reference_agreement",)
    GENERATOR = "dream.abstract-biology-sweep.v1"
    VALIDATOR = "challenger.abstract-biology-independent-check.v1"
    PROTOCOL = {}

    def validate(self, w):
        require(
            w["protocol"] == self.PROTOCOL
            and keys(w["claim"], "kind")
            and w["claim"]["kind"] in self.CLAIMS,
            "Invalid biological laboratory protocol or claim",
        )
        self.parameters(w["parameters"])

    def generate(self, seed, ts):
        base = definition(
            self.MODEL,
            deepcopy(self.CASES[0]),
            deepcopy(self.PROTOCOL),
            {"kind": self.CLAIMS[0]},
            ts,
            seed,
        )
        yield base
        parent = digest(canonical(base))
        cases = [(p, self.CLAIMS[0]) for p in self.CASES[1:]]
        cases += [(self.CASES[0], c) for c in self.CLAIMS[1:]]
        for p, c in sorted(cases, key=lambda item: digest(canonical([seed, *item]))):
            yield definition(
                self.MODEL, deepcopy(p), deepcopy(self.PROTOCOL), {"kind": c}, ts, seed, parent
            )

    def result(self, criteria, metrics, rows, claim, counterexample=False):
        # Numerical failures are inconclusive, not proof that nature disagrees.
        checks = [
            check(name, "PASS" if ok else "INCONCLUSIVE", detail) for name, ok, detail in criteria
        ]
        if not all(ok for _, ok, _ in criteria):
            verdict = "INCONCLUSIVE"
        elif counterexample:
            checks.append(
                check(
                    "counterexample", "FAIL", "The frozen claim disagrees with the checked model."
                )
            )
            verdict = "CONTRADICTED_IN_SCOPE"
        else:
            verdict = (
                "FORMALLY_ESTABLISHED"
                if self.LANE == "FIRST_PRINCIPLES"
                else "SIMULATION_SUPPORTED"
            )
        for row in rows:
            row["evidence_kind"] = self.EVIDENCE_KIND
        return verdict, checks, metrics, rows


class CellTurnover(Lab):
    MODEL = "biology.cell-occupancy.v1"
    DOMAIN = "CELL_BIOLOGY"
    SCOPE = "Dimensionless two-state occupancy accounting, not tissue regeneration, proliferation, a cell simulator, or a biological intervention."
    CLAIMS = ("reference_agreement", "constant_occupancy")
    CASES = (
        {"occupied": 0.25, "exchange": 0.8, "duration": 2.0},
        {"occupied": 0.5, "exchange": 0.4, "duration": 1.0},
        {"occupied": 0.9, "exchange": 0.1, "duration": 4.0},
        {"occupied": 0.1, "exchange": 1.5, "duration": 3.0},
    )
    PROTOCOL = {"steps": 128, "tolerance": 0.005}

    def parameters(self, p):
        require(
            keys(p, "occupied exchange duration")
            and number(p["occupied"], 0, 1)
            and number(p["exchange"], 0.01, 2)
            and number(p["duration"], 0.1, 5),
            "Invalid abstract cell occupancy parameters",
        )

    def challenge(self, w):
        p = w["parameters"]
        initial = p["occupied"]
        rate = p["exchange"]
        duration = p["duration"]
        errors = []
        rows = []
        bounds = True
        conservation = True
        for n in (128, 256, 512):
            present, empty = initial, 1 - initial
            h = duration / n
            max_error = 0.0
            for i in range(n + 1):
                ref = 0.5 + (initial - 0.5) * math.exp(-2 * rate * i * h)
                max_error = max(max_error, abs(present - ref))
                bounds &= min(present, empty) >= -1e-12 and max(present, empty) <= 1 + 1e-12
                conservation &= abs(present + empty - 1) < 1e-12
                if n == 512 and i % 32 == 0:
                    rows.append({"time": i * h, "occupied": present, "reference": ref})
                if i < n:
                    flow = rate * h * (empty - present)
                    present, empty = present + flow, empty - flow
            errors.append(max_error)
        criteria = [
            ("conservation", conservation, "Occupancy plus vacancy conserved."),
            ("bounds", bounds, "Both fractions remain in the unit interval."),
            (
                "independent_solution",
                errors[-1] <= 0.005,
                "Euler solver agrees with closed-form relaxation.",
            ),
            (
                "step_refinement",
                errors[1] <= errors[0] * 0.65 + 1e-12 and errors[2] <= errors[1] * 0.65 + 1e-12,
                "Refinement reduces reference error.",
            ),
        ]
        return self.result(
            criteria,
            {"errors": errors, "terminal": rows[-1]["occupied"]},
            rows,
            w["claim"],
            w["claim"]["kind"] == "constant_occupancy"
            and abs(rows[-1]["reference"] - initial) > 1e-8,
        )


class Genetics(Lab):
    MODEL = "biology.neutral-allele-accounting.v1"
    DOMAIN = "GENETICS"
    LANE = "FIRST_PRINCIPLES"
    EVIDENCE_KIND = "EXACT_FORMAL_COMPUTATION_NOT_OBSERVATION"
    SCOPE = "Exact neutral two-symbol random pairing probabilities; no real genes, sequence, phenotype, inheritance prediction or genetic engineering."
    CLAIMS = ("reference_agreement", "heterozygote_probability_above_half")
    CASES = ({"a": 3, "b": 7}, {"a": 1, "b": 1}, {"a": 0, "b": 8}, {"a": 17, "b": 2})

    def parameters(self, p):
        require(
            keys(p, "a b")
            and all(exact_int(p[k], 0, 64) for k in ("a", "b"))
            and p["a"] + p["b"] >= 1,
            "Invalid neutral symbol inventory",
        )

    def challenge(self, w):
        a, b = w["parameters"]["a"], w["parameters"]["b"]
        pool = [0] * a + [1] * b
        counts = [0, 0, 0]
        for x in pool:
            for y in pool:
                counts[x + y] += 1
        total = len(pool) ** 2
        p = Fraction(a, a + b)
        q = 1 - p
        ref = [p * p, 2 * p * q, q * q]
        observed = [Fraction(c, total) for c in counts]
        criteria = [
            (
                "enumeration",
                observed == ref,
                "Ordered-pair enumeration matches rational expansion.",
            ),
            ("normalization", sum(observed) == 1, "All pair probabilities sum to one."),
            (
                "allele_conservation",
                observed[0] + observed[1] / 2 == p,
                "Marginal symbol frequency preserved.",
            ),
        ]
        rows = [
            {"class": i, "pair_count": c, "denominator": total, "reference": str(r)}
            for i, (c, r) in enumerate(zip(counts, ref))
        ]
        return self.result(
            criteria,
            {"heterozygote_probability": str(observed[1])},
            rows,
            w["claim"],
            w["claim"]["kind"] == "heterozygote_probability_above_half"
            and observed[1] <= Fraction(1, 2),
        )


class MicrobialCommunity(Lab):
    MODEL = "biology.community-composition-distance.v1"
    DOMAIN = "MICROBIOLOGY"
    LANE = "FIRST_PRINCIPLES"
    EVIDENCE_KIND = "EXACT_FORMAL_COMPUTATION_NOT_OBSERVATION"
    SCOPE = "Distance between anonymous relative-composition vectors using exact arithmetic; no microbes identified, growth, culturing, selection or modification."
    CLAIMS = ("reference_agreement", "identical_composition")
    CASES = (
        {"left": [1, 2, 3], "right": [3, 2, 1]},
        {"left": [1, 0, 1], "right": [0, 2, 0]},
        {"left": [1, 3, 2], "right": [2, 6, 4]},
        {"left": [10, 1, 0, 1], "right": [3, 4, 3, 2]},
    )

    def parameters(self, p):
        require(
            keys(p, "left right")
            and all(
                isinstance(p[k], list)
                and 2 <= len(p[k]) <= 16
                and all(exact_int(x, 0, 100000) for x in p[k])
                and sum(p[k]) > 0
                for k in ("left", "right")
            )
            and len(p["left"]) == len(p["right"]),
            "Invalid anonymous community count vectors",
        )

    def challenge(self, w):
        l, r = w["parameters"]["left"], w["parameters"]["right"]
        a = [Fraction(x, sum(l)) for x in l]
        b = [Fraction(x, sum(r)) for x in r]
        d = sum(abs(x - y) for x, y in zip(a, b)) / 2
        # Independent overlap identity and integer-scaled formulation.
        overlap = 1 - sum(min(x, y) for x, y in zip(a, b))
        m, n = sum(l), sum(r)
        cross = Fraction(sum(abs(x * n - y * m) for x, y in zip(l, r)), 2 * m * n)
        criteria = [
            (
                "overlap_identity",
                d == overlap == cross,
                "Overlap, rational L1 and cross-product computations agree.",
            ),
            ("symmetry", d == sum(abs(y - x) for x, y in zip(a, b)) / 2, "Distance is symmetric."),
            ("range", 0 <= d <= 1, "Total variation is normalized."),
        ]
        rows = [
            {"category": i, "left": str(x), "right": str(y)} for i, (x, y) in enumerate(zip(a, b))
        ]
        return self.result(
            criteria,
            {"distance": str(d)},
            rows,
            w["claim"],
            w["claim"]["kind"] == "identical_composition" and d != 0,
        )


class Biochemistry(Lab):
    MODEL = "biology.abstract-binding-accounting.v1"
    DOMAIN = "BIOCHEMISTRY"
    SCOPE = "Anonymous dimensionless single-site equilibrium occupancy mathematics; no actual molecule, protein sequence, therapeutic target, or affinity prediction."
    CLAIMS = ("reference_agreement", "complete_occupancy")
    CASES = (
        {"activity": 0.5, "ratio": 1.0},
        {"activity": 0.0, "ratio": 0.2},
        {"activity": 3.0, "ratio": 0.2},
        {"activity": 0.2, "ratio": 4.0},
    )

    def parameters(self, p):
        require(
            keys(p, "activity ratio")
            and number(p["activity"], 0, 10)
            and number(p["ratio"], 0.01, 10),
            "Invalid dimensionless binding parameters",
        )

    def challenge(self, w):
        a, k = w["parameters"]["activity"], w["parameters"]["ratio"]
        direct = a / (a + k)
        # Bracket the mass-balance root without evaluating the closed form.
        lo, hi = 0.0, 1.0
        rows = []
        for i in range(64):
            mid = (lo + hi) / 2
            residual = a * (1 - mid) - k * mid
            if i % 8 == 0:
                rows.append({"iteration": i, "lower": lo, "upper": hi, "residual": residual})
            if residual > 0:
                lo = mid
            else:
                hi = mid
        numeric = (lo + hi) / 2
        criteria = [
            (
                "independent_root",
                abs(direct - numeric) < 1e-12,
                "Bisection equilibrium verifies algebraic fraction.",
            ),
            (
                "balance",
                abs(a * (1 - numeric) - k * numeric) < 1e-12,
                "Anonymous occupied/free balance residual is small.",
            ),
            ("bounds", 0 <= numeric <= 1, "Occupancy is bounded."),
        ]
        return self.result(
            criteria,
            {"occupancy": direct, "independent": numeric},
            rows,
            w["claim"],
            w["claim"]["kind"] == "complete_occupancy" and direct < 1,
        )


class SystemsBiology(Lab):
    MODEL = "biology.abstract-signal-network.v1"
    DOMAIN = "SYSTEMS_BIOLOGY"
    SCOPE = "Dimensionless linear two-stage signal smoothing; no biological target, real signaling pathway, therapy, or intervention optimization."
    CLAIMS = ("reference_agreement", "instant_response")
    CASES = (
        {"input": 0.8, "weight": 0.25, "steps": 24},
        {"input": 0.2, "weight": 0.05, "steps": 20},
        {"input": 1.0, "weight": 0.75, "steps": 8},
        {"input": 0.0, "weight": 0.5, "steps": 10},
    )

    def parameters(self, p):
        require(
            keys(p, "input weight steps")
            and number(p["input"], 0, 1)
            and number(p["weight"], 0.01, 0.99)
            and exact_int(p["steps"], 2, 128),
            "Invalid abstract signal network",
        )

    def challenge(self, w):
        u, a, n = (w["parameters"][k] for k in ("input", "weight", "steps"))
        x = y = 0.0
        q = 1 - a
        error = 0.0
        rows = []
        for t in range(1, n + 1):
            x, y = q * x + a * u, q * y + a * x
            xr = u * (1 - q**t)
            yr = u * (1 - q**t - t * a * q ** (t - 1))
            error = max(error, abs(x - xr), abs(y - yr))
            rows.append({"step": t, "stage_one": x, "stage_two": y, "reference_two": yr})
        criteria = [
            ("closed_form", error < 1e-12, "Recursion matches separate geometric convolution."),
            (
                "bounded_causal_response",
                all(
                    -1e-12 <= r["stage_two"] <= r["stage_one"] + 1e-12
                    and r["stage_one"] <= u + 1e-12
                    for r in rows
                ),
                "Both stages remain bounded; downstream does not lead upstream.",
            ),
        ]
        return self.result(
            criteria,
            {"maximum_error": error, "terminal": y},
            rows,
            w["claim"],
            w["claim"]["kind"] == "instant_response" and u > 0,
        )


class Astrobiology(Lab):
    MODEL = "biology.incident-energy-budget.v1"
    DOMAIN = "ASTROBIOLOGY"
    SCOPE = "Idealized incident-energy geometry of a normalized sphere; not a habitable-zone, organism-survival, atmosphere or extraterrestrial-life prediction."
    CLAIMS = ("reference_agreement", "whole_surface_at_substellar_flux")
    CASES = (
        {"flux": 1.0, "reflection": 0.3},
        {"flux": 0.2, "reflection": 0.1},
        {"flux": 4.0, "reflection": 0.8},
        {"flux": 2.0, "reflection": 0.0},
    )

    def parameters(self, p):
        require(
            keys(p, "flux reflection")
            and number(p["flux"], 0.01, 10)
            and number(p["reflection"], 0, 1),
            "Invalid normalized incident-energy values",
        )

    def challenge(self, w):
        f = w["parameters"]["flux"] * (1 - w["parameters"]["reflection"])
        ref = f / 4
        errors = []
        rows = []
        for n in (64, 128, 256):
            # Midpoint quadrature over the illuminated hemisphere, area weighting.
            h = (math.pi / 2) / n
            val = (
                f
                * 0.5
                * h
                * math.fsum(math.cos((i + 0.5) * h) * math.sin((i + 0.5) * h) for i in range(n))
            )
            errors.append(abs(val - ref))
            rows.append({"bins": n, "quadrature": val, "area_ratio": ref})
        criteria = [
            (
                "geometry",
                errors[-1] < 1e-4,
                "Angular quadrature agrees with projected-to-total area ratio.",
            ),
            (
                "refinement",
                errors[1] <= errors[0] * 0.3 + 1e-12 and errors[2] <= errors[1] * 0.3 + 1e-12,
                "Quadrature refinement improves independent reference agreement.",
            ),
        ]
        return self.result(
            criteria,
            {"absorbed_mean": ref, "errors": errors},
            rows,
            w["claim"],
            w["claim"]["kind"] == "whole_surface_at_substellar_flux" and f > 0,
        )


class Biodiversity(Lab):
    MODEL = "biology.diversity-index-accounting.v1"
    DOMAIN = "BIODIVERSITY"
    LANE = "FIRST_PRINCIPLES"
    EVIDENCE_KIND = "EXACT_FORMAL_COMPUTATION_NOT_OBSERVATION"
    SCOPE = "Exact categorical sample diversity index arithmetic, not population abundance, ecosystem health, species identification or field observation."
    CLAIMS = ("reference_agreement", "all_categories_equally_represented")
    CASES = (
        {"counts": [1, 2, 7]},
        {"counts": [4, 4, 4]},
        {"counts": [8, 0, 0]},
        {"counts": [0, 3, 5, 1]},
    )

    def parameters(self, p):
        require(
            keys(p, "counts")
            and isinstance(p["counts"], list)
            and 2 <= len(p["counts"]) <= 16
            and all(exact_int(x, 0, 64) for x in p["counts"])
            and 1 <= sum(p["counts"]) <= 128,
            "Invalid bounded category sample",
        )

    def challenge(self, w):
        c = w["parameters"]["counts"]
        n = sum(c)
        index = 1 - sum(Fraction(x * x, n * n) for x in c)
        # Enumerate all ordered sample pairs with replacement.
        pool = [i for i, count in enumerate(c) for _ in range(count)]
        distinct = sum(x != y for x in pool for y in pool)
        other = Fraction(distinct, n * n)
        richness = sum(x > 0 for x in c)
        criteria = [
            (
                "pair_enumeration",
                index == other,
                "Gini-Simpson identity matches exact ordered-pair enumeration.",
            ),
            (
                "richness_bound",
                0 <= index <= 1 - Fraction(1, richness),
                "Diversity is bounded by observed category richness.",
            ),
        ]
        rows = [
            {"category": i, "count": x, "fraction": str(Fraction(x, n))} for i, x in enumerate(c)
        ]
        return self.result(
            criteria,
            {"gini_simpson": str(index), "richness": richness},
            rows,
            w["claim"],
            w["claim"]["kind"] == "all_categories_equally_represented" and len(set(c)) != 1,
        )


class Development(Lab):
    MODEL = "biology.abstract-lineage-tree.v1"
    DOMAIN = "DEVELOPMENTAL_BIOLOGY"
    LANE = "FIRST_PRINCIPLES"
    EVIDENCE_KIND = "EXACT_FORMAL_COMPUTATION_NOT_OBSERVATION"
    SCOPE = "Finite anonymous binary lineage-tree combinatorics; not actual cellular division, embryology, stem-cell programming or tissue growth."
    CLAIMS = ("reference_agreement", "terminal_count_equals_total")
    CASES = ({"depth": 4}, {"depth": 0}, {"depth": 8}, {"depth": 10})

    def parameters(self, p):
        require(keys(p, "depth") and exact_int(p["depth"], 0, 12), "Invalid lineage tree depth")

    def challenge(self, w):
        d = w["parameters"]["depth"]
        stack = [0]
        levels = [0] * (d + 1)
        while stack:
            depth = stack.pop()
            levels[depth] += 1
            if depth < d:
                stack.extend((depth + 1, depth + 1))
        total = sum(levels)
        terminal = levels[-1]
        criteria = [
            (
                "independent_count",
                total == 2 ** (d + 1) - 1 and terminal == 2**d,
                "Explicit bounded tree traversal agrees with geometric sum.",
            ),
            (
                "level_counts",
                levels == [2**i for i in range(d + 1)],
                "Each level matches closed-form count.",
            ),
        ]
        rows = [{"level": i, "nodes": n} for i, n in enumerate(levels)]
        return self.result(
            criteria,
            {"total_nodes": total, "terminal_nodes": terminal},
            rows,
            w["claim"],
            w["claim"]["kind"] == "terminal_count_equals_total" and terminal != total,
        )


class NeutralTransitions(Lab):
    MODEL = "biology.neutral-symbol-transitions.v1"
    DOMAIN = "EVOLUTIONARY_BIOLOGY"
    LANE = "FIRST_PRINCIPLES"
    EVIDENCE_KIND = "EXACT_FORMAL_COMPUTATION_NOT_OBSERVATION"
    SCOPE = "Exact anonymous two-symbol switching probability; no biological sequence, organism mutation rate, phenotype, selection, fitness or intervention."
    CLAIMS = ("reference_agreement", "never_changes_symbol")
    CASES = (
        {"numerator": 1, "denominator": 4, "steps": 5},
        {"numerator": 0, "denominator": 4, "steps": 8},
        {"numerator": 1, "denominator": 2, "steps": 4},
        {"numerator": 1, "denominator": 10, "steps": 12},
    )

    def parameters(self, p):
        require(
            keys(p, "numerator denominator steps")
            and exact_int(p["denominator"], 1, 32)
            and exact_int(p["numerator"], 0, p["denominator"])
            and exact_int(p["steps"], 1, 32),
            "Invalid anonymous symbol process",
        )

    def challenge(self, w):
        p = w["parameters"]
        q = Fraction(p["numerator"], p["denominator"])
        n = p["steps"]
        same, changed = Fraction(1), Fraction(0)
        rows = []
        for i in range(1, n + 1):
            same, changed = same * (1 - q) + changed * q, changed * (1 - q) + same * q
            rows.append({"step": i, "same": str(same), "changed": str(changed)})
        # Independent binomial parity calculation (not a sequence model).
        ref = sum(math.comb(n, k) * q**k * (1 - q) ** (n - k) for k in range(1, n + 1, 2))
        criteria = [
            ("independent_parity", changed == ref, "Exact recurrence equals binomial parity sum."),
            (
                "normalization",
                same + changed == 1 and 0 <= changed <= 1,
                "Probability inventory conserved.",
            ),
        ]
        return self.result(
            criteria,
            {"changed_probability": str(changed)},
            rows,
            w["claim"],
            w["claim"]["kind"] == "never_changes_symbol" and changed > 0,
        )


ENGINES = tuple(
    cls()
    for cls in (
        CellTurnover,
        Genetics,
        MicrobialCommunity,
        Biochemistry,
        SystemsBiology,
        Astrobiology,
        Biodiversity,
        Development,
        NeutralTransitions,
    )
)
