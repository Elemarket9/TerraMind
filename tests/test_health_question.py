import json
import tempfile
import unittest
from pathlib import Path
from xml.sax.saxutils import escape

from terramind import health_question as h
from terramind import knowledge
from terramind.vault import IntegrityError, Vault, canonical


def xml(term="malaria", title="Malaria", url="https://medlineplus.gov/malaria.html"):
    return f"""<nlmSearchResult><term>{escape(term)}</term><count>1</count><list><document url="{url}">
    <content name="title">{escape(title)}</content><content name="FullSummary">&lt;p&gt;Malaria is a parasitic disease. It can be treated with medication.&lt;/p&gt;</content>
    <content name="healthTopic"><health-topic><site title="Treatment background" url="https://www.cdc.gov/malaria/treatment/"><information-category>Treatments and Therapies</information-category></site>
    <site title="Untrusted treatment site" url="https://example.invalid/"><information-category>Treatments and Therapies</information-category></site></health-topic></content>
    </document></list></nlmSearchResult>""".encode()


class HealthQuestionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "references"
        self.now = 100000.0
        self.calls = 0

    def fetch(self, spec, timeout):
        self.calls += 1
        return xml(spec["term"], spec["term"].title()), "text/xml"

    def test_unknown_question_triggers_generic_lookup_and_cache(self):
        r = h.ask(self.root, "malaria and it's cure", fetcher=self.fetch, clock=lambda: self.now)
        self.assertEqual(r["status"], "PUBLIC_HEALTH_REFERENCE_FOUND")
        self.assertEqual(self.calls, 1)
        self.assertEqual(
            r["source_matches"][0]["official_resources"][0]["url"],
            "https://www.cdc.gov/malaria/treatment/",
        )
        self.assertEqual(len(r["source_matches"][0]["official_resources"]), 1)
        self.assertEqual(
            h.replay(Vault(self.root), r["reference_receipt"])["spec"]["term"], "malaria"
        )
        self.assertEqual(
            h.ask(self.root, "What is malaria?", fetcher=self.fetch, clock=lambda: self.now), r
        )
        self.assertEqual(self.calls, 1)
        second = h.ask(
            self.root,
            "Tell me about sickle cell disease",
            fetcher=self.fetch,
            clock=lambda: self.now,
        )
        self.assertEqual(second["topic"], "sickle cell disease")
        self.assertEqual(second["status"], "PUBLIC_HEALTH_REFERENCE_FOUND")

    def test_unknown_knowledge_query_has_explicit_gap(self):
        import contextlib

        root = Path(self.tmp.name) / "knowledge"
        with contextlib.closing(knowledge.open_db(root)) as db:
            self.assertEqual(
                knowledge.query(db, Vault(root), "malaria")["status"],
                "UNREGISTERED_COMPETENCY_DISCOVERY_REQUIRED",
            )

    def test_provider_cooldown_and_retry(self):
        def fetch(spec, timeout):
            self.calls += 1
            raise h.FetchError("http-429", True, 5000)

        r = h.ask(self.root, "malaria", fetcher=fetch, clock=lambda: self.now)
        self.assertEqual(r["status"], "REFERENCE_LOOKUP_DEFERRED")
        self.assertEqual(self.calls, 1)
        self.now += 60
        self.assertEqual(
            h.ask(self.root, "sickle cell disease", fetcher=self.fetch, clock=lambda: self.now)[
                "status"
            ],
            "REFERENCE_LOOKUP_DEFERRED",
        )
        self.assertEqual(self.calls, 1)
        self.now += 6000
        self.assertEqual(
            h.ask(self.root, "malaria", fetcher=self.fetch, clock=lambda: self.now)["status"],
            "PUBLIC_HEALTH_REFERENCE_FOUND",
        )

    def test_nonmatching_record_is_not_an_answer(self):
        def fetch(spec, timeout):
            return xml(term=spec["term"], title="Mosquito Bites"), "text/xml"

        r = h.ask(self.root, "malaria", fetcher=fetch, clock=lambda: self.now)
        self.assertEqual(r["status"], "NO_EXACT_HEALTH_TOPIC_MATCH")
        self.assertEqual(r["source_matches"], [])

    def test_unsafe_input_and_xml_rejected(self):
        for q in ("https://evil.example/", "make poison", "malaria 123456789"):
            with self.assertRaises(ValueError):
                h.keywords(q)
        spec = h.spec_for("malaria")
        with self.assertRaises(IntegrityError):
            h.parse(spec, b'<!DOCTYPE root [<!ENTITY bad "text">]><root/>')
        with self.assertRaises(IntegrityError):
            h.parse(spec, xml(term="not malaria"))
        with self.assertRaises(IntegrityError):
            h.parse(spec, xml(url="https://evil.example/"))

    def test_question_survives_busy_reference_worker(self):
        from terramind import research_discovery

        with research_discovery.lock(self.root):
            result = h.ask(self.root, "malaria", fetcher=self.fetch, clock=lambda: self.now)
            self.assertEqual(result["reason"], "local-discovery-busy")
            self.assertEqual(self.calls, 0)
        results = h.retry_pending(self.root, fetcher=self.fetch, clock=lambda: self.now)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["status"], "PUBLIC_HEALTH_REFERENCE_FOUND")
        self.assertEqual(h.retry_pending(self.root, fetcher=self.fetch, clock=lambda: self.now), [])

    def test_forged_reference_receipt_fails_replay(self):
        r = h.ask(self.root, "malaria", fetcher=self.fetch, clock=lambda: self.now)
        v = Vault(self.root)
        doc = json.loads(v.get(r["reference_receipt"]))
        doc["scope"] = "proven cure"
        with self.assertRaises(IntegrityError):
            h.replay(v, v.put(canonical(doc)))


if __name__ == "__main__":
    unittest.main()
