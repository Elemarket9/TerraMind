"""Source-shaped fixtures validate the online runner, not scientific discoveries."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import sys
import time
import ssl
import sqlite3
from http.client import IncompleteRead
from urllib.error import URLError
from email.message import Message
from unittest.mock import MagicMock
import unittest
from unittest.mock import patch

from terramind import online_research as online
from terramind import ocean_observations
from terramind.peer import policy_check
from terramind.vault import Vault, IntegrityError, canonical

TS = "2026-12-29T12:00:00+00:00"


def provider_payload(job, timeout, limit):
    if job["provider"] == "crossref":
        data = {
            "status": "ok",
            "message": {
                "items": [
                    {
                        "DOI": "10.1234/example",
                        "title": ["Fixture paper"],
                        "issued": {"date-parts": [[2025]]},
                        "type": "journal-article",
                    }
                ]
            },
        }
    elif job["provider"] == "datacite":
        data = {
            "data": [
                {
                    "attributes": {
                        "doi": "10.1234/dataset",
                        "titles": [{"title": "Fixture dataset"}],
                        "publicationYear": 2025,
                        "types": {"resourceTypeGeneral": "Dataset"},
                    }
                }
            ]
        }
    else:
        data = {
            "metadata": {
                "id": "9414290",
                "name": "Fixture station",
                "lat": "37.8",
                "lon": "-122.4",
            },
            "data": [{"t": "2025-01-01 00:00", "v": "0.12", "s": "0.05", "f": "0,0,0,0", "q": "v"}],
        }
    return canonical(data), {"content-type": "application/json"}


class OnlineResearchTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.v = Vault(Path(tmp.name))

    def freeze(self, domains=None, providers=None, ocean=None):
        return online.freeze(
            self.v, domains or ["OCEAN"], providers or ["crossref", "datacite"], 2, ocean, TS
        )

    def test_all_registered_domains_have_bounded_source_plan(self):
        from terramind.worlds import registry

        plan = online.freeze(self.v, created_at=TS)
        m = self.v.verify(plan)
        self.assertEqual(set(m["domains"]), {model.DOMAIN for model in registry().values()})
        self.assertEqual(len(m["jobs"]), 2 * len(m["domains"]))
        self.assertLessEqual(len(m["jobs"]), online.MAX_JOBS)
        fake = deepcopy(m)
        fake["jobs"][0]["url"] = "https://example.org/discovery"
        with self.assertRaises(IntegrityError):
            self.v.publish_manifest(fake)
        with self.assertRaises(IntegrityError):
            online.fetch(fake["jobs"][0], 2, 1024)

    def test_resume_from_plan_and_replay_index_and_observation(self):
        ocean = ocean_observations.selection("9414290", "20250101", "20250101")
        plan = self.freeze(ocean=ocean)
        (first,) = online.advance(self.v, plan, 1, fetcher=provider_payload)
        self.assertEqual(online.status(self.v, plan)["checkpoint"], first)
        # Resume by plan address from the durable checkpoint, not by starting again.
        remaining = list(online.advance(self.v, plan, 3, fetcher=provider_payload))
        self.assertEqual(len(remaining), 2)
        result = online.status(self.v, plan)
        self.assertTrue(result["complete"])
        self.assertEqual(result["progress"], 3)
        self.assertEqual([j["provider"] for j in result["jobs"]], ["crossref", "datacite", "coops"])
        self.assertEqual(result["jobs"][0]["records"][0]["doi"], "10.1234/example")
        self.assertEqual(self.v.verify(result["jobs"][2]["observation"])["counts"]["usable"], 1)
        self.assertEqual(online.replay(self.v, remaining[-1]), remaining[-1])
        self.assertEqual(
            list(
                online.advance(self.v, plan, fetcher=lambda *x: self.fail("Repeated HTTP request"))
            ),
            [remaining[-1]],
        )

    def test_throttle_persists_and_pending_jobs_are_not_consumed(self):
        plan = self.freeze(["OCEAN", "SPACE"], ["crossref"])

        def throttled(*args):
            raise online.FetchError("http-429", True, 120)

        completed = list(online.advance(self.v, plan, limit=2, fetcher=throttled))
        self.assertEqual(online.status(self.v, plan)["progress"], 1)
        self.assertEqual(online.status(self.v, plan)["jobs"][0]["state"], "FAILED")
        self.assertEqual(online.status(self.v, plan)["jobs"][1]["state"], "PENDING")
        self.assertEqual(
            list(
                online.advance(
                    self.v, plan, limit=2, fetcher=lambda *x: self.fail("Ignored cooldown")
                )
            ),
            [completed[-1]],
        )
        self.assertEqual(online.retry_seconds("120"), 120)

    def test_sparse_progress_skips_throttled_provider_and_resumes_legacy(self):
        plan = self.freeze(["OCEAN", "SPACE"], ["crossref", "datacite"])
        calls = []

        def throttled(job, timeout, limit):
            calls.append(job["provider"])
            if job["provider"] == "crossref":
                raise online.FetchError("http-429", True, 120)
            return provider_payload(job, timeout, limit)

        (first,) = online.advance(self.v, plan, limit=1, fetcher=throttled)
        legacy_value = self.v.manifest(first)
        legacy_value["schema"] = online.PROGRESS
        legacy = self.v.publish_manifest(legacy_value)
        self.assertEqual(online.replay(self.v, legacy), legacy)
        database = self.v.root / "online-research.sqlite3"
        with sqlite3.connect(database) as db:
            db.execute("UPDATE progress SET checkpoint=? WHERE plan=?", (legacy, plan))

        with patch.object(online.time, "sleep", return_value=None):
            sparse = list(online.advance(self.v, legacy, limit=2, fetcher=throttled))[-1]
        self.assertEqual(calls, ["crossref", "datacite", "datacite"])
        snapshot = online.status(self.v, sparse)
        self.assertEqual(snapshot["progress"], 3)
        self.assertEqual(
            [j["state"] for j in snapshot["jobs"]],
            ["FAILED", "COMPLETED", "PENDING", "COMPLETED"],
        )
        self.assertEqual(snapshot["jobs"][1]["evidence_kind"], "BIBLIOGRAPHIC_METADATA_ONLY")
        self.assertIsNotNone(snapshot["jobs"][1]["acquisition"])
        self.assertEqual(snapshot["jobs"][2]["evidence_kind"], "NONE")
        self.assertTrue(online.extends(self.v, legacy, sparse))
        self.assertFalse(online.extends(self.v, sparse, legacy))
        self.assertEqual(online.replay(self.v, sparse), sparse)

        # The new schema must not weaken legacy prefix guarantees or accept
        # duplicate job indexes with distinct valid STEP hashes.
        altered = self.v.manifest(sparse)
        altered["schema"] = online.PROGRESS
        with self.assertRaises(IntegrityError):
            online.replay(self.v, self.v.publish_manifest(altered))
        altered = self.v.manifest(sparse)
        changed = self.v.manifest(altered["results"][0])
        changed["attempts"] = 2
        other_step = self.v.publish_manifest(changed)
        altered["results"].insert(1, other_step)
        with self.assertRaises(IntegrityError):
            online.replay(self.v, self.v.publish_manifest(altered))
        altered = self.v.manifest(sparse)
        altered["results"][0] = other_step
        changed_checkpoint = self.v.publish_manifest(altered)
        self.assertEqual(online.replay(self.v, changed_checkpoint), changed_checkpoint)
        with self.assertRaisesRegex(IntegrityError, "Conflicting online checkpoint"):
            list(online.advance(self.v, changed_checkpoint, fetcher=lambda *_: self.fail()))

        with sqlite3.connect(database) as db:
            db.execute("UPDATE cooldown SET until=0")
        (final,) = online.advance(self.v, legacy, limit=1, fetcher=provider_payload)
        self.assertTrue(online.extends(self.v, sparse, final))
        self.assertTrue(online.status(self.v, final)["complete"])
        self.assertEqual(online.replay(self.v, final), final)
        self.assertEqual(online.status(self.v, plan)["checkpoint"], final)
        self.assertEqual(online.status(self.v, sparse), snapshot)

    def test_bounded_retry_success_and_provider_error_archive(self):
        plan = self.freeze(providers=["crossref"])
        calls = []

        def recover(job, timeout, limit):
            calls.append(job)
            if len(calls) == 1:
                raise online.FetchError("http-503", True, 1)
            return provider_payload(job, timeout, limit)

        with patch.object(online.time, "sleep", return_value=None):
            (checkpoint,) = online.advance(self.v, plan, 1, attempts=2, fetcher=recover)
        self.assertEqual(len(calls), 2)
        step = self.v.manifest(self.v.manifest(checkpoint)["results"][0])
        self.assertEqual(step["attempts"], 2)
        self.assertEqual(step["outcome"], "COMPLETED")

    def test_forged_index_and_order_rejected(self):
        plan = self.freeze()
        checkpoint = list(online.advance(self.v, plan, 2, fetcher=provider_payload))[-1]
        ids = self.v.manifest(checkpoint)["results"]
        m = deepcopy(self.v.manifest(ids[0]))
        m["records"][0]["title"] = "Fabricated scientific discovery"
        altered = self.v.publish_manifest(m)
        with self.assertRaises(IntegrityError):
            self.v.verify(altered)
        fake = self.v.manifest(checkpoint)
        fake["results"].reverse()
        with self.assertRaises(IntegrityError):
            online.replay(self.v, self.v.publish_manifest(fake))

    def test_malformed_metadata_preserves_original_bytes(self):
        plan = self.freeze(providers=["crossref"])
        (ref,) = online.advance(
            self.v,
            plan,
            fetcher=lambda *_: (b'{"unexpected":true}', {"content-type": "application/json"}),
        )
        result = self.v.verify(self.v.manifest(ref)["results"][0])
        self.assertEqual(result["outcome"], "FAILED")
        self.assertEqual(result["error"], "response-validation-failed")
        self.assertEqual(
            self.v.get(self.v.verify(result["acquisition"])["sha256"]), b'{"unexpected":true}'
        )

    def test_transport_rejects_oversize_redirect_and_tls_failure(self):
        job = self.v.manifest(self.freeze(providers=["crossref"]))["jobs"][0]
        opener = MagicMock()
        response = opener.open.return_value.__enter__.return_value
        response.status = 200
        response.geturl.return_value = job["url"]
        response.headers = Message()
        response.headers["Content-Type"] = "application/json"
        with patch.object(online, "build_opener", return_value=opener):
            response.read1.return_value = b"x" * 1025
            with self.assertRaisesRegex(online.FetchError, "response-size-limit"):
                online.fetch(job, 2, 1024)
            response.geturl.return_value = "https://outside.example/"
            with self.assertRaisesRegex(online.FetchError, "unexpected-response"):
                online.fetch(job, 2, 1024)
            response.geturl.return_value = job["url"]
            response.read1.side_effect = IncompleteRead(b"partial")
            with self.assertRaisesRegex(online.FetchError, "network-error"):
                online.fetch(job, 2, 1024)
            opener.open.side_effect = URLError(ssl.SSLCertVerificationError("bad certificate"))
            with self.assertRaises(online.FetchError) as caught:
                online.fetch(job, 2, 1024)
            self.assertFalse(caught.exception.retryable)

    def test_ambiguous_metadata_is_rejected(self):
        with self.assertRaises(IntegrityError):
            online.metadata_records("crossref", b'{"status":"ok","status":"error"}', 2)

    def test_private_profile_blocks_live_requests_and_raw_export(self):
        plan = self.freeze(providers=["crossref"])
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "terramind.private_node",
                "--vault",
                str(self.v.root),
                "online-run",
                plan,
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("not enabled for private offline research", result.stderr)
        (ref,) = online.advance(self.v, plan, fetcher=provider_payload)
        step = self.v.manifest(self.v.manifest(ref)["results"][0])
        with self.assertRaises(ValueError):
            policy_check(self.v.manifest(ref))
        with self.assertRaises(ValueError):
            policy_check(self.v.manifest(step["acquisition"]))
