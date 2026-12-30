import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from terramind import sentinel_source as s
from terramind import sentinel_watch as w
from terramind.vault import IntegrityError, Vault

START = "2025-10-01T00:00:00Z"
END = "2025-10-02T00:00:00Z"
UID = "d7e6cd54-7d53-5569-8a9e-d148bcb8917e"
PREFIX = {
    "SENTINEL-1": "S1",
    "SENTINEL-2": "S2",
    "SENTINEL-3": "S3",
    "SENTINEL-5P": "S5P",
    "SENTINEL-6": "S6",
}


def fixture(query):
    collection, names = s.COLLECTIONS[query.lane]
    name = PREFIX[collection] + "A_" + (names[0] if names else "DATA")
    return json.dumps(
        {
            "value": [
                {
                    "Id": UID,
                    "Name": name,
                    "Online": True,
                    "ContentLength": 20,
                    "ContentDate": {"Start": START, "End": END},
                }
            ]
        }
    ).encode(), {"content-type": "application/json"}


def searcher(v, q, **kwargs):
    return s.search(v, q, fetcher=lambda *a, **kw: fixture(q))


class SentinelSources(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.v = Vault(Path(self.temp.name))

    def test_all_lanes_replayed(self):
        for lane in s.COLLECTIONS:
            with self.subTest(lane=lane):
                q = s.Query(lane, START, END)
                out = searcher(self.v, q)
                self.assertEqual(out["count"], 1)
                self.assertEqual(s.replay(self.v, q, out["page"])["entries"][0]["id"], UID)
                self.assertTrue(out["catalog_only"])
        q = s.Query("s1", START, END)
        result = searcher(self.v, q)
        with self.assertRaises(IntegrityError):
            s.replay(self.v, s.Query("s2", START, END), result["page"])

    def test_product_family_bound_and_empty_member_refused(self):
        q = s.Query("s5p", START, END, family="L2__NO2")
        self.assertIn("L2__NO2", q.url())
        with self.assertRaises(ValueError):
            s.Query("s5p", START, END, family="GRD").url()
        for member in ("", "a/" * 17 + "x", "x" * 513):
            with self.assertRaises(ValueError):
                s.product_url(UID, member)

    def test_download_exact_catalogue_member_and_no_credentials_archived(self):
        q = s.Query("s2", START, END)
        ref = searcher(self.v, q)["page"]
        calls = []

        def fetcher(url, **kw):
            calls.append((url, kw))
            return b"II*\x00test bytes", {"content-type": "image/tiff"}

        addr = s.retrieve(
            self.v,
            q,
            ref,
            UID,
            token="test-token",
            member="example.SAFE/B04.tif",
            max_bytes=100,
            fetcher=fetcher,
        )
        m = self.v.verify(addr)
        self.assertEqual(m["sentinel_member"], "example.SAFE/B04.tif")
        self.assertEqual(m["sentinel_catalog_page"], ref)
        self.assertNotIn("test-token", json.dumps(m))
        self.assertIn("/Nodes(example.SAFE)/Nodes(B04.tif)/$value", calls[0][0])
        forged = dict(m, sentinel_product_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        f = self.v.publish_manifest(forged)
        with self.assertRaises(IntegrityError):
            self.v.verify(f)

    def test_refuses_missing_token_wrong_product_size_and_traversal(self):
        q = s.Query("s2", START, END)
        ref = searcher(self.v, q)["page"]
        with self.assertRaises(ValueError):
            s.retrieve(self.v, q, ref, UID, token=None)
        with self.assertRaises(ValueError):
            s.retrieve(self.v, q, ref, UID, token="token", max_bytes=10)
        with self.assertRaises(ValueError):
            s.retrieve(self.v, q, ref, "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", token="token")
        for member in ("../x", "foo/%2e%2e", "foo//bar", "/foo", "bar?x"):
            with self.assertRaises(ValueError):
                s.product_url(UID, member)

    def test_redirect_no_token_leak(self):
        url = s.product_url(UID, None)

        class Opener:
            def open(self, request, **kw):
                raise HTTPError(
                    request.full_url,
                    302,
                    "redirect",
                    {"Location": "https://example.com/product"},
                    None,
                )

        with (
            patch.object(s, "build_opener", return_value=Opener()),
            self.assertRaisesRegex(s.FetchError, "redirect-refused"),
        ):
            s.fetch(url, timeout=5, limit=20, token="token")

    def test_lanes_continue_and_persist_retry(self):
        now = datetime(2025, 10, 2, tzinfo=timezone.utc).timestamp()
        calls = []

        def flaky(v, q, **kwargs):
            calls.append(q.lane)
            if q.lane == "s1":
                raise s.FetchError("http-503", True, 1800)
            if q.lane == "s2":
                raise s.FetchError("http-403")
            return searcher(v, q)

        outcomes = w.advance(self.v, now=now, searcher=flaky, pace=lambda _: None)
        self.assertEqual(len(outcomes), len(s.COLLECTIONS))
        state = {r["name"]: r for r in w.status(self.v)["lanes"]}
        self.assertEqual(state["s1"]["state"], "DEFERRED")
        self.assertGreaterEqual(state["s1"]["due"], now + 1800)
        self.assertEqual(state["s2"]["state"], "BLOCKED")
        self.assertTrue(w.status(self.v)["recent"])
        calls.clear()
        w.advance(self.v, now=now + 1, searcher=flaky, pace=lambda _: None)
        self.assertFalse(calls)

    def test_global_rate_limit(self):
        now = datetime(2025, 10, 2, tzinfo=timezone.utc).timestamp()

        def fail(*args, **kwargs):
            raise s.FetchError("http-429", True, 3600)

        out = w.advance(self.v, now=now, searcher=fail, pace=lambda _: None)
        self.assertEqual(len(out), 1)
        self.assertGreaterEqual(w.status(self.v)["provider_due"], now + 3600)
        self.assertEqual(w.advance(self.v, now=now + 10, searcher=fail, pace=lambda _: None), [])


if __name__ == "__main__":
    unittest.main()
