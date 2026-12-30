from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from terramind import dream_loop as loop
from terramind import knowledge, lab_gate, math_world, worlds
from terramind.research_discovery import FAMILIES
from terramind.vault import IntegrityError, canonical


class LabGateTest(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "dream"
        self.model = math_world.MODEL

    def make(self, v):
        c = worlds.generate(v, self.model, 42, "2026-01-01T00:00:00+00:00")
        w = v.verify(c)["worlds"][0]
        return worlds.challenge(v, w)

    def test_new_candidate_atomically_receipted_and_replayed(self):
        with loop.state(self.root, self.model) as (v, db):
            ref = self.make(v)
            with db:
                self.assertTrue(loop.remember(v, db, ref, "DREAM"))
            self.assertEqual(lab_gate.summary(v, db, rerun=True)["tested"], 1)
            self.assertEqual(lab_gate.summary(v, db)["pending"], 0)
            with db:
                self.assertFalse(loop.remember(v, db, ref, "DREAM"))
            self.assertEqual(lab_gate.summary(v, db)["tested"], 1)

    def test_failed_replay_rolls_back_discovery(self):
        with loop.state(self.root, self.model) as (v, db):
            ref = self.make(v)
            with (
                patch.object(worlds, "replay", side_effect=IntegrityError("invalid replay")),
                self.assertRaises(IntegrityError),
                db,
            ):
                loop.remember(v, db, ref, "DREAM")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM discoveries").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lab_receipts").fetchone()[0], 0)

    def test_backfill_legacy_and_tampered_decision(self):
        with loop.state(self.root, self.model) as (v, db):
            ref = self.make(v)
            r = v.verify(ref)
            fp = loop.fingerprint(v, v.verify(r["world"]))
            with db:
                db.execute(
                    "INSERT INTO discoveries VALUES(?,?,?,?,?)",
                    (fp, r["world"], ref, r["verdict"], "IMPORTED"),
                )
            self.assertEqual(lab_gate.summary(v, db)["pending"], 1)
            self.assertEqual(len(lab_gate.backfill(v, db)), 1)
            self.assertEqual(lab_gate.backfill(v, db), [])
            rec = db.execute("SELECT receipt FROM lab_receipts").fetchone()[0]
            import json

            data = json.loads(v.get(rec))
            data["decision"] = "EMPIRICALLY_PROVEN"
            forged = v.put(canonical(data))
            with db:
                db.execute(
                    "UPDATE lab_receipts SET receipt=?,decision=?", (forged, "EMPIRICALLY_PROVEN")
                )
            with self.assertRaises(IntegrityError):
                lab_gate.summary(v, db)

    def test_evolution_gate_rejection_never_promoted(self):
        with loop.state(self.root, self.model) as (v, db):
            ref = self.make(v)
            with db:
                loop.remember(v, db, ref, "REVISION_GATE_REJECTED", queue=False)
            self.assertEqual(
                lab_gate.summary(v, db)["decisions"], {"REJECTED_BY_EVOLUTION_GATE": 1}
            )

    def test_all_registered_labs_have_reference_topic_not_proof(self):
        for model in worlds.registry():
            self.assertIn(knowledge._topic(model), FAMILIES)
        self.assertEqual(set(FAMILIES), {t for ts in knowledge.DOMAINS.values() for t in ts})
        with loop.state(self.root, self.model) as (v, db), db:
            loop.remember(v, db, self.make(v), "DREAM")
        result = lab_gate.report(self.root, [self.model])
        self.assertEqual(result["total_tested"], 1)
        self.assertEqual(result["labs"][0]["reference_context"], "REFERENCE_RESEARCH_REQUIRED")
        self.assertEqual(result["labs"][0]["observation_source_groups"], 0)

    def test_all_labs_automatically_execute_and_record_first_candidate(self):
        for model in worlds.registry():
            result = loop.advance_model(self.root, model)
            self.assertEqual(result["action"], "ASSESSED", model)
        summary = lab_gate.report(self.root, sorted(worlds.registry()))
        self.assertEqual(summary["total_tested"], len(worlds.registry()))
        self.assertEqual(summary["total_pending"], 0)
