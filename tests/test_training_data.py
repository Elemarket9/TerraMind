"""Deterministic unit tests for TerraMind training data exporter (SFT/RLVR) and catalog."""

from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind import live_empirical, training_data, worlds
from terramind.vault import Vault
from tests.test_production_upgrade import _mock_fetcher


class TrainingDataTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.v = Vault(self.root / "vault")

    def test_open_science_catalog_has_required_fields(self):
        self.assertGreaterEqual(len(training_data.OPEN_SCIENCE_CATALOG), 8)
        for item in training_data.OPEN_SCIENCE_CATALOG:
            for key in ("id", "domain", "license", "endpoint", "use_for", "commercial_ok"):
                self.assertIn(key, item)

    def test_export_sft_and_rlvr_from_vault(self):
        # Populate Vault with real math world reports + live empirical stream reports
        camp = worlds.generate(self.v, "math.rational-polynomial-identity.v1", seed=42)
        worlds.challenge(self.v, camp)

        fixed_today = date(2024, 12, 29)
        for stream in live_empirical.STREAMS:
            ds_ref = live_empirical.acquire(
                self.v, stream, timeout=10, fetcher=_mock_fetcher, today=fixed_today
            )
            live_empirical.analyze(self.v, stream, ds_ref)

        sft_out = self.root / "out" / "sft.jsonl"
        rlvr_out = self.root / "out" / "rlvr.jsonl"

        sft_summary = training_data.export_jsonl([self.v], sft_out, fmt="sft")
        rlvr_summary = training_data.export_jsonl([self.v], rlvr_out, fmt="rlvr")

        self.assertGreater(sft_summary["total_records"], 5)
        self.assertEqual(sft_summary["by_category"]["live_empirical"], len(live_empirical.STREAMS))
        self.assertGreater(rlvr_summary["total_records"], 5)
        self.assertEqual(rlvr_summary["by_category"]["live_empirical"], len(live_empirical.STREAMS))

        sft_lines = [json.loads(line) for line in sft_out.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(sft_lines), sft_summary["total_records"])
        self.assertEqual(
            [m["role"] for m in sft_lines[0]["messages"]], ["system", "user", "assistant"]
        )
        self.assertIn("vault_ref", sft_lines[0]["metadata"])

        rlvr_lines = [
            json.loads(line) for line in rlvr_out.read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(len(rlvr_lines), rlvr_summary["total_records"])
        self.assertEqual(rlvr_lines[0]["verifier"], "terramind.vault.replay")
        self.assertIn("expected_verdict", rlvr_lines[0])


if __name__ == "__main__":
    unittest.main()
