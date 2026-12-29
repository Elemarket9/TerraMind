"""EVOLUTION: immutable evidence-gated research model version registry.

No self-modifying executable code, external deployment, or production actions.
A local node independently compares a later retrained ORACLE version against
its incumbent on matched dates, then records promotion/rejection and rollback.
"""

from contextlib import contextmanager
from datetime import date, timedelta
import sqlite3
from .oracle import (
    compatible,
    replay_model,
    origins,
    predict,
    rolling_error_history,
    rolling_radii,
    dynamic_metrics,
    fit_oracle,
)
from .vault import canonical, IntegrityError

ALGORITHM = "evolution.forecast-comparison.v1"
EVENT = "evolution.registry-event.v1"
DAY = timedelta(days=1)
MAX_OUTPUT = 64 * 1024 * 1024


def retrain(vault, incumbent, source, fit_start, fit_end, selection_end, calibration_end):
    m = vault.verify(incumbent)
    if m["schema"] != "terramind.oracle-model.v1":
        raise ValueError("Expected ORACLE incumbent")
    replay_model(vault, incumbent)
    compatible(vault, m, source)
    if date.fromisoformat(calibration_end) <= date.fromisoformat(
        m["parameters"]["calibration_end"]
    ):
        raise ValueError("Candidate must use a later calibration boundary")
    p = m["parameters"]
    return fit_oracle(
        vault,
        source,
        fit_start,
        fit_end,
        selection_end,
        calibration_end,
        p["element"],
        p["horizons"],
        p["alpha"],
        p["regularization"],
        p["minimum"],
    )


def assess(
    vault,
    incumbent,
    candidate,
    source,
    start,
    end,
    minimum=90,
    minimum_coverage=0.7,
    minimum_gain=0.02,
    maximum_score_regression=0.05,
    minimum_interval_coverage=0.8,
):
    if incumbent == candidate or type(minimum) is not int or not 30 <= minimum <= 10000:
        raise ValueError("Distinct model versions and bounded support required")
    if not (
        0.5 <= minimum_coverage <= 1
        and 0 < minimum_gain <= 0.5
        and 0 <= maximum_score_regression <= 0.2
        and 0.5 <= minimum_interval_coverage <= 1
    ):
        raise ValueError("Invalid model-promotion criteria")
    old, new = vault.verify(incumbent), vault.verify(candidate)
    if old["schema"] != "terramind.oracle-model.v1" or new["schema"] != "terramind.oracle-model.v1":
        raise ValueError("Expected two ORACLE models")
    replay_model(vault, incumbent)
    replay_model(vault, candidate)
    if (
        old["series_id"] != new["series_id"]
        or old["unit"] != new["unit"]
        or old["parameters"]["alpha"] != new["parameters"]["alpha"]
        or old["parameters"]["horizons"] != new["parameters"]["horizons"]
    ):
        raise ValueError(
            "Model comparison requires identical measured stream/horizons/nominal coverage"
        )
    a, b = map(date.fromisoformat, (start, end))
    old_cut = date.fromisoformat(old["parameters"]["calibration_end"])
    new_cut = date.fromisoformat(new["parameters"]["calibration_end"])
    if not old_cut < new_cut <= a < b or (b - a).days > 3650:
        raise ValueError(
            "Promotion test requires a strictly later candidate, after both calibration intervals"
        )
    data, _ = compatible(vault, old, source)
    compatible(vault, new, source)
    reports = {}
    out = bytearray()
    alpha = old["parameters"]["alpha"]
    for hs, of in old["models"].items():
        h = int(hs)
        nf = new["models"][hs]
        oh = rolling_error_history(
            data, of, h, date.fromisoformat(old["parameters"]["selection_end"]), b
        )
        nh = rolling_error_history(
            data, nf, h, date.fromisoformat(new["parameters"]["selection_end"]), b
        )
        ys = []
        op = []
        npred = []
        orr = []
        nrr = []
        base = []
        brr = []
        dates = []
        for origin, target, feat, actual in origins(data, a, b, h):
            ro, so = rolling_radii(oh, origin, 365, 180, alpha)
            rn, sn = rolling_radii(nh, origin, 365, 180, alpha)
            if ro is None or rn is None:
                continue
            po, pn = predict(feat, of["ridge"]), predict(feat, nf["ridge"])
            ko, kn = of["selected"], nf["selected"]
            ys.append(actual)
            op.append(po[ko])
            npred.append(pn[kn])
            orr.append(ro[ko])
            nrr.append(rn[kn])
            base.append(po["persistence"])
            brr.append(ro["persistence"])
            dates.append(origin)
            out.extend(
                canonical(
                    {
                        "horizon": h,
                        "origin": origin.isoformat(),
                        "target": target.isoformat(),
                        "actual": actual,
                        "incumbent": po[ko],
                        "candidate": pn[kn],
                        "persistence": po["persistence"],
                        "incumbent_radius": ro[ko],
                        "candidate_radius": rn[kn],
                        "persistence_radius": ro["persistence"],
                        "incumbent_resolved": so,
                        "candidate_resolved": sn,
                    }
                )
            )
            if len(out) > MAX_OUTPUT:
                raise ValueError("Promotion evidence exceeds size bound")
        possible = max(0, (b - a).days - h)
        coverage = len(ys) / possible if possible else 0.0
        report = {
            "incumbent_selected": of["selected"],
            "candidate_selected": nf["selected"],
            "matched": len(ys),
            "possible": possible,
            "origin_coverage": coverage,
            "checks": [],
        }
        if len(ys) < minimum or coverage < minimum_coverage:
            report["checks"].append({"test": "common_support", "pass": None})
            reports[hs] = report
            continue
        report["checks"].append({"test": "common_support", "pass": True})
        om = dynamic_metrics(ys, op, orr, alpha)
        nm = dynamic_metrics(ys, npred, nrr, alpha)
        pm = dynamic_metrics(ys, base, brr, alpha)
        report.update(incumbent=om, candidate=nm, persistence=pm)

        def check(name, passed, value, threshold):
            report["checks"].append(
                {"test": name, "pass": bool(passed), "value": value, "threshold": threshold}
            )

        gain = 1 - nm["mae"] / om["mae"] if om["mae"] > 0 else 0.0
        check("candidate_mae_gain", gain >= minimum_gain, gain, minimum_gain)
        check("beats_persistence", nm["mae"] < pm["mae"], nm["mae"], pm["mae"])
        regression = (
            nm["mean_interval_score"] / om["mean_interval_score"] - 1
            if om["mean_interval_score"] > 0
            else float("inf")
        )
        check(
            "interval_score_regression",
            regression <= maximum_score_regression,
            regression if regression != float("inf") else None,
            maximum_score_regression,
        )
        check(
            "interval_coverage",
            nm["empirical_coverage"] >= minimum_interval_coverage,
            nm["empirical_coverage"],
            minimum_interval_coverage,
        )
        # Independent chronological half checks reduce acceptance of an
        # apparent gain driven by one small cluster of evaluation dates.
        midpoint = a + (b - a) / 2
        for label, indexes in (
            ("earlier_half", [i for i, d in enumerate(dates) if d < midpoint]),
            ("later_half", [i for i, d in enumerate(dates) if d >= midpoint]),
        ):
            if len(indexes) < max(15, minimum // 3):
                report["checks"].append({"test": label + "_support", "pass": None})
                continue
            old_mae = sum(abs(ys[i] - op[i]) for i in indexes) / len(indexes)
            new_mae = sum(abs(ys[i] - npred[i]) for i in indexes) / len(indexes)
            check(
                label + "_no_regression",
                new_mae <= old_mae * (1 + maximum_score_regression),
                new_mae,
                old_mae * (1 + maximum_score_regression),
            )
        reports[hs] = report
    allchecks = [c["pass"] for r in reports.values() for c in r["checks"]]
    verdict = (
        "insufficient_evidence"
        if any(c is None for c in allchecks)
        else "reject"
        if not all(allchecks)
        else "eligible_research_promotion"
    )
    return vault.publish_manifest(
        {
            "schema": "terramind.evolution-assessment.v1",
            "algorithm": ALGORITHM,
            "incumbent": incumbent,
            "candidate": candidate,
            "source": source,
            "series_id": old["series_id"],
            "start": start,
            "end": end,
            "parameters": {
                "minimum": minimum,
                "minimum_coverage": minimum_coverage,
                "minimum_gain": minimum_gain,
                "maximum_score_regression": maximum_score_regression,
                "minimum_interval_coverage": minimum_interval_coverage,
            },
            "reports": reports,
            "verdict": verdict,
            "rows": {"sha256": vault.put(bytes(out)), "count": len(out.splitlines())},
            "interpretation": "Matched retrospectively evaluated, rolling-resolved-error model comparison. Only eligible for local research pointer promotion; not independent prospective certification or production deployment.",
        }
    )


def replay_assessment(vault, address):
    m = vault.verify(address)
    if (
        m["schema"] != "terramind.evolution-assessment.v1"
        or assess(
            vault,
            m["incumbent"],
            m["candidate"],
            m["source"],
            m["start"],
            m["end"],
            **m["parameters"],
        )
        != address
    ):
        raise IntegrityError("EVOLUTION assessment replay mismatch")
    return address


class ResearchRegistry:
    """Local append-only register using SQLite transactional head comparison."""

    def __init__(self, vault):
        self.vault = vault
        self.path = vault.root / "research-models.sqlite3"

    @contextmanager
    def transaction(self):
        self.vault.root.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(self.path), timeout=10, isolation_level=None)
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=FULL")
            con.executescript("""
                CREATE TABLE IF NOT EXISTS events(
                    sequence INTEGER PRIMARY KEY, address TEXT NOT NULL UNIQUE
                );
                CREATE TRIGGER IF NOT EXISTS event_no_update BEFORE UPDATE ON events BEGIN
                    SELECT RAISE(ABORT,'immutable registry event'); END;
                CREATE TRIGGER IF NOT EXISTS event_no_delete BEFORE DELETE ON events BEGIN
                    SELECT RAISE(ABORT,'immutable registry event'); END;
            """)
            con.execute("BEGIN IMMEDIATE")
            try:
                yield con
            except BaseException:
                con.execute("ROLLBACK")
                raise
            else:
                con.execute("COMMIT")
        finally:
            con.close()

    def history(self, con):
        events = []
        previous = None
        prior_active = None
        used = []
        for seq, address in con.execute("SELECT sequence,address FROM events ORDER BY sequence"):
            m = self.vault.verify(address)
            if (
                m["schema"] != "terramind.evolution-event.v1"
                or m["sequence"] != seq
                or seq != len(events) + 1
                or m["previous"] != previous
            ):
                raise IntegrityError("Local research event chain broken")
            if seq == 1:
                if (
                    m["action"] != "initialize"
                    or m["previous_active"] is not None
                    or m.get("assessment") is not None
                ):
                    raise IntegrityError("Invalid registry initialization")
            else:
                if m["previous_active"] != prior_active:
                    raise IntegrityError("Registry active model lineage mismatch")
                if m["action"] in ("promote", "reject"):
                    report = self.vault.verify(m["assessment"])
                    if report["incumbent"] != prior_active or report["candidate"] != m["candidate"]:
                        raise IntegrityError("Registry comparison lineage mismatch")
                    eligible = report["verdict"] == "eligible_research_promotion"
                    if (m["action"] == "promote") != eligible or m["active"] != (
                        report["candidate"] if eligible else prior_active
                    ):
                        raise IntegrityError("Registry decision contradicts evidence")
                    interval = (
                        date.fromisoformat(report["start"]),
                        date.fromisoformat(report["end"]),
                    )
                    if any(interval[0] < end and interval[1] > start for start, end in used):
                        raise IntegrityError("Registry reused evaluation interval")
                    used.append(interval)
                elif m["action"] == "rollback":
                    if (
                        m.get("assessment") is not None
                        or m["active"] == prior_active
                        or not any(e["active"] == m["active"] for e in events)
                    ):
                        raise IntegrityError("Invalid rollback lineage")
                else:
                    raise IntegrityError("Unexpected registry action")
            events.append({"address": address, **m})
            previous = address
            prior_active = m["active"]
        return events

    def append(self, con, events, action, active, assessment=None, candidate=None, reason=None):
        last = events[-1] if events else None
        sequence = len(events) + 1
        event = {
            "schema": "terramind.evolution-event.v1",
            "algorithm": EVENT,
            "sequence": sequence,
            "previous": last["address"] if last else None,
            "previous_active": last["active"] if last else None,
            "active": active,
            "action": action,
            "assessment": assessment,
            "candidate": candidate,
            "reason": reason,
            "scope": "local research model only",
        }
        address = self.vault.publish_manifest(event)
        con.execute("INSERT INTO events(sequence,address) VALUES(?,?)", (sequence, address))
        return {"address": address, **event}

    def initialize(self, model):
        replay_model(self.vault, model)
        with self.transaction() as con:
            events = self.history(con)
            if events:
                raise ValueError("Registry already initialized")
            return self.append(con, events, "initialize", model)

    def apply(self, expected_head, assessment):
        replay_assessment(self.vault, assessment)
        m = self.vault.verify(assessment)
        with self.transaction() as con:
            events = self.history(con)
            if (
                not events
                or events[-1]["address"] != expected_head
                or events[-1]["active"] != m["incumbent"]
            ):
                raise ValueError("Registry head or incumbent changed")
            for e in events:
                if e["assessment"] is not None:
                    old = self.vault.verify(e["assessment"])
                    if m["start"] < old["end"] and m["end"] > old["start"]:
                        raise ValueError("Evaluation interval already spent")
            promote = m["verdict"] == "eligible_research_promotion"
            return self.append(
                con,
                events,
                "promote" if promote else "reject",
                m["candidate"] if promote else m["incumbent"],
                assessment,
                m["candidate"],
            )

    def rollback(self, expected_head, reason):
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 250:
            raise ValueError("Rollback reason required")
        with self.transaction() as con:
            events = self.history(con)
            if not events or events[-1]["address"] != expected_head:
                raise ValueError("Registry head changed")
            current = events[-1]["active"]
            previous = next(
                (e["active"] for e in reversed(events[:-1]) if e["active"] != current), None
            )
            if previous is None:
                raise ValueError("No previous distinct model for rollback")
            replay_model(self.vault, previous)
            return self.append(con, events, "rollback", previous, reason=reason.strip())

    def status(self):
        with self.transaction() as con:
            events = self.history(con)
            return {
                "head": events[-1]["address"] if events else None,
                "active": events[-1]["active"] if events else None,
                "events": events,
            }
