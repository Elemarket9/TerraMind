"""Executable biology mathematics, explicit negative controls, and real-source adapter checks."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
import unittest
from unittest.mock import patch

from terramind import biology_worlds as bio, biodiversity_records as records
from terramind import online_research as online, research_cycle as cycle, worlds
from terramind.peer import policy_check
from terramind.vault import Vault, IntegrityError, canonical

TS = "2026-12-29T12:00:00+00:00"


class BiologyWorldTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.v = Vault(Path(tmp.name))

    def test_all_biology_campaigns_execute_and_replay(self):
        self.assertEqual(len(bio.ENGINES), 9)
        for lab in bio.ENGINES:
            with self.subTest(model=lab.MODEL):
                campaign = worlds.generate(self.v, lab.MODEL, 17, TS)
                summary = worlds.challenge(self.v, campaign)
                result = self.v.verify(summary)
                passed = (
                    "FORMALLY_ESTABLISHED"
                    if lab.LANE == "FIRST_PRINCIPLES"
                    else "SIMULATION_SUPPORTED"
                )
                self.assertEqual(result["counts"], {passed: 4, "CONTRADICTED_IN_SCOPE": 1})
                self.assertEqual(worlds.replay(self.v, summary), summary)
                for ref in result["reports"]:
                    report = self.v.manifest(ref)
                    self.assertEqual(report["evidence_kind"], lab.EVIDENCE_KIND)
                    self.assertEqual(report["scope"], lab.SCOPE)

    def test_unregistered_parameters_and_claims_are_rejected(self):
        for lab in bio.ENGINES:
            with self.subTest(model=lab.MODEL):
                v = next(lab.generate(0, TS))
                v["parameters"]["sequence"] = "not a model input"
                with self.assertRaises(IntegrityError):
                    worlds.create(self.v, v)
                v = next(lab.generate(0, TS))
                v["claim"] = {"kind": "proves_treatment"}
                with self.assertRaises(IntegrityError):
                    worlds.create(self.v, v)

    def test_generator_outputs_do_not_mutate_the_catalogue(self):
        lab = bio.ENGINES[0]
        first = next(lab.generate(0, TS))
        original = deepcopy(first)
        first["parameters"]["occupied"] = 999
        first["protocol"]["steps"] = 1
        self.assertEqual(next(lab.generate(0, TS)), original)

    def test_exact_results_and_zero_controls(self):
        by_domain = {x.DOMAIN: x for x in bio.ENGINES}
        genetics = by_domain["GENETICS"]
        w = worlds.definition(
            genetics.MODEL, {"a": 1, "b": 1}, {}, {"kind": "reference_agreement"}, TS
        )
        self.assertEqual(genetics.challenge(w)[2]["heterozygote_probability"], "1/2")
        micro = by_domain["MICROBIOLOGY"]
        w = worlds.definition(
            micro.MODEL,
            {"left": [1, 2], "right": [2, 4]},
            {},
            {"kind": "identical_composition"},
            TS,
        )
        self.assertEqual(micro.challenge(w)[0], "FORMALLY_ESTABLISHED")
        self.assertEqual(micro.challenge(w)[2]["distance"], "0")
        diversity = by_domain["BIODIVERSITY"]
        w = worlds.definition(
            diversity.MODEL, {"counts": [1, 1]}, {}, {"kind": "reference_agreement"}, TS
        )
        self.assertEqual(diversity.challenge(w)[2]["gini_simpson"], "1/2")

    def test_new_domains_and_legacy_plans(self):
        # Old explicitly frozen scopes and request URLs remain valid.
        old = online.freeze(self.v, ["OCEAN"], ["crossref"], 2, created_at=TS)
        self.assertEqual(
            self.v.verify(old)["jobs"][0]["topic"],
            "ocean mixing water level oceanographic observations",
        )
        c = self.v.verify(cycle.freeze(self.v, created_at=TS))
        plan = self.v.verify(c["online"])
        self.assertEqual(len(plan["domains"]), len(worlds.registry()))
        self.assertEqual(len(plan["jobs"]), 2 * len(worlds.registry()))
        self.assertTrue(set(x.DOMAIN for x in bio.ENGINES) <= set(plan["domains"]))


class BiodiversityRecordTests(unittest.TestCase):
    GOOD = {
        "offset": 0,
        "limit": 0,
        "endOfRecords": False,
        "count": 12345,
        "results": [],
        "facets": [],
    }

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.v = Vault(Path(tmp.name))

    def fetcher(self, job, timeout, limit):
        self.assertEqual(job["url"], records.request_url(2024))
        self.assertEqual(job["provider"], "gbif")
        return canonical(self.GOOD), {"content-type": "application/json"}

    def test_aggregate_provenance_replay_and_forgery(self):
        ref = records.acquire(self.v, 2024, fetcher=self.fetcher)
        result = self.v.verify(ref)
        self.assertEqual(result["record_count"], 12345)
        self.assertEqual(result["year"], 2024)
        self.assertEqual(records.replay(self.v, ref), ref)
        a = self.v.verify(result["source_acquisition"])
        self.assertEqual(a["provider"], "GBIF")
        self.assertEqual(self.v.get(a["sha256"]), canonical(self.GOOD))
        with self.assertRaises(ValueError):
            policy_check(result)
        with self.assertRaises(ValueError):
            policy_check(a)
        result["record_count"] += 1
        with self.assertRaises(IntegrityError):
            self.v.verify(self.v.publish_manifest(result))

    def test_reject_individual_records_and_ambiguous_or_invalid_counts(self):
        for payload in (
            {**self.GOOD, "results": [{"key": 1}]},
            {**self.GOOD, "count": True},
            {**self.GOOD, "count": -1},
            {**self.GOOD, "limit": 1},
        ):
            with self.assertRaises(IntegrityError):
                records.count(canonical(payload))
        with self.assertRaises(IntegrityError):
            records.count(b'{"count":2,"count":3}')
        for suffix in ("&taxonKey=1", "&limit=1", "&country=GH"):
            with self.assertRaises(ValueError):
                records.request_year(records.request_url(2024) + suffix)
        with self.assertRaises(IntegrityError):
            online.fetch(
                {
                    "provider": "gbif",
                    "url": "https://api.gbif.org/v1/occurrence/search?year=2024&limit=10",
                },
                2,
                1024,
            )

    def test_rate_limit_and_private_profile(self):
        def fail(*args):
            raise online.FetchError("http-429", True, 120)

        with self.assertRaises(online.FetchError):
            records.acquire(self.v, 2024, fetcher=fail)
        with self.assertRaisesRegex(ValueError, "cooldown"):
            records.acquire(self.v, 2024, fetcher=lambda *x: self.fail("ignored cooldown"))
        p = subprocess.run(
            [
                sys.executable,
                "-m",
                "terramind.private_node",
                "--vault",
                str(self.v.root),
                "biodiversity-count",
                "2024",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(p.returncode, 1)
        self.assertIn("not enabled", p.stderr)
