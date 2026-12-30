import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from terramind import disease_profile as d
from terramind import knowledge, peer
from terramind.vault import IntegrityError, Vault, canonical


def wb(items):
    return json.dumps(
        [{"pages": 1, "total": len(items), "lastupdated": "2026-12-16"}, items]
    ).encode()


COUNTRIES = wb(
    [
        {"id": "GHA", "iso2Code": "GH", "region": {"value": "Sub-Saharan Africa"}},
        {"id": "ABC", "iso2Code": "AB", "region": {"value": "East Asia"}},
        {"id": "WLD", "iso2Code": "1W", "region": {"value": "Aggregates"}},
    ]
)


def row(code, year, value, indicator=d.INDICATOR):
    return {
        "indicator": {"id": indicator},
        "countryiso3code": code,
        "date": str(year),
        "value": value,
        "country": {"id": "1W" if code == "" else code[:2]},
    }


ROWS = wb(
    [row("GHA", 2023, 200), row("GHA", 2024, 195.77), row("ABC", 2024, None), row("", 2024, 999)]
)
WHO = b"<html><p>Globally in 2025, there were an estimated 287 million malaria cases and 634 000 malaria deaths in 80 countries.</p><p>Malaria is a life-threatening disease spread to humans by some types of mosquitoes. Rapid diagnostic test. Artemisinin-based combination therapy. Vaccines and drug efficacy.</p></html>"
HISTORY = b"<html><p>Laveran discovered the protozoan cause of malaria in 1880.</p></html>"
ORIGIN = json.dumps(
    {
        "resultList": {
            "result": [
                {
                    "source": "MED",
                    "id": "20864995",
                    "title": "Origin of the human malaria parasite",
                    "pubYear": "2010",
                }
            ]
        }
    }
).encode()
SOURCES = {
    "who_overview": WHO,
    "history": HISTORY,
    "origin_bibliography": ORIGIN,
    "incidence": ROWS,
    "economies": COUNTRIES,
}


class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.v = Vault(Path(self.tmp.name) / "profile")

    def test_burden_distinguishes_aggregate_and_missing(self):
        r = d.incidence(ROWS, COUNTRIES)
        self.assertEqual(r["latest_year"], 2024)
        self.assertEqual(r["usable_economy_year_estimates"], 2)
        self.assertEqual(r["latest_economies_missing"], 1)
        self.assertEqual(r["latest_estimates"], {"GHA": 195.77})
        self.assertEqual(r["latest_median_unweighted"], 195.77)

    def test_duplicate_or_other_indicator_rejected(self):
        for raw in (
            wb([row("GHA", 2024, 1), row("GHA", 2024, 1)]),
            wb([row("GHA", 2024, 1, "wrong")]),
        ):
            with self.assertRaises(IntegrityError):
                d.incidence(raw, COUNTRIES)

    def test_wrong_source_binding_and_tampering(self):
        refs = {k: d.capture(self.v, k, b) for k, b in SOURCES.items()}
        r = d.assess(self.v, refs, None)
        addr = self.v.put(canonical(r))
        self.assertEqual(d.replay(self.v, addr), r)
        self.assertEqual(r["coverage"]["origin"], "PUBLISHED_BIBLIOGRAPHY_LOCATED_NOT_REANALYZED")
        self.assertEqual(r["coverage"]["new_therapy_evidence"], "UNRESOLVED_NO_VALIDATED_EVIDENCE")
        forged = {**r, "coverage": dict(r["coverage"], new_therapy_evidence="PROVED")}
        with self.assertRaises(IntegrityError):
            d.replay(self.v, self.v.put(canonical(forged)))
        with self.assertRaises(IntegrityError):
            d.assess(self.v, {"history": refs["who_overview"]}, None)
        with self.assertRaises(ValueError):
            peer.policy_check(self.v.verify(refs["incidence"]))

    def test_isolated_bad_source_others_replay(self):
        def fetch(k):
            if k == "incidence":
                return b"incorrect"
            return SOURCES[k]

        with patch.object(d.health_question, "ask", return_value={}):
            result = d.run(self.v, "malaria", fetcher=fetch)
        self.assertIn("incidence", result["failed_sources"])
        self.assertEqual(result["profile"]["who"]["global_estimates"]["estimated_cases"], 287000000)
        self.assertEqual(
            result["profile"]["coverage"]["population_burden"], "UNRESOLVED_NO_VALIDATED_EVIDENCE"
        )
        self.assertEqual(d.latest(self.v, "malaria")["receipt"], result["receipt"])

    def test_question_can_recover_durable_profile(self):
        with patch.object(
            d.health_question, "ask", return_value={"status": "PUBLIC_HEALTH_REFERENCE_FOUND"}
        ):
            result = d.run(self.v, "malaria", fetcher=lambda key: SOURCES[key])
            answer = knowledge.ask_with_profile(self.v.root, "malaria and its cure", self.v.root)
        self.assertEqual(answer["disease_profile"]["receipt"], result["receipt"])
        self.assertEqual(
            answer["disease_profile"]["profile"]["coverage"]["new_therapy_evidence"],
            "UNRESOLVED_NO_VALIDATED_EVIDENCE",
        )

    def test_unsupported_topic_uses_generic_reference_not_claim(self):
        with patch.object(
            d.health_question, "ask", return_value={"status": "PUBLIC_HEALTH_REFERENCE_FOUND"}
        ):
            result = d.run(self.v, "asthma")
        self.assertEqual(result["status"], "PROFILE_ADAPTER_NOT_REGISTERED")


if __name__ == "__main__":
    unittest.main()
