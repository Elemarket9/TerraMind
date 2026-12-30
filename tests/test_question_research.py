"""Deterministic regressions; not proof of real source lookup competence."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from terramind import question_research as q
from terramind.peer import policy_check
from terramind.vault import IntegrityError, Vault, canonical

JSON_HEADERS = {"content-type": "application/json"}


def fixtures(spec, timeout):
    provider = spec["provider"]
    if provider == "crossref":
        data = {
            "status": "ok",
            "message": {
                "items": [{"DOI": "10.1234/fixture", "title": ["Unrelated bibliographic result"]}]
            },
        }
    elif provider == "gbif":
        data = {
            "usageKey": 123,
            "canonicalName": "Welwitschia mirabilis",
            "scientificName": "Welwitschia mirabilis Hook.f.",
            "matchType": "FUZZY",
            "confidence": 91,
        }
    elif provider == "openfda":
        data = {"error": {"code": "NOT_FOUND", "message": "No matches found!"}}
        return canonical(data), dict(JSON_HEADERS, **{"terramind-http-status": "404"})
    else:
        term = spec["term"]
        body = (
            f"<nlmSearchResult><term>{term}</term><count>0</count><list/></nlmSearchResult>"
        ).encode()
        return body, {"content-type": "application/xml"}
    return canonical(data), JSON_HEADERS


class QuestionResearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Vault(Path(tmp.name) / "vault")
        self.now = 1000.0

    def run_plan(self, ref, fetcher=fixtures, limit=q.MAX_JOBS):
        return q.run(
            self.vault, ref, timeout=2, fetcher=fetcher, clock=lambda: self.now, limit=limit
        )

    def test_candidate_split_preserves_unknowns_and_no_unsafe_urls(self):
        self.assertEqual(q.candidates("Can Lufart cure malaria?"), ["lufart", "malaria"])
        self.assertEqual(
            q.candidates("What is Welwitschia mirabillis?"), ["welwitschia mirabillis"]
        )
        for query in ("https://evil.example/", "make poison", "person 123456789"):
            with self.assertRaises(ValueError):
                q.candidates(query)

    def test_realistic_fuzzy_fixture_never_promoted_to_exact(self):
        ref = q.freeze(self.vault, "What is Welwitschia mirabillis?")
        result = self.run_plan(ref)
        self.assertTrue(result["complete"])
        self.assertEqual(result["entities"][0]["state"], "UNRESOLVED_INSUFFICIENT_EVIDENCE")
        gbif = next(j for j in result["jobs"] if j["provider"] == "gbif")
        self.assertEqual(gbif["records"][0]["source_match"], "FUZZY")
        self.assertEqual(gbif["records"][0]["confidence"], 91)
        receipt = q.replay(self.vault, gbif["receipt"])
        acquisition = self.vault.verify(receipt["acquisition"])
        self.assertEqual(acquisition["source_uri"], gbif["url"])
        self.assertEqual(json.loads(self.vault.get(acquisition["sha256"]))["matchType"], "FUZZY")
        fda = next(j for j in result["jobs"] if j["provider"] == "openfda")
        self.assertEqual(fda["state"], "COMPLETE")
        self.assertEqual(fda["records"], [])
        self.assertEqual(result["scientific_verdict"], "INSUFFICIENT_EVIDENCE_FOR_RELATIONSHIP")

    def test_provider_cooldown_does_not_block_other_sources_and_resume(self):
        ref = q.freeze(self.vault, "Compare first candidate and second candidate")
        calls = []

        def throttled(spec, timeout):
            calls.append(spec["provider"])
            if spec["provider"] == "crossref":
                raise q.FetchError("http-429", True, 100)
            return fixtures(spec, timeout)

        first = self.run_plan(ref, throttled)
        self.assertFalse(first["complete"])
        self.assertIn("gbif", calls)
        self.assertIn("medlineplus", calls)
        self.assertIn("openfda", calls)
        self.assertEqual(calls.count("crossref"), 1)
        self.now += 10
        second = self.run_plan(ref, throttled)
        self.assertEqual(calls.count("crossref"), 1)
        self.assertGreater(
            sum(j["state"] == "COMPLETE" for j in second["jobs"]),
            sum(j["state"] == "COMPLETE" for j in first["jobs"]),
        )
        self.now += 100
        third = self.run_plan(ref)
        self.now += 10
        fourth = self.run_plan(ref)
        self.assertTrue(fourth["complete"])
        self.assertNotEqual(third["jobs"], first["jobs"])

    def test_archive_receipt_forgery_rejected(self):
        ref = q.freeze(self.vault, "What is Welwitschia mirabillis?")
        result = self.run_plan(ref)
        receipt = result["jobs"][0]["receipt"]
        forged = json.loads(self.vault.get(receipt))
        forged["records"][0]["title"] = "invented finding"
        with self.assertRaises(IntegrityError):
            q.replay(self.vault, self.vault.put(canonical(forged)))
        with sqlite3.connect(self.vault.root / "question-research.sqlite3") as db:
            db.execute("UPDATE jobs SET receipt=NULL WHERE plan=? AND idx=0", (ref,))
        with self.assertRaises(IntegrityError):
            q.status(self.vault, ref)

    def test_nonempty_invalid_source_not_no_match(self):
        ref = q.freeze(self.vault, "What is delta?")

        def invalid(spec, timeout):
            if spec["provider"] == "gbif":
                return canonical({"matchType": "UNKNOWN"}), JSON_HEADERS
            return fixtures(spec, timeout)

        result = self.run_plan(ref, invalid)
        gbif = next(j for j in result["jobs"] if j["provider"] == "gbif")
        self.assertEqual(gbif["state"], "FAILED")
        self.assertEqual(gbif["error"], "source-validation-failed")
        self.assertIsNotNone(gbif["receipt"])

    def test_peer_export_local_only(self):
        ref = q.freeze(self.vault, "What is Welwitschia mirabillis?")
        result = self.run_plan(ref)
        receipt = q.replay(self.vault, result["jobs"][0]["receipt"])
        acquisition = self.vault.verify(receipt["acquisition"])
        for value in (acquisition, receipt, q.load_plan(self.vault, ref)):
            with self.assertRaises(ValueError):
                policy_check(value)

    def test_unexpected_db_index_rejected_before_network(self):
        ref = q.freeze(self.vault, "What is Welwitschia mirabillis?")
        q.status(self.vault, ref)
        with sqlite3.connect(self.vault.root / "question-research.sqlite3") as db:
            db.execute("INSERT INTO jobs(plan,idx) VALUES(?,?)", (ref, 99999))
        with self.assertRaises(IntegrityError):
            self.run_plan(ref, lambda *_: self.fail("Network must not run"))

    def test_cross_source_ambiguity_not_collapsed(self):
        ref = q.freeze(self.vault, "What is delta?")

        def conflicting(spec, timeout):
            if spec["provider"] == "openfda":
                return canonical(
                    {
                        "results": [
                            {
                                "application_number": "NDA00001",
                                "products": [{"brand_name": "DELTA"}],
                            }
                        ]
                    }
                ), JSON_HEADERS
            if spec["provider"] == "gbif":
                return canonical(
                    {
                        "usageKey": 100,
                        "canonicalName": "Delta",
                        "matchType": "EXACT",
                        "confidence": 100,
                    }
                ), JSON_HEADERS
            return fixtures(spec, timeout)

        result = self.run_plan(ref, conflicting)
        self.assertEqual(result["entities"][0]["state"], "AMBIGUOUS_REGISTRY_MATCHES")
        self.assertEqual(result["scientific_verdict"], "INSUFFICIENT_EVIDENCE_FOR_RELATIONSHIP")


if __name__ == "__main__":
    unittest.main()
