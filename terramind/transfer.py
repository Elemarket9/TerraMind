"""Human-governed Virtual-to-Real evidence handoff.

Local operator trust and role-separated Ed25519 attestations authorize records,
not physical experiments, reviewer identity or real-world validity by themselves.
Peer imports never change local ledger state. No external actions are executed.
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from pathlib import Path
from contextlib import contextmanager
import math
import re
import sqlite3

from .vault import canonical, digest
from .invention import require, keys, address, exact_int, timestamp, text, parse_timestamp
from .peer import crypto, load_key, fingerprint
from . import worlds, physics_world as pw, earth_world as ew

POLICY = "terramind.transfer-policy.v1"
DOSSIER = "terramind.transfer-dossier.v1"
EVENT = "terramind.transfer-event.v1"
FEEDBACK = "terramind.transfer-feedback.v1"
SCHEMAS = {POLICY, DOSSIER, EVENT, FEEDBACK}
WARNING = "VIRTUAL-CANDIDATE, NEEDS REAL TEST. DO NOT DEPLOY AT SCALE."
ROLES = ("reviewer", "observer", "evidence_reviewer")
KINDS = ("REVIEW", "MEASURE", "ATTEST", "REVOKE")
PURPOSES = ("CALIBRATION", "VALIDATION")
SIG = re.compile(r"[0-9a-f]{128}")


def time_value(x):
    require(timestamp(x), "Expected timezone-aware timestamp")
    return parse_timestamp(x).astimezone(timezone.utc)


def now():
    return datetime.now(timezone.utc).isoformat()


def num(x):
    return worlds.number(x, -1e9, 1e9)


def public_entry(p):
    return (
        keys(p, "node_id public_key role organization")
        and address(p["node_id"])
        and address(p["public_key"])
        and p["node_id"] == digest(bytes.fromhex(p["public_key"]))
        and p["role"] in ROLES
        and text(p["organization"], 120)
    )


def validate_plan(p):
    require(
        keys(
            p,
            "decision reason operator purpose test_context protocol_sha256 lower upper max_uncertainty expires_at",
        )
        and p["decision"] == "APPROVE_DEFINED_TEST"
        and text(p["reason"], 1000)
        and address(p["operator"])
        and p["purpose"] in PURPOSES
        and p["test_context"]
        in ("BENIGN_CONTROLLED_OSCILLATOR", "BENIGN_CONTROLLED_MODEL_ANALOGUE")
        and address(p["protocol_sha256"])
        and num(p["lower"])
        and num(p["upper"])
        and p["lower"] < p["upper"]
        and worlds.number(p["max_uncertainty"], 0, 1e9)
        and timestamp(p["expires_at"]),
        "Invalid review authorization",
    )


def validate_event(m):
    require(
        keys(m, "schema dossier policy prior kind actor issued_at payload signature")
        and address(m["dossier"])
        and address(m["policy"])
        and address(m["actor"])
        and (m["prior"] is None or address(m["prior"]))
        and m["kind"] in KINDS
        and timestamp(m["issued_at"])
        and isinstance(m["signature"], str)
        and SIG.fullmatch(m["signature"]),
        "Invalid signed transfer event",
    )
    p = m["payload"]
    kind = m["kind"]
    if kind == "REVIEW":
        if isinstance(p, dict) and p.get("decision") == "APPROVE_DEFINED_TEST":
            validate_plan(p)
        else:
            require(
                keys(p, "decision reason")
                and p["decision"] in ("REJECT", "WITHHOLD")
                and text(p["reason"], 1000),
                "Invalid review decision",
            )
    elif kind == "MEASURE":
        require(
            keys(
                p,
                "approval value uncertainty unit measured_at record_sha256 context deviations evidence_class",
            )
            and address(p["approval"])
            and num(p["value"])
            and worlds.number(p["uncertainty"], 0, 1e9)
            and p["unit"] in ("s", "K")
            and timestamp(p["measured_at"])
            and address(p["record_sha256"])
            and text(p["context"], 2000)
            and isinstance(p["deviations"], list)
            and len(p["deviations"]) <= 16
            and all(text(x, 500) for x in p["deviations"])
            and p["evidence_class"] == "HUMAN_ATTESTED_UNVERIFIED",
            "Invalid measurement attestation",
        )
    elif kind == "ATTEST":
        require(
            keys(p, "measurement decision review_sha256 reason")
            and address(p["measurement"])
            and p["decision"] in ("ACCEPT_FOR_PURPOSE", "REJECT", "INCONCLUSIVE")
            and address(p["review_sha256"])
            and text(p["reason"], 1000),
            "Invalid evidence review",
        )
    else:
        require(
            keys(p, "approval reason") and address(p["approval"]) and text(p["reason"], 1000),
            "Invalid withdrawal",
        )


def validate(m):
    k = m.get("schema")
    require(isinstance(k, str) and k in SCHEMAS, "Unknown transfer schema")
    if k == POLICY:
        require(
            keys(m, "schema entries")
            and isinstance(m["entries"], list)
            and 3 <= len(m["entries"]) <= 32
            and all(public_entry(p) for p in m["entries"])
            and len({p["node_id"] for p in m["entries"]}) == len(m["entries"])
            and {p["role"] for p in m["entries"]} == set(ROLES),
            "Invalid local trust policy",
        )
    elif k == DOSSIER:
        require(
            keys(
                m,
                "schema source_report world policy prior created_at target unit predicted numerical_margin status warning risk scope evidence_kind",
            )
            and address(m["source_report"])
            and address(m["world"])
            and (m["policy"] is None or address(m["policy"]))
            and (m["prior"] is None or address(m["prior"]))
            and timestamp(m["created_at"])
            and (m["target"], m["unit"]) in (("period_s", "s"), ("terminal_anomaly_k", "K"))
            and num(m["predicted"])
            and (m["numerical_margin"] is None or worlds.number(m["numerical_margin"], 0, 1e9))
            and m["status"] == "REVIEW_PENDING"
            and m["warning"] == WARNING
            and m["risk"] == "UNKNOWN_UNTIL_COMPETENT_REVIEW"
            and m["evidence_kind"] == "MODEL_GENERATED_NOT_OBSERVATION"
            and text(m["scope"], 1000),
            "Invalid virtual candidate dossier",
        )
    elif k == EVENT:
        validate_event(m)
    else:
        require(
            keys(
                m,
                "schema dossier attestation measurement purpose target unit predicted measured uncertainty residual endpoint revision revision_reason scope",
            )
            and all(address(m[x]) for x in ("dossier", "attestation", "measurement"))
            and m["purpose"] in PURPOSES
            and (m["target"], m["unit"]) in (("period_s", "s"), ("terminal_anomaly_k", "K"))
            and all(num(m[x]) for x in ("predicted", "measured", "residual"))
            and worlds.number(m["uncertainty"], 0, 1e9)
            and m["endpoint"] in ("WITHIN", "OUTSIDE", "INCONCLUSIVE")
            and (m["revision"] is None or address(m["revision"]))
            and text(m["revision_reason"], 1000)
            and m["scope"] == "REVIEWER_ATTESTED_LIMITED_EVIDENCE_NOT_REAL_WORLD_VALIDATION",
            "Invalid feedback",
        )


def manifest_refs(m):
    k = m["schema"]
    if k == POLICY:
        return []
    if k == DOSSIER:
        return [m["source_report"], m["world"]] + [m[x] for x in ("policy", "prior") if m[x]]
    if k == EVENT:
        return [m["dossier"], m["policy"]] + ([m["prior"]] if m["prior"] else [])
    return [m["dossier"], m["attestation"], m["measurement"]] + (
        [m["revision"]] if m["revision"] else []
    )


def dossier_value(vault, report, policy=None, prior=None, created_at=None):
    r = vault.verify(report)
    require(
        r["schema"] == worlds.REPORT
        and r["lane"] == "SIMULATION"
        and r["verdict"] == "SIMULATION_SUPPORTED",
        "Candidate needs a supported simulation report",
    )
    w = vault.manifest(r["world"])
    if w["model"] == pw.MODEL:
        target, unit = "period_s", "s"
        # Period is the model property, not an independent actual measurement.
        # State-error tolerance does not quantify uncertainty in the period.
        margin = None
        scope = "Idealized undamped oscillator period; a qualified reviewer must establish applicable real test and measurement uncertainty."
    elif w["model"] == ew.MODEL:
        target, unit = "terminal_anomaly_k", "K"
        margin = w["protocol"]["state_tolerance"] * max(
            1.0,
            abs(w["parameters"]["initial_anomaly_k"]),
            abs(w["parameters"]["forcing_w_m2"] / w["parameters"]["feedback_w_m2_k"]),
        )
        scope = "Illustrative linear energy-balance anomaly, not a real Earth forecast; only a separately approved model analogue could be evaluated."
    else:
        raise ValueError("No registered real-transfer adapter for this model")
    if policy is not None:
        require(vault.manifest(policy)["schema"] == POLICY, "Invalid trust policy")
    return {
        "schema": DOSSIER,
        "source_report": report,
        "world": r["world"],
        "policy": policy,
        "prior": prior,
        "created_at": created_at or now(),
        "target": target,
        "unit": unit,
        "predicted": r["metrics"][target],
        "numerical_margin": margin,
        "status": "REVIEW_PENDING",
        "warning": WARNING,
        "risk": "UNKNOWN_UNTIL_COMPETENT_REVIEW",
        "scope": scope,
        "evidence_kind": "MODEL_GENERATED_NOT_OBSERVATION",
    }


def create_dossier(vault, report, policy=None, prior=None, created_at=None):
    worlds.replay(vault, report)
    m = dossier_value(vault, report, policy, prior, created_at)
    validate(m)
    verify_links(vault, m)
    return vault.publish_manifest(m)


def create_policy(vault, entries):
    m = {"schema": POLICY, "entries": entries}
    validate(m)
    return vault.publish_manifest(m)


def actor_entry(policy, node):
    matches = [x for x in policy["entries"] if x["node_id"] == node]
    require(len(matches) == 1, "Actor not pinned by the selected trust policy")
    return matches[0]


def signature_bytes(m):
    return b"TerraMind transfer event v1\0" + canonical(
        {k: v for k, v in m.items() if k != "signature"}
    )


def attest_signature(event, entry):
    _, pub, _, invalid = crypto()
    try:
        pub.from_public_bytes(bytes.fromhex(entry["public_key"])).verify(
            bytes.fromhex(event["signature"]), signature_bytes(event)
        )
    except invalid as exc:
        raise ValueError("Invalid transfer event signature") from exc


def chain_state(vault, head_event):
    """Verify the predecessor chain and signed transitions, not external identity."""
    chain = []
    seen = set()
    cur = head_event
    while cur is not None:
        require(len(chain) < 16, "Transfer event chain too long")
        eid = digest(canonical(cur))
        require(eid not in seen, "Transfer event cycle")
        seen.add(eid)
        chain.append((eid, cur))
        cur = vault.manifest(cur["prior"]) if cur["prior"] else None
        if cur is not None:
            require(cur["schema"] == EVENT, "Invalid transfer predecessor")
    chain.reverse()
    require(chain, "Empty event chain")
    d = vault.verify(head_event["dossier"])
    require(
        d["schema"] == DOSSIER and d["policy"] == head_event["policy"], "Dossier policy mismatch"
    )
    policy = vault.manifest(d["policy"])
    state = {"status": "REVIEW_PENDING", "approval": None, "measurement": None, "attestation": None}
    last = time_value(d["created_at"])
    for eid, e in chain:
        require(
            e["dossier"] == head_event["dossier"] and e["policy"] == d["policy"],
            "Event chain dossier mismatch",
        )
        t = time_value(e["issued_at"])
        require(t >= last, "Event times precede predecessor")
        last = t
        entry = actor_entry(policy, e["actor"])
        attest_signature(e, entry)
        p = e["payload"]
        kind = e["kind"]
        if kind == "REVIEW":
            require(
                state["status"] == "REVIEW_PENDING" and entry["role"] == "reviewer",
                "Invalid review transition or role",
            )
            if p["decision"] == "APPROVE_DEFINED_TEST":
                op = actor_entry(policy, p["operator"])
                require(
                    op["role"] == "observer" and p["operator"] != e["actor"],
                    "Observer must have separate pinned role",
                )
                require(
                    d["target"] != "period_s" or p["lower"] > 0,
                    "Period acceptance interval must be positive",
                )
                expected_context = (
                    "BENIGN_CONTROLLED_OSCILLATOR"
                    if d["target"] == "period_s"
                    else "BENIGN_CONTROLLED_MODEL_ANALOGUE"
                )
                require(
                    p["test_context"] == expected_context,
                    "Approved test context not supported by candidate",
                )
                require(
                    t < time_value(p["expires_at"]) <= t + timedelta(days=90),
                    "Invalid limited approval expiry",
                )
                # Transfer to actual Earth or climate manipulation is not supported.
                state.update(
                    status="APPROVED_FOR_DEFINED_TEST",
                    approval=eid,
                    reviewer=e["actor"],
                    plan=p,
                    approval_time=e["issued_at"],
                )
            else:
                state["status"] = (
                    "REVIEW_REJECTED" if p["decision"] == "REJECT" else "WITHHELD_FOR_SAFETY"
                )
        elif kind == "MEASURE":
            require(
                state["status"] == "APPROVED_FOR_DEFINED_TEST"
                and entry["role"] == "observer"
                and state["plan"]["operator"] == e["actor"]
                and p["approval"] == state["approval"],
                "Measurement not within a signed approved test",
            )
            require(
                time_value(state["approval_time"])
                <= time_value(p["measured_at"])
                <= time_value(state["plan"]["expires_at"])
                and time_value(p["measured_at"]) <= t,
                "Measurement time outside approval",
            )
            require(
                p["unit"] == d["unit"] and (d["target"] != "period_s" or p["value"] > 0),
                "Measurement target/unit mismatch",
            )
            state.update(
                status="HUMAN_ATTESTED_RESULT_REVIEW_PENDING",
                measurement=eid,
                observer=e["actor"],
                measurement_data=p,
            )
        elif kind == "ATTEST":
            require(
                state["status"] == "HUMAN_ATTESTED_RESULT_REVIEW_PENDING"
                and entry["role"] == "evidence_reviewer"
                and entry["organization"].casefold()
                != actor_entry(policy, state["observer"])["organization"].casefold()
                and p["measurement"] == state["measurement"],
                "Evidence review needs separate pinned reviewer outside observer organization",
            )
            if p["decision"] == "ACCEPT_FOR_PURPOSE":
                require(
                    state["measurement_data"]["uncertainty"] <= state["plan"]["max_uncertainty"]
                    and not state["measurement_data"]["deviations"],
                    "Measurement uncertainty or deviations require inconclusive/rejected review",
                )
                state.update(
                    status="REVIEWER_ATTESTED_FOR_" + state["plan"]["purpose"], attestation=eid
                )
            else:
                state["status"] = (
                    "REAL_EVIDENCE_REJECTED"
                    if p["decision"] == "REJECT"
                    else "REAL_EVIDENCE_INCONCLUSIVE"
                )
        else:
            require(
                state["approval"] is not None
                and state["status"] != "REVOKED"
                and entry["role"] == "reviewer"
                and e["actor"] == state["reviewer"]
                and p["approval"] == state["approval"],
                "Invalid approval revocation",
            )
            state["status"] = "REVOKED"
    return state


def sign_event(vault, dossier, prior, kind, payload, key, issued_at=None):
    d = vault.verify(dossier)
    require(
        d["schema"] == DOSSIER and d["policy"] is not None,
        "Unbound candidate has no human authority",
    )
    priv = load_key(Path(key))
    node, _ = fingerprint(priv)
    event = {
        "schema": EVENT,
        "dossier": dossier,
        "policy": d["policy"],
        "prior": prior,
        "kind": kind,
        "actor": node,
        "issued_at": issued_at or now(),
        "payload": payload,
    }
    event["signature"] = priv.sign(signature_bytes(event)).hex()
    validate(event)
    chain_state(vault, event)
    return vault.publish_manifest(event)


def feedback_value(vault, attestation, publish_revision=False):
    e = vault.manifest(attestation)
    require(e["schema"] == EVENT and e["kind"] == "ATTEST", "Expected evidence-review attestation")
    state = chain_state(vault, e)
    require(
        state["status"]
        in ("REVIEWER_ATTESTED_FOR_CALIBRATION", "REVIEWER_ATTESTED_FOR_VALIDATION"),
        "Measure only against a reviewer-attested approved test",
    )
    d = vault.manifest(e["dossier"])
    measurement = state["measurement_data"]
    p = state["plan"]
    val, unc = measurement["value"], measurement["uncertainty"]
    endpoint = (
        "WITHIN"
        if p["lower"] <= val - unc and val + unc <= p["upper"]
        else "OUTSIDE"
        if val + unc < p["lower"] or val - unc > p["upper"]
        else "INCONCLUSIVE"
    )
    revision = None
    reason = "Validation-only or unidentifiable observation; no model fitting on this evidence."
    if p["purpose"] == "CALIBRATION" and d["target"] == "period_s":
        w = vault.manifest(d["world"])
        mass = w["parameters"]["mass_kg"]
        # A measured period identifies an effective stiffness only under the
        # assumed fixed-mass ideal oscillator relation; not a material property.
        try:
            k = mass * (2 * math.pi / val) ** 2
            proposal = worlds.definition(
                w["model"],
                {**w["parameters"], "stiffness_n_per_m": k},
                w["protocol"],
                {"kind": "trajectory_agreement"},
                e["issued_at"],
                w["seed"],
                d["world"],
            )
            revision = digest(canonical(proposal))
            if publish_revision:
                require(worlds.create(vault, proposal) == revision, "Revision identity changed")
            reason = "CALIBRATION_ONLY: infer effective stiffness from period with fixed assumed mass. Requires independent validation."
        except (ValueError, ArithmeticError):
            reason = "Measurement implies a revision outside registered model bounds; no revision."
    return {
        "schema": FEEDBACK,
        "dossier": e["dossier"],
        "attestation": attestation,
        "measurement": state["measurement"],
        "purpose": p["purpose"],
        "target": d["target"],
        "unit": d["unit"],
        "predicted": d["predicted"],
        "measured": val,
        "uncertainty": unc,
        "residual": val - d["predicted"],
        "endpoint": endpoint,
        "revision": revision,
        "revision_reason": reason,
        "scope": "REVIEWER_ATTESTED_LIMITED_EVIDENCE_NOT_REAL_WORLD_VALIDATION",
    }


def verify_links(vault, m):
    k = m["schema"]
    if k == POLICY:
        return
    if k == DOSSIER:
        expected = dossier_value(
            vault, m["source_report"], m["policy"], m["prior"], m["created_at"]
        )
        require(m == expected, "Dossier disagrees with frozen source report")
        if m["prior"]:
            prior = vault.manifest(m["prior"])
            require(
                prior["schema"] == DOSSIER
                and prior["source_report"] == m["source_report"]
                and time_value(prior["created_at"]) <= time_value(m["created_at"]),
                "Dossier revision mismatch",
            )
        return
    if k == EVENT:
        chain_state(vault, m)
        return
    # Feedback verification validates historical lineage. Local current approval
    # and revocation state must additionally be checked before using evidence.
    expected = feedback_value(vault, m["attestation"])
    require(m == expected, "Feedback differs from immutable attested measurement")
    if m["revision"]:
        require(
            vault.verify(m["revision"])["schema"] == worlds.WORLD, "Missing calibration revision"
        )


class TransferBook:
    """Local operator trust/current-head index; peer import never modifies it."""

    def __init__(self, vault):
        self.vault = vault
        vault.root.mkdir(parents=True, exist_ok=True)
        self.path = vault.root / "transfer-ledger.sqlite3"
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS trusted(policy TEXT PRIMARY KEY)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS dossiers(id TEXT PRIMARY KEY, head TEXT, status TEXT NOT NULL)"
            )

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            db.execute("PRAGMA busy_timeout=10000")
            db.execute("PRAGMA synchronous=FULL")
            yield db
        except BaseException:
            if db.in_transaction:
                db.rollback()
            raise
        finally:
            db.close()

    def trust(self, policy):
        require(self.vault.verify(policy)["schema"] == POLICY, "Expected local trust policy")
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO trusted VALUES (?)", (policy,))
        return policy

    def untrust(self, policy):
        with self.connect() as db:
            db.execute("DELETE FROM trusted WHERE policy=?", (policy,))

    def register(self, dossier):
        d = self.vault.verify(dossier)
        require(d["schema"] == DOSSIER, "Expected virtual candidate")
        worlds.replay(self.vault, d["source_report"])
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if d["policy"] is not None:
                require(
                    db.execute("SELECT 1 FROM trusted WHERE policy=?", (d["policy"],)).fetchone()
                    is not None,
                    "Policy not explicitly trusted on this node",
                )
            db.execute(
                "INSERT OR IGNORE INTO dossiers VALUES (?,NULL,'REVIEW_PENDING')", (dossier,)
            )
            db.commit()
        return self.status(dossier)

    def status(self, dossier):
        d = self.vault.verify(dossier)
        require(d["schema"] == DOSSIER, "Expected registered transfer dossier")
        with self.connect() as db:
            row = db.execute("SELECT head,status FROM dossiers WHERE id=?", (dossier,)).fetchone()
            trusted = (
                d["policy"] is not None
                and db.execute("SELECT 1 FROM trusted WHERE policy=?", (d["policy"],)).fetchone()
                is not None
            )
        require(row is not None, "Dossier not registered on this node")
        effective = row[1]
        if row[0]:
            event = self.vault.verify(row[0])
            state = chain_state(self.vault, event)
            require(
                event["dossier"] == dossier and state["status"] == row[1],
                "Local transfer index mismatch",
            )
            if effective == "APPROVED_FOR_DEFINED_TEST" and time_value(
                state["plan"]["expires_at"]
            ) < datetime.now(timezone.utc):
                effective = "EXPIRED_APPROVAL"
        return {
            "dossier": dossier,
            "head": row[0],
            "status": effective,
            "record_status": row[1],
            "policy_trusted": trusted,
            "scope": "LOCAL_TRUST_AND_ATTESTATION_ONLY",
        }

    def append(self, address_):
        e = self.vault.verify(address_)
        require(e["schema"] == EVENT, "Expected signed event")
        require(
            time_value(e["issued_at"]) <= datetime.now(timezone.utc) + timedelta(seconds=60),
            "Future signed event",
        )
        state = chain_state(self.vault, e)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT head,status FROM dossiers WHERE id=?", (e["dossier"],)
            ).fetchone()
            require(row is not None, "Dossier not registered on this node")
            require(
                db.execute("SELECT 1 FROM trusted WHERE policy=?", (e["policy"],)).fetchone()
                is not None,
                "Policy not trusted on this node",
            )
            if row[0] == address_:
                db.commit()
                return self.status(e["dossier"])
            require(row[0] == e["prior"], "Stale predecessor; local transfer state has changed")
            db.execute(
                "UPDATE dossiers SET head=?,status=? WHERE id=?",
                (address_, state["status"], e["dossier"]),
            )
            db.commit()
        return self.status(e["dossier"])

    def feedback(self, dossier):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT head,status FROM dossiers WHERE id=?", (dossier,)).fetchone()
            require(
                row
                and row[1]
                in ("REVIEWER_ATTESTED_FOR_CALIBRATION", "REVIEWER_ATTESTED_FOR_VALIDATION"),
                "No current reviewer-attested measurement or approval was withdrawn",
            )
            d = self.vault.manifest(dossier)
            require(
                db.execute("SELECT 1 FROM trusted WHERE policy=?", (d["policy"],)).fetchone()
                is not None,
                "Policy no longer trusted on this node",
            )
            out = feedback_value(self.vault, row[0], publish_revision=True)
            validate(out)
            address_ = self.vault.publish_manifest(out)
            db.commit()
        return address_


def replay(vault, address_):
    m = vault.verify(address_)
    if m["schema"] == DOSSIER:
        worlds.replay(vault, m["source_report"])
    elif m["schema"] == EVENT:
        chain_state(vault, m)
        worlds.replay(vault, vault.manifest(m["dossier"])["source_report"])
    elif m["schema"] == FEEDBACK:
        require(feedback_value(vault, m["attestation"]) == m, "Feedback replay mismatch")
        worlds.replay(vault, vault.manifest(m["dossier"])["source_report"])
    else:
        raise ValueError("Expected candidate or signed transfer evidence")
    return address_
