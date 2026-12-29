"""Controlled signature/state-machine fixtures, NOT human experiments."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
import math
import unittest

from terramind.vault import Vault, IntegrityError, digest
from terramind import worlds, physics_world as p
from terramind.transfer import TransferBook, create_dossier, create_policy, sign_event, replay
from terramind.peer import keygen, policy_check


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.v = Vault(self.root / "vault")
        self.t = datetime.now(timezone.utc) - timedelta(hours=2)
        self.ts = self.t.isoformat()
        w = worlds.definition(
            p.MODEL, p.defaults(), p.protocol(), {"kind": "trajectory_agreement"}, self.ts
        )
        self.report = worlds.challenge(self.v, worlds.create(self.v, w))
        self.book = TransferBook(self.v)
        self.keys = {
            r: self.root / (r + ".key") for r in ("reviewer", "observer", "evidence_reviewer")
        }
        self.entries = [
            {**keygen(k), "role": r, "organization": "fixture-" + r} for r, k in self.keys.items()
        ]
        self.nodes = {x["role"]: x["node_id"] for x in self.entries}
        self.policy = create_policy(self.v, self.entries)
        self.book.trust(self.policy)
        self.d = create_dossier(self.v, self.report, self.policy, created_at=self.ts)
        self.book.register(self.d)

    def stamp(self, minutes):
        return (self.t + timedelta(minutes=minutes)).isoformat()

    def approval(self, purpose="CALIBRATION"):
        return {
            "decision": "APPROVE_DEFINED_TEST",
            "reason": "Controlled test fixture only",
            "operator": self.nodes["observer"],
            "purpose": purpose,
            "test_context": "BENIGN_CONTROLLED_OSCILLATOR",
            "protocol_sha256": digest(b"fixture protocol"),
            "lower": 2.5,
            "upper": 3.5,
            "max_uncertainty": 0.1,
            "expires_at": self.stamp(100),
        }

    def event(self, kind, payload, role, minutes, prior=None):
        if prior is None:
            prior = self.book.status(self.d)["head"]
        return sign_event(
            self.v, self.d, prior, kind, payload, self.keys[role], self.stamp(minutes)
        )

    def measured(self, approval, unc=0.01):
        return {
            "approval": approval,
            "value": 3.0,
            "uncertainty": unc,
            "unit": "s",
            "measured_at": self.stamp(20),
            "record_sha256": digest(b"test fixture only, not real lab evidence"),
            "context": "Controlled software fixture; not a physical measurement.",
            "deviations": [],
            "evidence_class": "HUMAN_ATTESTED_UNVERIFIED",
        }

    def attest(self, measurement, decision="ACCEPT_FOR_PURPOSE"):
        return {
            "measurement": measurement,
            "decision": decision,
            "review_sha256": digest(b"fixture review"),
            "reason": "Controlled software fixture; no institutional authority.",
        }

    def flow(self, purpose="CALIBRATION"):
        a = self.event("REVIEW", self.approval(purpose), "reviewer", 10)
        self.book.append(a)
        m = self.event("MEASURE", self.measured(a), "observer", 30)
        self.book.append(m)
        q = self.event("ATTEST", self.attest(m), "evidence_reviewer", 40)
        self.book.append(q)
        return a, m, q

    def test_signed_feedback_and_original_immutable_then_revocation(self):
        original = self.v.manifest(self.d)
        a, m, q = self.flow()
        self.assertEqual(self.book.status(self.d)["status"], "REVIEWER_ATTESTED_FOR_CALIBRATION")
        f = self.book.feedback(self.d)
        r = self.v.verify(f)
        self.assertEqual(r["endpoint"], "WITHIN")
        self.assertEqual(r["scope"], "REVIEWER_ATTESTED_LIMITED_EVIDENCE_NOT_REAL_WORLD_VALIDATION")
        self.assertAlmostEqual(
            self.v.manifest(r["revision"])["parameters"]["stiffness_n_per_m"],
            (2 * math.pi / 3.0) ** 2,
        )
        self.assertEqual(self.v.manifest(r["revision"])["parent"], original["world"])
        self.assertEqual(self.v.manifest(self.d), original)
        self.assertEqual(replay(self.v, f), f)
        rev = self.event("REVOKE", {"approval": a, "reason": "Fixture withdrawal"}, "reviewer", 50)
        self.book.append(rev)
        self.assertEqual(self.book.status(self.d)["status"], "REVOKED")
        with self.assertRaises(IntegrityError):
            self.book.feedback(self.d)
        self.assertEqual(replay(self.v, f), f)  # historical evidence only

    def test_no_authority_unbound_wrong_role_stale_or_forged(self):
        draft = create_dossier(self.v, self.report, created_at=self.ts)
        self.book.register(draft)
        with self.assertRaises(IntegrityError):
            sign_event(
                self.v,
                draft,
                None,
                "REVIEW",
                self.approval(),
                self.keys["reviewer"],
                self.stamp(10),
            )
        with self.assertRaises(IntegrityError):
            self.event("REVIEW", self.approval(), "observer", 10)
        a = self.event("REVIEW", self.approval(), "reviewer", 10)
        other = self.event("REVIEW", {"decision": "WITHHOLD", "reason": "Fixture"}, "reviewer", 11)
        self.book.append(a)
        with self.assertRaises(IntegrityError):
            self.book.append(other)
        m = self.event("MEASURE", self.measured(a), "observer", 30)
        altered = deepcopy(self.v.manifest(m))
        altered["payload"]["value"] = 999.0
        forged = self.v.publish_manifest(altered)
        with self.assertRaises(ValueError):
            self.book.append(forged)
        with self.assertRaises(ValueError):
            policy_check(self.v.manifest(m))
        policy_check(self.v.manifest(draft))

    def test_validation_only_and_untrust(self):
        self.flow("VALIDATION")
        f = self.v.verify(self.book.feedback(self.d))
        self.assertIsNone(f["revision"])
        self.book.untrust(self.policy)
        self.assertFalse(self.book.status(self.d)["policy_trusted"])
        with self.assertRaises(IntegrityError):
            self.book.feedback(self.d)

    def test_uncertainty_reviewer_separation_and_expiry(self):
        a = self.event("REVIEW", self.approval(), "reviewer", 10)
        self.book.append(a)
        m = self.event("MEASURE", self.measured(a, unc=0.5), "observer", 30)
        self.book.append(m)
        with self.assertRaises(IntegrityError):
            self.event("ATTEST", self.attest(m), "evidence_reviewer", 40)
        with self.assertRaises(IntegrityError):
            self.event("ATTEST", self.attest(m), "reviewer", 40)
        q = self.event("ATTEST", self.attest(m, "INCONCLUSIVE"), "evidence_reviewer", 40)
        self.book.append(q)
        self.assertEqual(self.book.status(self.d)["status"], "REAL_EVIDENCE_INCONCLUSIVE")
        with self.assertRaises(IntegrityError):
            self.book.feedback(self.d)

    def test_policy_not_automatically_trusted(self):
        other_entries = [{**x, "organization": x["organization"] + "-new"} for x in self.entries]
        policy = create_policy(self.v, other_entries)
        d = create_dossier(self.v, self.report, policy, created_at=self.ts)
        with self.assertRaises(IntegrityError):
            self.book.register(d)


if __name__ == "__main__":
    unittest.main()
