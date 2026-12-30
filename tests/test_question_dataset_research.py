"""Engineering regressions for question-directed dataset indexing.

Fixtures are not scientific evidence or a claim of verified measurements.
"""

import json
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit

from terramind import question_discovery as discovery, question_research as q
from terramind.vault import IntegrityError, Vault, canonical
from test_question_research import fixtures, JSON_HEADERS


def dataset(doi="10.1234/fixture", title="Ocean salinity and temperature observations"):
    return {
        "id": doi,
        "type": "dois",
        "attributes": {
            "doi": doi,
            "titles": [{"title": title}],
            "publicationYear": 2025,
            "types": {"resourceTypeGeneral": "Dataset"},
        },
    }


class DatasetQuestionTests(unittest.TestCase):
    QUESTION = "How does ocean salinity affect temperature?"

    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.vault = Vault(workspace.name)

    def test_utc_timestamp_replay_on_python_310(self):
        self.assertEqual(
            q.parse_question_timestamp("2026-12-30T00:00:00Z"),
            q.parse_question_timestamp("2026-12-30T00:00:00+00:00"),
        )
        for bad in (None, "2026-12-30T00:00:00", "2026-12-30T00:00:00ZZ"):
            with self.assertRaises(ValueError):
                q.parse_question_timestamp(bad)

    def test_query_preserves_joint_context_without_changing_old_plans(self):
        old = q._plan(self.QUESTION, "2026-12-30T00:00:00Z", q.PLAN)
        old_ref = self.vault.put(canonical(old))
        self.assertEqual(q.load_plan(self.vault, old_ref), old)
        plan = q.load_plan(self.vault, q.freeze(self.vault, self.QUESTION))
        self.assertEqual(plan["schema"], q.PLAN_V3)
        self.assertEqual(plan["candidates"], ["ocean salinity", "temperature"])
        job = plan["jobs"][-1]
        self.assertEqual(job["provider"], q.DATASET)
        self.assertEqual(job["term"], "ocean salinity temperature")
        self.assertIn(q.request_spec("crossref", job["term"]), plan["jobs"])
        self.assertEqual(
            parse_qs(urlsplit(job["url"]).query)["query"][0],
            'titles.title:("ocean" AND "salinity" AND "temperature") AND types.resourceTypeGeneral:Dataset',
        )
        for term in ("ocean *", "ocean OR disease", "ocean weapon", "ocean https://abc"):
            with self.assertRaises(ValueError):
                q.request_spec(q.DATASET, term)
        self.assertNotEqual(
            q._plan("Can ocean plants cure malaria?", old["created_at"])["schema"], q.PLAN_V3
        )

    def test_replayed_dataset_lead_is_not_a_measurement_or_identity(self):
        ref = q.freeze(self.vault, self.QUESTION)

        def fetch(spec, timeout):
            if spec["provider"] == q.DATASET:
                return canonical({"data": [dataset()]}), JSON_HEADERS
            return fixtures(spec, timeout)

        for stamp in (1000, 1003, 1006):
            result = q.run(self.vault, ref, fetcher=fetch, clock=lambda: stamp)
        self.assertTrue(result["complete"])
        job = result["dataset_search"]["jobs"][0]
        self.assertEqual(job["records"][0]["match"], "TITLE_CONTEXT_MATCH")
        self.assertEqual(
            job["records"][0]["matched_title_terms"], ["ocean", "salinity", "temperature"]
        )
        receipt = q.replay(self.vault, job["receipt"])
        self.assertEqual(receipt["schema"], q.RECEIPT_V3)
        self.assertEqual(result["scientific_verdict"], "INSUFFICIENT_EVIDENCE_FOR_RELATIONSHIP")
        report_ref, report = discovery.investigate(self.vault, ref)
        self.assertEqual(report["dataset_leads"][0]["receipt"], job["receipt"])
        self.assertEqual(report["scientific_discovery"], "NOT_ESTABLISHED")
        self.assertEqual(report["dataset_state"], "UNVERIFIED_METADATA_LEADS")
        self.assertEqual(report["dataset_unique_title_count"], 1)
        self.assertEqual(
            report["contextual_literature_leads"][0]["query"], "ocean salinity temperature"
        )
        (self.vault.root / "question-research.sqlite3").unlink()
        self.assertEqual(discovery.replay(self.vault, report_ref), report)
        forged = json.loads(self.vault.get(job["receipt"]))
        forged["records"][0]["title"] = "Invented data"
        with self.assertRaises(IntegrityError):
            q.replay(self.vault, self.vault.put(canonical(forged)))

    def test_empty_is_no_match_but_malformed_or_non_dataset_is_failure(self):
        spec = q.request_spec(q.DATASET, "ocean salinity")
        self.assertEqual(q.parse(spec, b'{"data": []}'), [])
        partial = q.parse(spec, canonical({"data": [dataset(title="Ocean observations")]}))
        self.assertEqual(partial[0]["match"], "PARTIAL_CONTEXT_LEAD")
        self.assertEqual(partial[0]["missing_title_terms"], ["salinity"])
        marked = q.parse(spec, canonical({"data": [dataset(title="<b>Ocean salinity</b>")]}))
        self.assertEqual(marked[0]["title"], "Ocean salinity")
        compound = q.parse(
            spec, canonical({"data": [dataset(title="Ocean-salinity observations")]})
        )
        self.assertEqual(compound[0]["match"], "TITLE_CONTEXT_MATCH")
        wrong_type = dataset()
        wrong_type["attributes"]["types"]["resourceTypeGeneral"] = "Text"
        for bad in (
            {"data": [], "meta": {"total": 1}},
            {"data": [dataset(), dataset()]},
            {"data": [dict(dataset(), id="10.1234/wrong")]},
            {"data": [{}]},
            {"data": [wrong_type]},
            {"data": [dataset()] * 6},
        ):
            with self.assertRaises(IntegrityError):
                q.parse(spec, canonical(bad))
        with self.assertRaises(IntegrityError):
            q.parse(spec, b'{"data":[],"data":[]}')

    def test_provider_failure_does_not_block_other_sources(self):
        ref = q.freeze(self.vault, self.QUESTION)

        def throttled(spec, timeout):
            if spec["provider"] == q.DATASET:
                raise q.FetchError("http-429", True, 100)
            return fixtures(spec, timeout)

        status = q.run(self.vault, ref, fetcher=throttled, clock=lambda: 1000)
        self.assertFalse(status["complete"])
        self.assertEqual(status["dataset_search"]["jobs"][0]["state"], "PENDING")
        self.assertTrue(
            any(j["state"] == "COMPLETE" for j in status["jobs"] if j["provider"] != q.DATASET)
        )
