"""Native/Python parity and transport fault checks.

All test bytes and HTTPS responses are fixtures in temporary test Vaults.
They are not scientific observations or live-provider verification.
"""
import hashlib
import http.server
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from terramind.vault import Vault, IntegrityError, canonical

BIN = Path(__file__).resolve().parents[1] / "harvester/build/terramind_harvester"
BODY = b"fixture native bytes\x00\xff" * 12000


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    active = 0
    peak = 0
    lock = threading.Lock()

    def log_message(self, *args):
        pass

    def do_GET(self):
        with self.lock:
            Handler.active += 1
            Handler.peak = max(Handler.peak, Handler.active)
        try:
            path = self.path
            status = {"/partial": 206, "/redirect": 302, "/throttle": 429}.get(path, 200)
            self.send_response(status)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("ETag", '"fixture-version"')
            if path.startswith(("/unknown", "/slow")):
                self.send_header("Transfer-Encoding", "chunked")
            else:
                self.send_header("Content-Length", str(len(BODY) + (1 if path == "/truncated" else 0)))
            self.send_header("Connection", "close")
            if path == "/partial":
                self.send_header("Content-Range", f"bytes 0-{len(BODY)-1}/{len(BODY)}")
            if path == "/redirect":
                self.send_header("Location", "/ok")
            if path == "/encoded":
                self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            if path.startswith(("/parallel", "/unknown")):
                time.sleep(0.2)
            if path.startswith(("/unknown", "/slow")):
                for index in range(0, len(BODY), 16384):
                    chunk = BODY[index:index+16384]
                    self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                    self.wfile.flush()
                    time.sleep(0.08 if path.startswith("/slow") else 0.01)
                self.wfile.write(b"0\r\n\r\n")
            else:
                self.wfile.write(BODY)
            self.close_connection = True
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
            pass
        finally:
            with self.lock:
                Handler.active -= 1


@unittest.skipUnless(BIN.is_file(), "Build native Harvester first: make -C harvester")
class HarvesterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cert_dir = tempfile.TemporaryDirectory()
        cls.cert = Path(cls.cert_dir.name) / "cert.pem"
        key = Path(cls.cert_dir.name) / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-keyout", str(key), "-out", str(cls.cert), "-days", "1",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cls.cert, key)
        cls.server.socket = ctx.wrap_socket(cls.server.socket, server_side=True)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.cert_dir.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.vault = Vault(self.root / "vault")
        self.sample = self.root / "input.bin"
        self.sample.write_bytes(BODY)

    def tearDown(self):
        self.temp.cleanup()

    def run_harvester(self, *args, ok=True):
        proc = subprocess.run([str(BIN), "--vault", str(self.vault.root),
                               "--provider", "test_fixture", "--version", "fixture-v1",
                               "--format", "bin", "--rights", "test-only",
                               "--level", "not-an-observation", "--ca-file", str(self.cert), *args],
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=20)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr)
        return proc

    def url(self, path):
        return f"https://127.0.0.1:{self.server.server_port}{path}"

    def verify(self, address):
        m = self.vault.verify(address)
        self.assertEqual(m["sha256"], hashlib.sha256(BODY).hexdigest())
        self.assertEqual(m["byte_size"], len(BODY))
        self.assertEqual(self.vault.get(m["sha256"]), BODY)
        self.assertEqual(self.vault._path("manifests", address).read_bytes(), canonical(m))
        return m

    def test_local_import_and_python_parity(self):
        address = self.run_harvester("--file", str(self.sample)).stdout.strip()
        self.assertEqual(self.verify(address)["origin"], "local_file")
        # Existing Python content-addressed code uses the very same blob path.
        self.assertEqual(self.vault.put(BODY), hashlib.sha256(BODY).hexdigest())

    def test_dedup_keeps_distinct_acquisitions(self):
        addresses = self.run_harvester("--file", str(self.sample), "--file", str(self.sample)).stdout.split()
        self.assertEqual(len(set(addresses)), 2)
        for a in addresses:
            self.verify(a)
        self.assertEqual(len(list((self.vault.root/"objects").glob("*/*"))), 1)

    def test_expected_checksum_mismatch_never_publishes(self):
        p = self.run_harvester("--file", str(self.sample), "--expected-sha256", "0"*64, ok=False)
        self.assertIn("checksum mismatch", p.stderr)
        self.assertFalse(list((self.vault.root/"objects").glob("*/*")))
        self.assertFalse(list((self.vault.root/"manifests").glob("*/*")))

    def test_corrupt_existing_blob_not_overwritten(self):
        address = self.run_harvester("--file", str(self.sample)).stdout.strip()
        m = self.verify(address)
        path = self.vault._path("objects", m["sha256"])
        path.chmod(0o600)
        path.write_bytes(b"x"*len(BODY))
        self.run_harvester("--file", str(self.sample), ok=False)
        self.assertEqual(path.read_bytes(), b"x"*len(BODY))
        with self.assertRaises(IntegrityError):
            self.vault.verify(address)

    def test_quota_accounts_for_manifest_too(self):
        self.run_harvester("--file", str(self.sample), "--quota-bytes", str(len(BODY)), ok=False)
        self.assertFalse(list((self.vault.root/"objects").glob("*/*")))
        self.assertFalse(list((self.vault.root/"manifests").glob("*/*")))

    def test_interrupted_staging_is_discarded(self):
        stage = self.vault.root/"harvester-staging"
        stage.mkdir(parents=True)
        (stage/"part-old").write_bytes(b"partial previous version")
        address = self.run_harvester("--file", str(self.sample)).stdout.strip()
        self.verify(address)
        self.assertFalse(list(stage.iterdir()))

    def test_writer_lock(self):
        import fcntl
        self.vault.root.mkdir()
        with (self.vault.root/".writer.lock").open("wb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            p = self.run_harvester("--file", str(self.sample), ok=False)
            self.assertIn("already has a writer", p.stderr)
            with self.assertRaises(IntegrityError):
                self.vault.put(BODY)

    def test_https_parallel_and_metadata(self):
        Handler.peak = 0
        p = self.run_harvester("--url", self.url("/parallel1"), "--url", self.url("/parallel2"),
                               "--concurrency", "2")
        self.assertGreaterEqual(Handler.peak, 2)
        for address in p.stdout.split():
            m = self.verify(address)
            self.assertEqual(m["origin"], "https")
            self.assertEqual(m["etag"], '"fixture-version"')

    def test_http_errors_not_published(self):
        for path in ("/partial", "/redirect", "/throttle", "/truncated", "/encoded"):
            with self.subTest(path=path):
                self.run_harvester("--url", self.url(path), ok=False)
        self.assertFalse(list((self.vault.root/"manifests").glob("*/*")))

    def test_parallel_unknown_lengths_share_quota(self):
        p = self.run_harvester("--url", self.url("/unknown1"), "--url", self.url("/unknown2"),
                               "--concurrency", "2", "--quota-bytes", str(len(BODY) + 2000), ok=False)
        self.assertIn("quota", p.stderr)
        actual = sum(f.stat().st_size for f in self.vault.root.rglob("*") if f.is_file())
        self.assertLessEqual(actual, len(BODY) + 2000)

    def test_live_process_kill_and_clean_restart(self):
        # Kill a transfer after some bytes reached staging, not after completion.
        proc = subprocess.Popen([str(BIN), "--vault", str(self.vault.root),
                                 "--provider", "test_fixture", "--version", "fixture-v1",
                                 "--format", "bin", "--rights", "test-only",
                                 "--level", "not-an-observation", "--ca-file", str(self.cert),
                                 "--url", self.url("/slow")],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 5
            stage = self.vault.root / "harvester-staging"
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    self.fail("Transfer completed before the kill test")
                if any(f.stat().st_size > 0 for f in stage.glob("part-*")):
                    break
                time.sleep(0.01)
            else:
                self.fail("No in-flight staging bytes observed")
            proc.kill()
            proc.communicate(timeout=5)
            self.assertFalse(list((self.vault.root/"manifests").glob("*/*")))
            address = self.run_harvester("--url", self.url("/slow")).stdout.strip()
            self.verify(address)
            self.assertFalse(list(stage.iterdir()))
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    def test_native_byte_limit(self):
        self.run_harvester("--file", str(self.sample), "--max-bytes", str(len(BODY)-1), ok=False)
        self.run_harvester("--url", self.url("/ok"), "--max-bytes", str(len(BODY)-1), ok=False)
        self.assertFalse(list((self.vault.root/"manifests").glob("*/*")))

    def test_no_plain_http_or_implicit_synthetic(self):
        self.run_harvester("--url", self.url("/ok").replace("https:", "http:"), ok=False)
        self.run_harvester(ok=False)


if __name__ == "__main__":
    unittest.main()
