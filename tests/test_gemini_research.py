"""Provider contract fixtures are not live Gemini output or scientific evidence."""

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
from urllib.error import HTTPError

from terramind import gemini_research as g
from terramind import gemini_web, question_discovery, question_research, question_weather
from terramind.vault import IntegrityError, Vault, canonical, digest

STATION = "USW00026451"
QUESTION = f"Do daytime highs and nighttime lows move together at {STATION} from 2008 to 2024?"
REFERENCE = "Compare sea level and coastal flooding"


def proposal(**updates):
    out = {
        "route": "WEATHER",
        "left_station": STATION,
        "right_station": STATION,
        "left_field": "TMAX",
        "right_field": "TMIN",
        "start_year": 2008,
        "end_year": 2024,
        "direction": "POSITIVE",
        "hypothesis": "Daily changes in seasonal residuals may have a positive association.",
        "clarification": "",
    }
    return {**out, **updates}


def reference_proposal(route="REFERENCE"):
    return {
        "route": route,
        "left_station": "",
        "right_station": "",
        "left_field": "",
        "right_field": "",
        "start_year": 0,
        "end_year": 0,
        "direction": "UNSPECIFIED",
        "hypothesis": "",
        "clarification": "Retrieve only registered public references.",
    }


def receipt(question, value=None):
    return {
        "requested_model": g.DEFAULT_MODEL,
        "served_model": g.DEFAULT_MODEL,
        "request_sha256": digest(canonical(g.request_body(question))),
        "response_sha256": digest(canonical(value or proposal())),
        "proposal": value or proposal(),
    }


class GeminiContractTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.vault = Vault(Path(d.name))

    def test_real_api_contract_never_places_key_in_url(self):
        body = {
            "modelVersion": g.DEFAULT_MODEL,
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {
                        "parts": [
                            {"thought": True, "text": "discarded"},
                            {"text": json.dumps(proposal())},
                        ]
                    },
                }
            ],
        }
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "fixture-only"}, clear=True),
            patch.object(g, "_http", return_value=io.BytesIO(json.dumps(body).encode())) as http,
        ):
            result = g.call_gemini(QUESTION)
        request, timeout = http.call_args.args
        self.assertEqual(timeout, 45)
        self.assertEqual(request.full_url, g.API + g.DEFAULT_MODEL + ":generateContent")
        self.assertEqual(request.get_header("X-goog-api-key"), "fixture-only")
        self.assertEqual(request.method, "POST")
        self.assertEqual(json.loads(request.data), g.request_body(QUESTION))
        self.assertEqual(result["proposal"], proposal())
        self.assertNotIn("discarded", json.dumps(result))
        self.assertNotIn("fixture-only", json.dumps(result))

    def test_api_failure_sanitizes_errors_and_does_not_retry(self):
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "fixture-only"}, clear=True),
            patch.object(g, "_http", side_effect=HTTPError(g.API, 429, "secret", {}, None)) as http,
        ):
            with self.assertRaisesRegex(g.GeminiError, "^Gemini HTTP 429"):
                g.call_gemini(QUESTION)
            http.assert_called_once()
        with patch.dict(os.environ, {}, clear=True), patch.object(g, "_http") as http:
            with self.assertRaisesRegex(g.GeminiError, "GEMINI_API_KEY"):
                g.call_gemini(QUESTION)
            http.assert_not_called()

    def test_blocked_truncated_or_duplicate_json_not_a_plan(self):
        for raw in (
            b'{"candidates":[{"finishReason":"MAX_TOKENS"}]}',
            b'{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"{\\"route\\":\\"WEATHER\\",\\"route\\":\\"REFERENCE\\"}"}]}}]}',
            b"x" * (g.MAX_RESPONSE + 1),
        ):
            with (
                patch.dict(os.environ, {"GEMINI_API_KEY": "fixture-only"}, clear=True),
                patch.object(g, "_http", return_value=io.BytesIO(raw)),
                self.assertRaises(g.GeminiError),
            ):
                g.call_gemini(QUESTION)

    def test_plan_reuses_native_grammar_and_keeps_question(self):
        def provider(question):
            return receipt(question)

        ref, value = g.plan(self.vault, QUESTION, provider=provider)
        self.assertEqual(g.load_plan(self.vault, ref), value)
        native = question_weather.load_plan(self.vault, value["native_plan"])
        self.assertEqual(
            native["streams"],
            [
                {"station": STATION, "element": "TMAX"},
                {"station": STATION, "element": "TMIN"},
            ],
        )
        self.assertEqual(native["first_year"], 2008)
        self.assertEqual(native["last_year"], 2024)
        self.assertEqual(value["question"], QUESTION)
        # A rewritten native target is rejected even if the forged bytes are hash-correct.
        altered = {**value, "native_question": "Compare SNOW and TMAX"}
        with self.assertRaises(IntegrityError):
            g.load_plan(self.vault, self.vault.put(canonical(altered)))

    def test_model_cannot_invent_dates_fields_stations_or_commands(self):
        for changes in (
            {"left_station": "USW00014733"},
            {"start_year": 2009},
            {"left_field": "FAKE"},
            {"left_field": "TMIN"},
            {"route": "REFERENCE"},
            {"left_field": "TMAX; sh"},
        ):
            with self.subTest(changes=changes), self.assertRaises((IntegrityError, ValueError)):
                g.plan(
                    self.vault,
                    QUESTION,
                    provider=lambda q, changes=changes: receipt(q, proposal(**changes)),
                )

    def test_clarification_never_executes(self):
        ref, value = g.plan(
            self.vault,
            "Do warmer days mean warmer nights?",
            provider=lambda q: receipt(q, reference_proposal("CLARIFY")),
        )
        self.assertIsNone(value["native_plan"])
        with patch.object(question_weather, "run") as run:
            with self.assertRaises(ValueError):
                g.run(self.vault, ref, harvester=Path("not-used"))
            run.assert_not_called()

    def test_reference_limited_to_native_public_routes(self):
        ref, value = g.plan(
            self.vault, REFERENCE, provider=lambda q: receipt(q, reference_proposal())
        )
        self.assertEqual(
            question_research.load_plan(self.vault, value["native_plan"])["question"], REFERENCE
        )
        # No source bytes: native workflow must honestly report insufficient evidence.
        native_report, _ = question_discovery.investigate(self.vault, value["native_plan"])
        report = g._report(self.vault, ref, native_report)
        self.assertEqual(report["verdict"], "REFERENCE_EVIDENCE_ONLY")
        self.assertEqual(report["scientific_discovery"], "NOT_ESTABLISHED")
        self.assertEqual(report["native_summary"]["replayed_source_receipts"], 0)
        self.assertEqual(g.replay(self.vault, self.vault.put(canonical(report))), report)
        with self.assertRaises(IntegrityError):
            g.plan(
                self.vault, "What is aspirin?", provider=lambda q: receipt(q, reference_proposal())
            )

    def test_native_verdict_not_set_by_gemini(self):
        ref, p = g.plan(self.vault, QUESTION, provider=lambda q: receipt(q))
        base = {"plan": p["native_plan"], "state": "OBSERVATIONAL_SCREEN_COMPLETED"}
        for direction, status, expected in (
            (1, "HOLDOUT_SCREEN_SURVIVOR", "PROPOSED_DIRECTION_SURVIVED_HOLDOUT"),
            (-1, "HOLDOUT_SCREEN_SURVIVOR", "PROPOSED_DIRECTION_CONTRADICTED"),
            (None, "INSUFFICIENT_OR_CONSTANT_TRAINING", "INCONCLUSIVE"),
            (1, "NO_TRAINING_CANDIDATE", "NOT_SUPPORTED_BY_REGISTERED_SCREEN"),
        ):
            summary = {"association": [{"status": status, "direction": direction}]}
            with (
                patch.object(question_weather, "replay", return_value=base),
                patch.object(question_weather, "result_summary", return_value=summary),
            ):
                result = g._report(self.vault, ref, "f" * 64)
                self.assertEqual(result["verdict"], expected)
                self.assertEqual(result["scientific_discovery"], "NOT_ESTABLISHED")
        with (
            patch.object(question_weather, "replay", return_value={"plan": "a" * 64}),
            self.assertRaises(IntegrityError),
        ):
            g._report(self.vault, ref, "f" * 64)


class LocalWebTest(unittest.TestCase):
    def test_same_origin_and_confirmation(self):
        with (
            tempfile.TemporaryDirectory() as d,
            gemini_web.server(
                Vault(Path(d)), Path("unused"), port=0, provider=lambda q: receipt(q)
            ) as server,
        ):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                port = server.server_port
                origin = f"http://127.0.0.1:{port}"
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)

                conn.request("GET", "/")
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                self.assertIn("Ask a question.", resp.read().decode())
                self.assertIn("frame-ancestors 'none'", resp.getheader("Content-Security-Policy"))
                conn.request("GET", "/app.js")
                js = conn.getresponse().read().decode()
                token = re.search(r"""sessionToken\s*=\s*["']([A-Za-z0-9_-]+)["']""", js)[1]
                headers = {
                    "Origin": origin,
                    "Content-Type": "application/json",
                    "X-TerraMind-Token": token,
                }

                def post(path, value, hdrs=headers):
                    conn.request("POST", path, json.dumps(value), hdrs)
                    response = conn.getresponse()
                    return response.status, json.loads(response.read())

                self.assertEqual(
                    post(
                        "/api/plan",
                        {"question": QUESTION, "public_question": True},
                        {**headers, "Origin": "https://other.example"},
                    )[0],
                    403,
                )
                self.assertEqual(
                    post("/api/plan", {"question": QUESTION, "public_question": False})[0], 400
                )
                status, result = post("/api/plan", {"question": QUESTION, "public_question": True})
                self.assertEqual(status, 200)
                self.assertEqual(result["plan"]["gemini"]["proposal"], proposal())
                with patch.object(g, "run") as run:
                    self.assertEqual(
                        post("/api/run", {"address": result["plan_sha256"], "confirmed": False})[0],
                        400,
                    )
                    run.assert_not_called()
                conn.close()
            finally:
                server.shutdown()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
