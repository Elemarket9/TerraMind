"""Signed evidence transfer and adversarial archive regression fixtures."""

from pathlib import Path
import tempfile
import unittest
import importlib.util
import zipfile
import threading
import json

from terramind.vault import Vault, digest, IntegrityError
from terramind.solar import SOURCES, decode_solar


@unittest.skipUnless(
    importlib.util.find_spec("cryptography") is not None, "Optional peer cryptography dependencies"
)
class PeerTests(unittest.TestCase):
    def setUp(self):
        from terramind.peer import keygen

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.a = Vault(self.root / "a")
        self.b = Vault(self.root / "b")
        self.key = self.root / "a.key"
        self.id = keygen(self.key)["node_id"]
        self.other = keygen(self.root / "b.key")["node_id"]
        self.assertNotEqual(self.id, self.other)
        self.bundle = self.root / "bundle.zip"

    def solar(self, provider="NRCan-DRAO", private=False):
        if provider == "NRCan-DRAO":
            raw = b"fluxdate fluxtime fluxjulian fluxcarrington fluxobsflux fluxadjflux fluxursi\n-- -- -- -- -- -- --\n20200101 200000 2450000 2000 100 105 90\n"
        else:
            raw = b"2020;01;01;2020.001;14;1.0;5;1\n"
        url = SOURCES[provider]["url"] + ("?access_token=fixture" if private else "")
        acq = self.a.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": digest(raw)[:32],
                "started_at": "2026-01-01T00:00:00Z",
                "acquired_at": "2026-01-01T00:00:00Z",
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "source_uri": url,
                "provider": provider,
                "dataset_version": "fixture",
                "format": "text",
                "rights": "CC-BY-NC-4.0" if provider == "WDC-SILSO" else "fixture-only",
                "processing_level": "fixture",
                "content_type": "text/plain",
                "etag": "",
                "last_modified": "",
                "expected_sha256": None,
                "byte_size": len(raw),
                "sha256": self.a.put(raw),
            }
        )
        return acq if private else decode_solar(self.a, acq)

    def test_signed_pull_and_independent_replay(self):
        from terramind.peer import (
            export_bundle,
            fetch_bundle,
            import_bundle,
            make_server,
            replay_peer,
            keygen,
        )

        root = self.solar()
        with self.assertRaises(ValueError):
            export_bundle(self.a, [root], self.key, self.bundle)
        e = export_bundle(self.a, [root], self.key, self.bundle, acknowledge_rights=True)
        with self.assertRaises(FileExistsError):
            keygen(self.key)
        with self.assertRaises(IntegrityError):
            import_bundle(self.b, self.bundle, self.other)
        self.assertFalse(self.b._path("manifests", root).exists())
        server = make_server(self.bundle, "127.0.0.1", 0)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            r = fetch_bundle(self.b, f"http://127.0.0.1:{server.server_port}/bundle.zip", self.id)
        finally:
            server.shutdown()
            server.server_close()
            t.join()
        self.assertEqual(r["bundle_id"], e["bundle_id"])
        self.assertEqual(r["roots"], [root])
        self.assertEqual(replay_peer(self.b, root), root)
        self.assertEqual(import_bundle(self.b, self.bundle, self.id), r)
        self.assertTrue(self.b.get(r["receipt_blob"]))
        with self.assertRaises(ValueError):
            make_server(self.bundle, "0.0.0.0", 0)
        with self.assertRaises(ValueError):
            fetch_bundle(self.b, "http://example.test/bundle.zip", self.id)

    def test_tampering_or_extra_member_never_publishes_root(self):
        from terramind.peer import export_bundle, import_bundle

        root = self.solar()
        export_bundle(self.a, [root], self.key, self.bundle, acknowledge_rights=True)
        with zipfile.ZipFile(self.bundle) as z:
            contents = {n: z.read(n) for n in z.namelist()}
        obj = next(n for n in contents if n.startswith("objects/") and contents[n])
        data = contents[obj]
        for name, changed in (
            ("tamper", {**contents, obj: bytes([data[0] ^ 1]) + data[1:]}),
            ("traversal", {**contents, "../escape": b"not permitted"}),
            ("extra", {**contents, "objects/" + "1" * 64: b"extra"}),
        ):
            p = self.root / (name + ".zip")
            with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_STORED) as z:
                for n, b in changed.items():
                    z.writestr(n, b)
            with self.assertRaises(IntegrityError):
                import_bundle(self.b, p, self.id)
            self.assertFalse(self.b._path("manifests", root).exists())
        p = self.root / "signed-index-tamper.zip"
        changed = dict(contents)
        i = json.loads(changed["index.json"])
        i["created_at"] = "2000-01-01T00:00:00Z"
        from terramind.vault import canonical

        changed["index.json"] = canonical(i)
        with zipfile.ZipFile(p, "w") as z:
            for n, b in changed.items():
                z.writestr(n, b)
        with self.assertRaises(IntegrityError):
            import_bundle(self.b, p, self.id)

    def test_rights_and_private_source_fencing(self):
        from terramind.peer import export_bundle, import_bundle

        nc = self.solar("WDC-SILSO")
        with self.assertRaises(ValueError):
            export_bundle(self.a, [nc], self.key, self.bundle, acknowledge_rights=True)
        export_bundle(
            self.a, [nc], self.key, self.bundle, acknowledge_rights=True, noncommercial=True
        )
        with self.assertRaises(ValueError):
            import_bundle(self.b, self.bundle, self.id)
        self.assertEqual(
            import_bundle(self.b, self.bundle, self.id, allow_noncommercial=True)["roots"], [nc]
        )
        private = self.solar(private=True)
        with self.assertRaises(ValueError):
            export_bundle(
                self.a, [private], self.key, self.root / "private.zip", acknowledge_rights=True
            )


if __name__ == "__main__":
    unittest.main()
