"""Review transport fixtures verify the software contract, not live model inference."""

import http.client
import io
import json
import os
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from terramind import gemini_research as g
from terramind import gemini_review as reviewer
from terramind import gemini_web, question_discovery
from terramind.vault import IntegrityError, Vault, canonical, digest

QUESTION = "Compare sea level and coastal flooding"


def plan_provider(question):
    return {
        "requested_model": g.DEFAULT_MODEL,
        "served_model": g.DEFAULT_MODEL,
        "request_sha256": digest(canonical(g.request_body(question))),
        "response_sha256": "b" * 64,
        "proposal": {
            "route": "REFERENCE",
            "left_station": "",
            "right_station": "",
            "left_field": "",
            "right_field": "",
            "start_year": 0,
            "end_year": 0,
            "direction": "UNSPECIFIED",
            "hypothesis": "",
            "clarification": "Retrieve approved references.",
        },
    }


def review_proposal():
    return {
        "observations": [
            {"evidence_id": "verdict", "comment": "Reference evidence only."},
            {"evidence_id": "discovery", "comment": "No new discovery established."},
            {"evidence_id": "replayed_source_receipts", "comment": "No sources were archived."},
        ],
        "followup": "PRIMARY_SOURCE",
    }


def review_provider(body, result=None):
    return {
        "requested_model": g.DEFAULT_MODEL,
        "served_model": g.DEFAULT_MODEL,
        "request_sha256": digest(canonical(body)),
        "response_sha256": "c" * 64,
        "proposal": result or review_proposal(),
    }


class GeminiReviewTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.vault = Vault(Path(d.name))
        plan, value = g.plan(self.vault, QUESTION, provider=plan_provider)
        # Real native empty-evidence reference replay, no network or fake scientific result.
        native_ref, _ = question_discovery.investigate(self.vault, value["native_plan"])
        self.report = self.vault.put(canonical(g._report(self.vault, plan, native_ref)))

    def test_native_replay_and_review_are_separately_archived(self):
        ref, value = reviewer.review(self.vault, self.report, provider=review_provider)
        self.assertEqual(reviewer.show(self.vault, ref), value)
        facts = value["packet"]["facts"]
        self.assertEqual(facts["replayed_source_receipts"], 0)
        self.assertEqual(facts["verdict"], "REFERENCE_EVIDENCE_ONLY")
        self.assertEqual(facts["discovery"], "NOT_ESTABLISHED")
        self.assertEqual(g.replay(self.vault, self.report)["verdict"], "REFERENCE_EVIDENCE_ONLY")
        self.assertIn("not independently verified", value["scope"])
        self.assertEqual(value["report"], self.report)
        changed = {**value, "packet": {**value["packet"], "question": "Other question"}}
        with self.assertRaises(IntegrityError):
            reviewer.show(self.vault, self.vault.put(canonical(changed)))

    def test_review_transport_uses_distinct_structured_request(self):
        body = {
            "modelVersion": g.DEFAULT_MODEL,
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {
                        "parts": [
                            {"thought": True, "text": "discard this"},
                            {"text": json.dumps(review_proposal())},
                        ]
                    },
                }
            ],
        }
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "fixture-only"}, clear=True),
            patch.object(g, "_http", return_value=io.BytesIO(json.dumps(body).encode())) as http,
        ):
            _, record = reviewer.review(self.vault, self.report)
        request, _ = http.call_args.args
        self.assertEqual(request.get_header("X-goog-api-key"), "fixture-only")
        self.assertEqual(json.loads(request.data), reviewer.request_body(record["packet"]))
        self.assertNotIn("fixture-only", json.dumps(record))
        self.assertNotIn("discard this", json.dumps(record))

    def test_invalid_review_cannot_change_verdict_or_execute_followup(self):
        for result in (
            {**review_proposal(), "followup": "RUN_NOW"},
            {**review_proposal(), "verdict": "DISCOVERY"},
            {**review_proposal(), "observations": [{"evidence_id": "unknown", "comment": "x"}] * 2},
            {**review_proposal(), "observations": review_proposal()["observations"][:1]},
            {
                **review_proposal(),
                "observations": [
                    {"evidence_id": "verdict", "comment": "https://unverified.example"},
                    {"evidence_id": "discovery", "comment": "x"},
                ],
            },
        ):
            with self.subTest(result=result), self.assertRaises(IntegrityError):
                reviewer.review(
                    self.vault,
                    self.report,
                    provider=lambda body, result=result: review_provider(body, result),
                )
        with patch.object(g, "run") as run:
            reviewer.review(self.vault, self.report, provider=review_provider)
            run.assert_not_called()

    def test_unreplayable_report_does_not_call_provider(self):
        with (
            patch.object(g, "_generate") as provider,
            self.assertRaises((IntegrityError, OSError, ValueError)),
        ):
            reviewer.review(self.vault, "d" * 64, provider=provider)
        provider.assert_not_called()

    def test_local_review_requires_explicit_public_evidence_consent(self):
        with gemini_web.server(
            self.vault, Path("unused"), port=0, review_provider=review_provider
        ) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                conn.request("GET", "/app.js")
                js = conn.getresponse().read().decode()
                token = re.search(r"""sessionToken\s*=\s*["']([A-Za-z0-9_-]+)["']""", js)[1]
                headers = {
                    "Origin": f"http://127.0.0.1:{server.server_port}",
                    "Content-Type": "application/json",
                    "X-TerraMind-Token": token,
                }
                for consent, expected in ((False, 400), (True, 200)):
                    conn.request(
                        "POST",
                        "/api/review",
                        json.dumps({"address": self.report, "public_evidence": consent}),
                        headers,
                    )
                    response = conn.getresponse()
                    self.assertEqual(response.status, expected)
                    result = json.loads(response.read())
                    if expected == 200:
                        self.assertEqual(
                            reviewer.show(self.vault, result["review_sha256"]), result["review"]
                        )
            finally:
                conn.close()
                server.shutdown()
                worker.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
