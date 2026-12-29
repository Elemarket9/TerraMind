import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind import ghana_botanical_inventory as inventory
from terramind.vault import Vault, canonical, IntegrityError
from test_botanical_evidence import fixture, openpyxl


def data(key, counts=None, total=10):
    meta = {
        "key": key,
        "type": "OCCURRENCE",
        "doi": "10.15468/test",
        "license": "https://creativecommons.org/licenses/by/4.0/legalcode",
        "contacts": [{"name": "PRIVATE-METADATA-DO-NOT-OUTPUT"}],
    }
    count = {
        "count": total,
        "offset": 0,
        "limit": 0,
        "results": [],
        "facets": [
            {"field": "DATASET_KEY", "counts": [{"name": key, "count": total}]},
            {"field": "SPECIES_KEY", "counts": counts or [{"name": "123456789", "count": 4}]},
        ],
    }
    return json.dumps(meta).encode(), json.dumps(count).encode()


class InventoryTest(unittest.TestCase):
    def test_binding_and_incomplete_count(self):
        key = next(iter(inventory.DATASETS))
        _, r = inventory.collection(key, *data(key))
        self.assertEqual(r["indexed_occurrence_count"], 10)
        self.assertEqual(r["occurrences_not_represented_in_returned_facets"], 6)
        self.assertFalse(r["facet_limit_reached"])

    def test_cross_dataset_and_raw_occurrence_reject(self):
        a, b = list(inventory.DATASETS)[:2]
        meta, count = data(a)
        wrong = json.loads(count)
        wrong["facets"][0]["counts"][0]["name"] = b
        with self.assertRaises(IntegrityError):
            inventory.collection(a, meta, json.dumps(wrong).encode())
        wrong = json.loads(count)
        wrong["results"] = [{"decimalLatitude": 1.0}]
        with self.assertRaises(IntegrityError):
            inventory.collection(a, meta, json.dumps(wrong).encode())

    def test_duplicate_count_and_license_fail_closed(self):
        a = next(iter(inventory.DATASETS))
        for bad in (
            [{"name": "123", "count": 5}, {"name": "123", "count": 5}],
            [{"name": "123", "count": 11}],
            [{"name": "123", "count": True}],
        ):
            with self.assertRaises(IntegrityError):
                inventory.collection(a, *data(a, bad))
        m, c = data(a)
        d = json.loads(m)
        d["license"] = "https://not-a-license.example"
        with self.assertRaises(IntegrityError):
            inventory.collection(a, json.dumps(d).encode(), c)

    def test_truncation_is_not_completeness(self):
        a = next(iter(inventory.DATASETS))
        _, r = inventory.collection(
            a, *data(a, [{"name": str(i + 1), "count": 1} for i in range(1000)], 2000)
        )
        self.assertTrue(r["facet_limit_reached"])
        self.assertEqual(r["occurrences_not_represented_in_returned_facets"], 1000)

    @unittest.skipUnless(openpyxl, "optional workbook support missing")
    def test_replay_aggregate_only_and_accounting(self):
        with TemporaryDirectory() as d:
            inputs = {k: data(k) for k in inventory.DATASETS}
            v = Vault(Path(d))
            ref = inventory.run(v, inputs, fixture())
            report = inventory.verify(v, ref)
            self.assertEqual(report["botanical_measurements"]["totals"]["reference_records"], 60)
            self.assertEqual(report["botanical_measurements"]["totals"]["mineral_cells"], 480)
            self.assertEqual(report["botanical_measurements"]["totals"]["quality_qualified"], 480)
            self.assertEqual(len(report["eagle_eye"]["comparison"]), 3)
            raw = canonical(report)
            self.assertNotIn(b"PRIVATE-METADATA-DO-NOT-OUTPUT", raw)
            self.assertNotIn(b"123456789", raw)
            report["challenger"]["human_therapy_status"] = "APPROVED"
            with self.assertRaises(IntegrityError):
                inventory.verify(v, v.put(canonical(report)))


if __name__ == "__main__":
    unittest.main()
