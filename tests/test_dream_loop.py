from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from terramind import dream_loop as loop
from terramind import math_world, research_portfolio, world_evolution, worlds
from terramind.vault import Vault


class DreamLoopTest(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.model = math_world.MODEL

    def seed(self, model=None):
        v = Vault(self.root / "source")
        plan = research_portfolio.freeze(v, [model or self.model], [42])
        progress = list(research_portfolio.advance(v, plan))[-1]
        return v, progress

    def test_import_and_failed_claim_remains_failed_after_revision(self):
        v, p = self.seed()
        imported = loop.bootstrap(self.root / "dream", v.root, p)
        self.assertEqual(imported[self.model], 13)
        self.assertEqual(loop.bootstrap(self.root / "dream", v.root, p), {})
        result = loop.advance_model(self.root / "dream", self.model)
        self.assertEqual(result["action"], "REVISED")
        with loop.state(self.root / "dream", self.model) as (shard, db):
            r = shard.verify(result["source"])
            self.assertIn(r["verdict"], loop.REJECTED)
            outcome = shard.verify(result["outcome"])
            self.assertEqual(shard.verify(outcome["plan"])["source_report"], result["source"])
            self.assertEqual(
                db.execute(
                    "SELECT state FROM revisions WHERE source=?", (result["source"],)
                ).fetchone()[0],
                "COMPLETE",
            )
        self.assertTrue(loop.status(self.root / "dream", [self.model], verify=True)["verified"])
        # Fairness: after feedback, explore a new campaign, not only retries.
        self.assertIn(
            loop.advance_model(self.root / "dream", self.model)["action"],
            ("ASSESSED", "CAMPAIGN_EXHAUSTED"),
        )

    def test_semantic_duplicates_not_counted_as_new_discoveries(self):
        with loop.state(self.root / "dream", self.model) as (v, db):
            a = worlds.generate(v, self.model, 42, "2026-01-01T00:00:00+00:00")
            b = worlds.generate(v, self.model, 42, "2026-01-02T00:00:00+00:00")
            refs = [v.verify(x)["worlds"][0] for x in (a, b)]
            with db:
                self.assertTrue(loop.remember(v, db, worlds.challenge(v, refs[0]), "DREAM"))
                self.assertFalse(loop.remember(v, db, worlds.challenge(v, refs[1]), "DREAM"))
            self.assertEqual(db.execute("SELECT count(*) FROM discoveries").fetchone()[0], 1)

    def test_resume_frozen_revision_after_interrupted_assessment(self):
        v, p = self.seed()
        loop.bootstrap(self.root / "dream", v.root, p)
        with (
            patch.object(world_evolution, "assess", side_effect=OSError("interrupted")),
            self.assertRaises(OSError),
        ):
            loop.advance_model(self.root / "dream", self.model)
        with loop.state(self.root / "dream", self.model) as (v, db):
            row = db.execute("SELECT * FROM revisions WHERE plan IS NOT NULL").fetchone()
            self.assertIsNotNone(row["plan"])
            self.assertEqual(row["state"], "PENDING")
            plan = row["plan"]
        result = loop.advance_model(self.root / "dream", self.model)
        with loop.state(self.root / "dream", self.model) as (v, db):
            self.assertEqual(v.verify(result["outcome"])["plan"], plan)

    def test_invalid_lab_isolated_from_other_models(self):
        with patch.object(loop, "discover", side_effect=ValueError("invalid world")):
            r = loop.advance_model(self.root / "dream", self.model)
            self.assertEqual(r["action"], "BLOCKED_LAB")
        self.assertEqual(
            loop.advance_model(self.root / "dream", self.model)["action"], "BLOCKED_LAB"
        )
        other = "biology.cell-occupancy.v1"
        self.assertEqual(loop.advance_model(self.root / "dream", other)["action"], "ASSESSED")

    def test_contrast_preserves_claim_and_changes_only_a_parameter(self):
        model = "biology.cell-occupancy.v1"
        v, p = self.seed(model)
        loop.bootstrap(self.root / "dream", v.root, p)
        with loop.state(self.root / "dream", model) as (v, db):
            source = db.execute("SELECT source FROM revisions").fetchone()[0]
            r = v.verify(source)
            original = v.verify(r["world"])
            ref = loop.contrast(v, db, source)
            self.assertIsNotNone(ref)
            changed = v.verify(ref)
            self.assertEqual(changed["claim"], original["claim"])
            self.assertEqual(changed["protocol"], original["protocol"])
            self.assertEqual(changed["parent"], r["world"])
            self.assertEqual(
                sum(
                    original["parameters"][k] != changed["parameters"][k]
                    for k in original["parameters"]
                ),
                1,
            )
            self.assertEqual(v.verify(source)["verdict"], r["verdict"])

    def test_fixed_generator_expands_frontier_without_repeating_claims(self):
        model = "biology.cell-occupancy.v1"
        v, p = self.seed(model)
        loop.bootstrap(self.root / "dream", v.root, p)
        first = loop.advance_model(self.root / "dream", model)
        self.assertEqual(first["action"], "REVISED")
        second = loop.advance_model(self.root / "dream", model)
        self.assertEqual(second["action"], "FRONTIER_ASSESSED")
        with loop.state(self.root / "dream", model) as (v, db):
            self.assertEqual(
                db.execute("SELECT count(*) FROM frontier WHERE report IS NOT NULL").fetchone()[0],
                1,
            )
            self.assertGreater(db.execute("SELECT duplicates FROM cursor").fetchone()[0], 0)
            source = v.verify(second["source"])
            tested = v.verify(second["report"])
            w = v.verify(tested["world"])
            self.assertEqual(w["parent"], source["world"])
            self.assertEqual(w["claim"], v.verify(source["world"])["claim"])
        self.assertTrue(loop.status(self.root / "dream", [model], verify=True)["verified"])
