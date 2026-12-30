"""Source-shaped engineering fixtures, not evidence of a symptom relationship."""

import json
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit

from terramind import question_clinical as c, question_discovery as d, question_research as q
from terramind.vault import IntegrityError, Vault, canonical
from test_question_research import fixtures, JSON_HEADERS

QUESTION = "why constipation can cause headache"
PAIR = "constipation | headache"


def pubmed(spec, ids=("123", "456")):
    return {
        "esearchresult": {
            "count": str(len(ids)),
            "retmax": str(len(ids)),
            "retstart": "0",
            "idlist": list(ids),
            "querytranslation": parse_qs(urlsplit(spec["url"]).query)["term"][0],
        }
    }


def article(pmid="123", types=("Journal Article",), headings=("Humans", "Cross-Sectional Studies")):
    return {
        "source": "MED",
        "id": pmid,
        "pmid": pmid,
        "title": "Association of constipation and headache",
        "doi": f"10.1234/{pmid}",
        "pubTypeList": {"pubType": list(types)},
        "meshHeadingList": {"meshHeading": [{"descriptorName": h} for h in headings]},
        "abstractText": "Fixture only: headache and constipation were mentioned with 15.0% and 5.0%, OR 3.0.",
    }


def europe(spec, rows):
    return {
        "hitCount": len(rows),
        "request": {
            "queryString": parse_qs(urlsplit(spec["url"]).query)["query"][0],
            "resultType": "core",
            "pageSize": c.LIMIT,
            "cursorMark": "*",
        },
        "resultList": {"result": rows},
    }


class ClinicalQuestionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Vault(tmp.name)

    def test_question_routes_only_supported_neutral_symptom_relationships(self):
        ref = q.freeze(self.vault, QUESTION)
        plan = q.load_plan(self.vault, ref)
        self.assertEqual(plan["schema"], q.PLAN_V4)
        jobs = plan["jobs"][-2:]
        self.assertEqual([j["provider"] for j in jobs], list(c.PROVIDERS))
        self.assertEqual([j["term"] for j in jobs], [PAIR, PAIR])
        legacy = q._plan(QUESTION, "2026-12-30T00:00:00Z", q.PLAN)
        self.assertEqual(q.load_plan(self.vault, self.vault.put(canonical(legacy))), legacy)
        new = q.load_plan(self.vault, q.freeze(self.vault, "Compare dizziness and fatigue"))
        self.assertEqual(new["schema"], q.PLAN_V4)
        for bad in (
            "Can Lufart cure malaria?",
            "Can constipation cure headache?",
            "Compare constipation and HIV",
        ):
            p = q.load_plan(self.vault, q.freeze(self.vault, bad))
            self.assertNotEqual(p["schema"], q.PLAN_V4)
        for bad in (
            "constipation | pathogen",
            "constipation | headache OR anything",
            "constipation | constipation",
        ):
            with self.assertRaises(ValueError):
                c.request_spec(c.PUBMED, bad)

    def test_source_parser_rejects_mismatched_queries_and_untrusted_counts(self):
        a = c.request_spec(c.PUBMED, PAIR)
        b = c.request_spec(c.EUROPE, PAIR)
        self.assertEqual(q.parse(a, canonical(pubmed(a, ()))), [])
        self.assertEqual(q.parse(b, canonical(europe(b, []))), [])
        bad = pubmed(a)
        bad["esearchresult"]["querytranslation"] = "unrelated"
        with self.assertRaises(IntegrityError):
            q.parse(a, canonical(bad))
        with self.assertRaises(IntegrityError):
            q.parse(a, canonical(pubmed(a, ("123", "123"))))
        bad = europe(b, [article()])
        bad["request"]["queryString"] = "unrelated"
        with self.assertRaises(IntegrityError):
            q.parse(b, canonical(bad))
        with self.assertRaises(IntegrityError):
            q.parse(b, canonical(europe(b, [article(), article()])))
        with self.assertRaises(IntegrityError):
            q.parse(b, canonical(europe(b, [dict(article(), id="999")])))
        with self.assertRaises(IntegrityError):
            q.parse(b, b'{"hitCount":0,"hitCount":1}')

    def test_observational_study_lead_and_exclusion(self):
        spec = c.request_spec(c.EUROPE, PAIR)
        rows = [
            article(),
            article("456", types=("Comment",)),
            article("789", headings=()),
            article("111", headings=("Humans",)),
        ]
        indexed = q.parse(spec, canonical(europe(spec, rows)))
        self.assertEqual(
            [r["eligibility"] for r in indexed],
            [
                "DIRECT_HUMAN_OBSERVATIONAL_LEAD",
                "EXCLUDED_PUBLICATION_TYPE",
                "UNVERIFIED_DIRECT_HUMAN_RELEVANCE",
                "HUMAN_TITLE_MATCH_DESIGN_UNVERIFIED",
            ],
        )
        numeric = indexed[0]["reported_fragments"][0]
        self.assertEqual(numeric["percentages_in_source_order"], ["15.0", "5.0"])
        self.assertEqual(numeric["odds_ratios_in_source_order"], ["3.0"])
        self.assertEqual(numeric["binding"], "ENDPOINT_AND_COMPARATOR_REQUIRE_REVIEW")
        self.assertFalse(indexed[1]["reported_fragments"])
        self.assertNotIn("abstractText", indexed[0])

    def test_full_native_handoff_replays_without_claiming_cause(self):
        ref = q.freeze(self.vault, QUESTION)

        def fetch(spec, timeout):
            if spec["provider"] == c.PUBMED:
                return canonical(pubmed(spec)), JSON_HEADERS
            if spec["provider"] == c.EUROPE:
                return canonical(
                    europe(spec, [article(), article("456", types=("Comment",))])
                ), JSON_HEADERS
            return fixtures(spec, timeout)

        for now in (1000, 1003, 1006):
            status = q.run(self.vault, ref, fetcher=fetch, clock=lambda: now)
        self.assertTrue(status["complete"])
        self.assertEqual(len(status["clinical_search"]["jobs"]), 2)
        report_ref, report = d.investigate(self.vault, ref)
        findings = report["clinical_assessment"]
        self.assertEqual(findings["direct_human_observational_leads"], 1)
        self.assertEqual(findings["same_pmid_index_matches"], 2)
        self.assertEqual(findings["causation"], "NOT_ESTABLISHED")
        self.assertEqual(report["scientific_discovery"], "NOT_ESTABLISHED")
        self.assertEqual(report["reason"], "NO_REGISTERED_CLAIM_TEST")
        (self.vault.root / "question-research.sqlite3").unlink()
        self.assertEqual(d.replay(self.vault, report_ref), report)
        fake = json.loads(self.vault.get(report_ref))
        fake["clinical_assessment"]["causation"] = "PROVEN"
        with self.assertRaises(IntegrityError):
            d.replay(self.vault, self.vault.put(canonical(fake)))

    def test_source_failure_does_not_stop_independent_studies(self):
        ref = q.freeze(self.vault, QUESTION)

        def fetch(spec, timeout):
            if spec["provider"] == c.PUBMED:
                raise q.FetchError("http-429", True, 100)
            if spec["provider"] == c.EUROPE:
                return canonical(europe(spec, [article()])), JSON_HEADERS
            return fixtures(spec, timeout)

        state = q.run(self.vault, ref, fetcher=fetch, clock=lambda: 1000)
        self.assertFalse(state["complete"])
        _, report = d.investigate(self.vault, ref)
        result = report["clinical_assessment"]
        self.assertEqual(result["source_states"][c.PUBMED], "NO_ARCHIVED_RESPONSE")
        self.assertEqual(result["studies"][0]["pubmed_index_identity"], "UNKNOWN_INDEX_UNAVAILABLE")
        self.assertEqual(result["causation"], "NOT_ESTABLISHED")
