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

    def test_nasa_v2_exact_host_with_seven_planets_and_replay(self):
        ref = q.freeze(self.vault, "What is the orbital period pattern of TRAPPIST-1?")
        plan = q.load_plan(self.vault, ref)
        self.assertEqual(plan["schema"], q.PLAN_V2)
        nasa = [job for job in plan["jobs"] if job["provider"] == q.NASA]
        self.assertEqual([j["term"] for j in nasa], ["trappist-1"])
        fixture = {
            "pl_name": "TRAPPIST-1 b",
            "hostname": "TRAPPIST-1",
            "pl_refname": '<a href="https://example.invalid/">Fixture author</a>',
            "pl_orbper": 1.0,
            "pl_orbpererr1": 0.1,
            "pl_orbpererr2": -0.2,
            "pl_orbperlim": 0,
            "pl_orbsmax": None,
            "pl_orbsmaxerr1": None,
            "pl_orbsmaxerr2": None,
            "pl_orbsmaxlim": None,
            "st_mass": 0.1,
            "st_masserr1": None,
            "st_masserr2": None,
            "st_masslim": 0,
        }
        rows = [dict(fixture, pl_name="TRAPPIST-1 " + c) for c in "bcdefgh"]

        def fetch(spec, timeout):
            return (
                (canonical(rows), JSON_HEADERS)
                if spec["provider"] == q.NASA
                else fixtures(spec, timeout)
            )

        result = self.run_plan(ref, fetch)
        job = next(j for j in result["jobs"] if j["provider"] == q.NASA)
        self.assertEqual(len(job["records"]), 7)
        self.assertEqual(job["records"][0]["match"], "EXACT_HOST_NAME")
        self.assertEqual(
            job["records"][0]["measurements"]["orbital_period_days"],
            {"value": 1.0, "error_upper": 0.1, "error_lower": -0.2, "limit_flag": 0},
        )
        self.assertEqual(job["records"][0]["reference"], "Fixture author")
        self.assertEqual(q.replay(self.vault, job["receipt"])["schema"], q.RECEIPT_V2)
        entity = next(e for e in result["entities"] if e["candidate"] == "trappist-1")
        self.assertEqual(entity["state"], "EXACT_HOST_NAME_CANDIDATE")
        self.assertIn("not independent raw observations", result["scope"])
        self.assertEqual(result["scientific_verdict"], "INSUFFICIENT_EVIDENCE_FOR_RELATIONSHIP")

    def test_nasa_v1_plan_compatibility_and_query_safety(self):
        question = "What is TRAPPIST-1?"
        previous = q._plan(question, "2026-12-30T00:00:00Z", q.PLAN)
        ref = self.vault.put(canonical(previous))
        self.assertEqual(q.load_plan(self.vault, ref), previous)
        self.assertNotIn(q.NASA, [j["provider"] for j in previous["jobs"]])
        new = q.load_plan(self.vault, q.freeze(self.vault, question))
        self.assertEqual(new["schema"], q.PLAN_V2)
        spec = next(j for j in new["jobs"] if j["provider"] == q.NASA)
        self.assertIn("select+top+65", spec["url"])
        with self.assertRaises(ValueError):
            q.request_spec(q.NASA, "kepler-22' or 1=1")

    def test_nasa_invalid_or_overflow_source_never_no_match(self):
        spec = q.request_spec(q.NASA, "trappist-1")
        for body in (canonical([{}] * 65), canonical([{}]), canonical({"error": "unavailable"})):
            with self.assertRaises(IntegrityError):
                q.parse(spec, body)
        self.assertEqual(q.parse(spec, b"[]"), [])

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

    def test_operator_archive_budget_preserves_checkpoint_without_fake_success(self):
        ref = q.freeze(self.vault, "What is delta?")
        with self.assertRaises(ValueError):
            q.run(self.vault, ref, archive_bytes=0)
        result = q.run(
            self.vault,
            ref,
            limit=1,
            timeout=2,
            fetcher=fixtures,
            clock=lambda: self.now,
            archive_bytes=1,
        )
        first = result["jobs"][0]
        self.assertEqual(first["state"], "PENDING")
        self.assertEqual(first["error"], "archive-resource-failed")
        self.assertIsNone(first["receipt"])
        self.now += 10
        resumed = q.run(
            self.vault,
            ref,
            limit=1,
            timeout=2,
            fetcher=fixtures,
            clock=lambda: self.now,
            archive_bytes=q.MAX_TOTAL_BYTES,
        )
        self.assertEqual(resumed["jobs"][0]["state"], "COMPLETE")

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
