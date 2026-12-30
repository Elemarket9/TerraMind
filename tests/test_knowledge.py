"""Deterministic fixtures verify learning mechanics, not actual discoveries."""

import json
import unittest
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from terramind import knowledge as k
from terramind import math_world, worlds
from terramind import ocean_observations as ocean
from terramind.vault import IntegrityError, Vault, canonical, digest


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Vault(Path(tmp.name) / "source")
        self.local = Vault(Path(tmp.name) / "knowledge")
        self.db = k.open_db(self.local.root)
        self.addCleanup(self.db.close)

    def series(self, changed=False, missing=False, start="20250101", days=3, all_preliminary=False):
        d = datetime.strptime(start, "%Y%m%d")
        end = (d + timedelta(days=days - 1)).strftime("%Y%m%d")
        spec = ocean.request("9414290", start, end)
        data = []
        for i in range(days * 240):
            t = d + timedelta(minutes=6 * i)
            # Train/validation immutable; later changed outcomes are distinct.
            value = (1 if i % 2 else -1) if not changed or i < days * 240 * 4 // 5 else 4
            data.append(
                {
                    "t": t.strftime("%Y-%m-%d %H:%M"),
                    "v": str(value),
                    "s": "0.03",
                    "f": "0,0,0,0",
                    "q": "p" if all_preliminary or missing and i == 100 else "v",
                }
            )
        raw = canonical(
            {"metadata": {"id": "9414290", "name": "Fixture", "lat": "0", "lon": "0"}, "data": data}
        )
        acq = self.src.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": digest(raw)[:32],
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "provider": ocean.PROVIDER,
                "source_uri": spec.url,
                "dataset_version": "fixture",
                "format": "json",
                "rights": "fixture",
                "processing_level": "fixture",
                "started_at": "2026-01-01T00:00:00Z",
                "acquired_at": "2026-01-01T00:00:00Z",
                "content_type": "application/json",
                "etag": "",
                "last_modified": "",
                "expected_sha256": None,
                "byte_size": len(raw),
                "sha256": self.src.put(raw),
            }
        )
        return ocean.decode(self.src, acq)

    def test_zero_knowledge_and_method_links_not_causal(self):
        result = k.coverage(self.db, self.local)
        self.assertEqual(result["receipts"], 0)
        self.assertEqual(
            k.query(self.db, self.local, "hiv_biology")["status"], "UNKNOWN_NO_VALIDATED_EVIDENCE"
        )
        self.assertTrue(
            all(
                r["relationship"] == "shared_research_method_not_causation"
                for r in k.query(self.db, self.local, "solar_activity")["related"]
            )
        )

    def test_learning_persistence_dedup_and_actual_model_fit(self):
        ref = self.series()
        receipt = k.learn(self.db, self.local, self.src, ref)
        self.assertEqual(k.learn(self.db, self.local, self.src, ref), receipt)
        addr = k.train(self.db, self.local, self.src, ref)
        result = json.loads(self.local.get(addr))
        self.assertEqual(result["verdict"], "HOLDOUT_SUPPORTED")
        self.assertEqual(result["chosen"], "ar1")
        self.assertEqual(result["coefficients"], ["0", "-1"])
        self.assertEqual(result["test_mae"]["ar1"], "0")
        self.assertEqual(self.local.get(addr), canonical(k.forecast(self.src, ref)))
        with closing(k.open_db(self.local.root)) as db:
            self.assertEqual(k.train(db, self.local, self.src, ref), addr)
            self.assertEqual(k.coverage(db, self.local)["receipts"], 1)
            self.assertEqual(
                k.coverage(db, self.local)["forecast_models"], {"HOLDOUT_SUPPORTED": 1}
            )
            self.assertEqual(
                k.query(db, self.local, "coastal_water_level")["evidence"][0]["lane"], "OBSERVATION"
            )
        with redirect_stdout(StringIO()) as out:
            k.main(
                [
                    "--vault",
                    str(self.local.root),
                    "verify",
                    "--source-vault",
                    str(self.src.root),
                    addr,
                ]
            )
        self.assertTrue(json.loads(out.getvalue())["verified"])

    def test_holdout_never_trains_and_overlap_rejected(self):
        ref = self.series()
        changed = self.series(changed=True)
        a, b = k.forecast(self.src, ref), k.forecast(self.src, changed)
        self.assertEqual(a["coefficients"], b["coefficients"])
        self.assertEqual(a["validation_mae"], b["validation_mae"])
        self.assertNotEqual(a["test_mae"], b["test_mae"])
        k.train(self.db, self.local, self.src, ref)
        with self.assertRaisesRegex(IntegrityError, "overlaps"):
            k.train(self.db, self.local, self.src, changed)
        self.assertEqual(self.db.execute("SELECT count(*) FROM models").fetchone()[0], 1)
        # A later, disjoint holdout may be evaluated.
        k.train(self.db, self.local, self.src, self.series(start="20250104"))
        self.assertEqual(self.db.execute("SELECT count(*) FROM models").fetchone()[0], 2)

    def test_flagged_sample_does_not_bridge_gap(self):
        ref = self.series(missing=True)
        result = k.forecast(self.src, ref)
        self.assertEqual(result["eligible_pairs"], 717)
        self.assertEqual(result["total_rows"], 720)

    def test_refuted_formal_evidence_does_not_become_observations(self):
        def make_report(right):
            x = ["var", "x"]
            w = worlds.definition(
                math_world.MODEL,
                {"left": x, "right": right},
                math_world.protocol(),
                {"kind": "universal_rational_polynomial_identity"},
                "2026-01-01T00:00:00Z",
            )
            return worlds.challenge(self.src, worlds.create(self.src, w))

        ref = make_report(math_world.add(["var", "x"], math_world.const(1)))
        k.learn(self.db, self.local, self.src, ref)
        data = k.query(self.db, self.local, "formal_math")["evidence"]
        self.assertEqual(data[0]["lane"], "FORMAL")
        self.assertEqual(data[0]["verdict"], "CONTRADICTED_IN_SCOPE")
        self.assertEqual(
            k.coverage(self.db, self.local)["domains"]["biology"]["validated_cell_repair"]["state"],
            "UNKNOWN_NO_VALIDATED_EVIDENCE",
        )

    def test_forged_report_refused(self):
        m = self.src.manifest(self.series())
        rows = [json.loads(line) for line in self.src.get(m["rows"]["sha256"]).splitlines()]
        rows[0]["level_m"] = "99"
        m["rows"]["sha256"] = self.src.put(b"".join(canonical(r) for r in rows))
        forged = self.src.publish_manifest(m)
        with self.assertRaises(IntegrityError):
            k.learn(self.db, self.local, self.src, forged)
        self.assertEqual(k.coverage(self.db, self.local)["receipts"], 0)

    def test_scan_resumes_and_bad_source_does_not_block_valid(self):
        refs = [self.series(start="20250101"), self.series(start="20250104")]
        m = self.src.manifest(refs[0])
        rows = [json.loads(line) for line in self.src.get(m["rows"]["sha256"]).splitlines()]
        rows[0]["level_m"] = "123"
        m["rows"]["sha256"] = self.src.put(b"".join(canonical(r) for r in rows))
        forged = self.src.publish_manifest(m)
        first = k.scan(self.db, self.local, self.src, limit=1)
        self.assertEqual(len(first["outcomes"]), 1)
        second = k.scan(self.db, self.local, self.src, limit=8)
        outcomes = first["outcomes"] + second["outcomes"]
        self.assertEqual({r["source"] for r in outcomes}, {*refs, forged})
        self.assertEqual(k.coverage(self.db, self.local)["receipts"], 2)
        self.assertEqual(k.scan(self.db, self.local, self.src)["outcomes"], [])
        self.assertEqual(
            self.db.execute(
                "SELECT attempts FROM scan_failures WHERE source_ref=?", (forged,)
            ).fetchone()[0],
            1,
        )

    def test_paged_scan_cannot_starve_later_shards(self):
        refs = {self.series(start=f"202501{day:02d}") for day in (1, 4, 7, 10, 13)}
        with patch.object(k, "SCAN_PATH_LIMIT", 2, create=True):
            first = k.scan(self.db, self.local, self.src, limit=8)
            self.assertLessEqual(first["paths_examined"], 2)
            self.assertFalse(first["cycle_complete"])
            with closing(k.open_db(self.local.root)) as reopened:
                outcomes = first["outcomes"]
                for _ in range(8):
                    page = k.scan(reopened, self.local, self.src, limit=8)
                    self.assertLessEqual(page["paths_examined"], 2)
                    outcomes += page["outcomes"]
                    if page["cycle_complete"]:
                        break
                self.assertEqual({r["source"] for r in outcomes}, refs)
                self.assertEqual(k.coverage(reopened, self.local)["receipts"], 5)
                self.assertEqual(len(outcomes), 5)

    def test_existing_receipt_reimport_checks_index_metadata(self):
        ref = self.series()
        k.learn(self.db, self.local, self.src, ref)
        with self.db:
            self.db.execute("UPDATE receipts SET lane='FORMAL'")
        with self.assertRaisesRegex(IntegrityError, "index disagrees"):
            k.learn(self.db, self.local, self.src, ref)

    def test_corrupt_model_index_cannot_allow_overlapping_holdout(self):
        ref = self.series()
        k.train(self.db, self.local, self.src, ref)
        changed = self.series(changed=True)
        with self.db:
            self.db.execute("UPDATE models SET test_start=0,test_end=1")
        with self.assertRaisesRegex(IntegrityError, "index disagrees"):
            k.train(self.db, self.local, self.src, changed)
        self.assertEqual(self.db.execute("SELECT count(*) FROM models").fetchone()[0], 1)

    def test_all_preliminary_is_gap_not_usable_knowledge(self):
        ref = self.series(all_preliminary=True)
        k.learn(self.db, self.local, self.src, ref)
        self.assertEqual(
            k.query(self.db, self.local, "coastal_water_level")["status"],
            "INSUFFICIENT_USABLE_EVIDENCE",
        )
        result = k.coverage(self.db, self.local)
        self.assertIn({"domain": "ocean", "topic": "coastal_water_level"}, result["gaps"])
        self.assertEqual(result["receipts"], 1)

    def test_deeply_malformed_manifest_does_not_stop_other_sources(self):
        valid = self.series()
        bad_bytes = b"[" * 2000 + b"0" + b"]" * 2000
        ref = digest(bad_bytes)
        path = self.src.root / "manifests" / ref[:2] / ref[2:]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(bad_bytes)
        result = k.scan(self.db, self.local, self.src)
        self.assertEqual({r["source"] for r in result["outcomes"]}, {ref, valid})
        self.assertEqual(k.coverage(self.db, self.local)["receipts"], 1)
        bad = next(r for r in result["outcomes"] if r["source"] == ref)
        self.assertEqual(bad["operation"], "inspect")

    def test_index_tampering_detected(self):
        ref = self.series()
        k.learn(self.db, self.local, self.src, ref)
        with self.db:
            self.db.execute("UPDATE receipts SET lane='FORMAL'")
        with self.assertRaises(IntegrityError):
            k.coverage(self.db, self.local)


if __name__ == "__main__":
    unittest.main()
