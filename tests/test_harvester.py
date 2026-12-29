"""Native/Python parity and transport fault checks.

All test bytes and HTTPS responses are fixtures in temporary test Vaults.
They are not scientific observations or live-provider verification.
"""

import hashlib
import os
import sqlite3
import sys
import http.server
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from terramind.vault import Vault, IntegrityError, canonical
from terramind.queue import AcquisitionQueue, Request

BIN = Path(__file__).resolve().parents[1] / "harvester/build/terramind_harvester"
BODY = b"fixture native bytes\x00\xff" * 12000
RESUME_BODY = BODY * 8


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    active = 0
    peak = 0
    lock = threading.Lock()
    range_requests = []
    changed = False
    authorization = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        with self.lock:
            Handler.active += 1
            Handler.peak = max(Handler.peak, Handler.active)
        try:
            path = self.path
            if path.startswith("/auth"):
                Handler.authorization.append(self.headers.get("Authorization"))
            if path.startswith("/resume"):
                self.serve_resume(path)
                return
            status = {"/partial": 206, "/redirect": 302, "/throttle": 429}.get(path, 200)
            self.send_response(status)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("ETag", '"fixture-version"')
            if path.startswith(("/unknown", "/slow")):
                self.send_header("Transfer-Encoding", "chunked")
            else:
                self.send_header(
                    "Content-Length", str(len(BODY) + (1 if path == "/truncated" else 0))
                )
            self.send_header("Connection", "close")
            if path == "/partial":
                self.send_header("Content-Range", f"bytes 0-{len(BODY) - 1}/{len(BODY)}")
            if path == "/redirect":
                self.send_header("Location", "/ok")
            if path == "/encoded":
                self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            if path.startswith(("/parallel", "/unknown")):
                time.sleep(0.2)
            if path.startswith(("/unknown", "/slow")):
                for index in range(0, len(BODY), 16384):
                    chunk = BODY[index : index + 16384]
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

    def serve_resume(self, path):
        requested = self.headers.get("Range")
        payload = RESUME_BODY
        etag = '"resume-v1"'
        start = 0
        code = 200
        if path == "/resume-weak":
            etag = 'W/"weak-version"'
        if path == "/resume-changed" and Handler.changed:
            payload = b"z" * len(RESUME_BODY)
            etag = '"resume-v2"'
        if requested:
            with self.lock:
                Handler.range_requests.append((requested, self.headers.get("If-Range")))
            if path == "/resume-changed":
                # A compliant If-Range fallback returns the new complete representation.
                payload = b"z" * len(RESUME_BODY)
                etag = '"resume-v2"'
            elif self.headers.get("If-Range") == etag and requested.startswith("bytes="):
                start = int(requested[6:-1])
                code = 206
        self.send_response(code)
        self.send_header("ETag", etag)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(payload) - start))
        self.send_header("Connection", "close")
        if code == 206:
            wrong = 1 if path == "/resume-invalid" else 0
            self.send_header(
                "Content-Range", f"bytes {start + wrong}-{len(payload) - 1}/{len(payload)}"
            )
        self.end_headers()
        for offset in range(start, len(payload), 131072):
            self.wfile.write(payload[offset : offset + 131072])
            self.wfile.flush()
            time.sleep(0.04)
        self.close_connection = True


@unittest.skipUnless(BIN.is_file(), "Build native Harvester first: make -C harvester")
class HarvesterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cert_dir = tempfile.TemporaryDirectory()
        cls.cert = Path(cls.cert_dir.name) / "cert.pem"
        key = Path(cls.cert_dir.name) / "key.pem"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-keyout",
                str(key),
                "-out",
                str(cls.cert),
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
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

    def run_harvester(self, *args, ok=True, env=None):
        proc = subprocess.run(
            [
                str(BIN),
                "--vault",
                str(self.vault.root),
                "--provider",
                "test_fixture",
                "--version",
                "fixture-v1",
                "--format",
                "bin",
                "--rights",
                "test-only",
                "--level",
                "not-an-observation",
                "--ca-file",
                str(self.cert),
                *args,
            ],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=20,
            env=env,
        )
        self.assertEqual(proc.returncode == 0, ok, proc.stderr)
        return proc

    def url(self, path):
        return f"https://127.0.0.1:{self.server.server_port}{path}"

    def verify(self, address, payload=BODY):
        m = self.vault.verify(address)
        self.assertEqual(m["sha256"], hashlib.sha256(payload).hexdigest())
        self.assertEqual(m["byte_size"], len(payload))
        self.assertEqual(self.vault.get(m["sha256"]), payload)
        self.assertEqual(self.vault._path("manifests", address).read_bytes(), canonical(m))
        return m

    def test_local_import_and_python_parity(self):
        address = self.run_harvester("--file", str(self.sample)).stdout.strip()
        self.assertEqual(self.verify(address)["origin"], "local_file")
        # Existing Python content-addressed code uses the very same blob path.
        self.assertEqual(self.vault.put(BODY), hashlib.sha256(BODY).hexdigest())

    def test_dedup_keeps_distinct_acquisitions(self):
        addresses = self.run_harvester(
            "--file", str(self.sample), "--file", str(self.sample)
        ).stdout.split()
        self.assertEqual(len(set(addresses)), 2)
        for a in addresses:
            self.verify(a)
        self.assertEqual(len(list((self.vault.root / "objects").glob("*/*"))), 1)

    def test_expected_checksum_mismatch_never_publishes(self):
        p = self.run_harvester("--file", str(self.sample), "--expected-sha256", "0" * 64, ok=False)
        self.assertIn("checksum mismatch", p.stderr)
        self.assertFalse(list((self.vault.root / "objects").glob("*/*")))
        self.assertFalse(list((self.vault.root / "manifests").glob("*/*")))

    def test_corrupt_existing_blob_not_overwritten(self):
        address = self.run_harvester("--file", str(self.sample)).stdout.strip()
        m = self.verify(address)
        path = self.vault._path("objects", m["sha256"])
        path.chmod(0o600)
        path.write_bytes(b"x" * len(BODY))
        self.run_harvester("--file", str(self.sample), ok=False)
        self.assertEqual(path.read_bytes(), b"x" * len(BODY))
        with self.assertRaises(IntegrityError):
            self.vault.verify(address)

    def test_quota_accounts_for_manifest_too(self):
        self.run_harvester("--file", str(self.sample), "--quota-bytes", str(len(BODY)), ok=False)
        self.assertFalse(list((self.vault.root / "objects").glob("*/*")))
        self.assertFalse(list((self.vault.root / "manifests").glob("*/*")))

    def test_interrupted_staging_is_discarded(self):
        stage = self.vault.root / "harvester-staging"
        stage.mkdir(parents=True)
        (stage / "part-old").write_bytes(b"partial previous version")
        address = self.run_harvester("--file", str(self.sample)).stdout.strip()
        self.verify(address)
        self.assertFalse(list(stage.iterdir()))

    def test_writer_lock(self):
        import fcntl

        self.vault.root.mkdir()
        with (self.vault.root / ".writer.lock").open("wb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            p = self.run_harvester("--file", str(self.sample), ok=False)
            self.assertIn("already has a writer", p.stderr)
            with self.assertRaises(IntegrityError):
                self.vault.put(BODY)

    def test_https_parallel_and_metadata(self):
        Handler.peak = 0
        p = self.run_harvester(
            "--url", self.url("/parallel1"), "--url", self.url("/parallel2"), "--concurrency", "2"
        )
        self.assertGreaterEqual(Handler.peak, 2)
        for address in p.stdout.split():
            m = self.verify(address)
            self.assertEqual(m["origin"], "https")
            self.assertEqual(m["etag"], '"fixture-version"')

    def test_http_errors_not_published(self):
        for path in ("/partial", "/redirect", "/throttle", "/truncated", "/encoded"):
            with self.subTest(path=path):
                self.run_harvester("--url", self.url(path), ok=False)
        self.assertFalse(list((self.vault.root / "manifests").glob("*/*")))

    def test_parallel_unknown_lengths_share_quota(self):
        p = self.run_harvester(
            "--url",
            self.url("/unknown1"),
            "--url",
            self.url("/unknown2"),
            "--concurrency",
            "2",
            "--quota-bytes",
            str(len(BODY) + 2000),
            ok=False,
        )
        self.assertIn("quota", p.stderr)
        actual = sum(f.stat().st_size for f in self.vault.root.rglob("*") if f.is_file())
        self.assertLessEqual(actual, len(BODY) + 2000)

    def test_live_process_kill_and_clean_restart(self):
        # Kill a transfer after some bytes reached staging, not after completion.
        proc = subprocess.Popen(
            [
                str(BIN),
                "--vault",
                str(self.vault.root),
                "--provider",
                "test_fixture",
                "--version",
                "fixture-v1",
                "--format",
                "bin",
                "--rights",
                "test-only",
                "--level",
                "not-an-observation",
                "--ca-file",
                str(self.cert),
                "--url",
                self.url("/slow"),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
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
            self.assertFalse(list((self.vault.root / "manifests").glob("*/*")))
            address = self.run_harvester("--url", self.url("/slow")).stdout.strip()
            self.verify(address)
            self.assertFalse(list(stage.iterdir()))
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    def interrupt_checkpoint(self, job_id, path):
        process = subprocess.Popen(
            [
                str(BIN),
                "--vault",
                str(self.vault.root),
                "--provider",
                "test_fixture",
                "--version",
                "fixture-v1",
                "--format",
                "bin",
                "--rights",
                "test-only",
                "--level",
                "not-an-observation",
                "--ca-file",
                str(self.cert),
                "--resume-id",
                job_id,
                "--url",
                self.url(path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        meta = self.vault.root / "harvester-resume" / (job_id + ".meta")
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    self.fail("Transfer finished before checkpoint")
                if meta.is_file():
                    break
                time.sleep(0.01)
            else:
                self.fail("No durable checkpoint observed")
            process.kill()
            process.communicate(timeout=5)
            return int(meta.read_text().splitlines()[3])
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()

    def test_verified_resume_after_kill(self):
        job_id = "a" * 32
        offset = self.interrupt_checkpoint(job_id, "/resume")
        Handler.range_requests.clear()
        address = self.run_harvester(
            "--resume-id", job_id, "--url", self.url("/resume")
        ).stdout.strip()
        record = self.verify(address, RESUME_BODY)
        self.assertEqual(record["resumed_from_bytes"], offset)
        self.assertIn((f"bytes={offset}-", '"resume-v1"'), Handler.range_requests)
        self.assertFalse(list((self.vault.root / "harvester-resume").iterdir()))

    def test_resume_if_range_fallback_keeps_new_version_only(self):
        job_id = "b" * 32
        self.interrupt_checkpoint(job_id, "/resume-changed")
        # The server must send the new version during the fresh request too.
        # Toggle this path after the first request via persistent handler state.
        Handler.changed = True
        try:
            address = self.run_harvester(
                "--resume-id", job_id, "--url", self.url("/resume-changed")
            ).stdout.strip()
        finally:
            Handler.changed = False
        record = self.vault.verify(address)
        self.assertEqual(record["resumed_from_bytes"], 0)
        self.assertEqual(self.vault.get(record["sha256"]), b"z" * len(RESUME_BODY))
        self.assertEqual(record["etag"], '"resume-v2"')

    def test_weak_etag_never_resumes_partial_data(self):
        job_id = "f" * 32
        proc = subprocess.Popen(
            [
                str(BIN),
                "--vault",
                str(self.vault.root),
                "--provider",
                "test_fixture",
                "--version",
                "fixture-v1",
                "--format",
                "bin",
                "--rights",
                "test-only",
                "--level",
                "not-an-observation",
                "--ca-file",
                str(self.cert),
                "--resume-id",
                job_id,
                "--url",
                self.url("/resume-weak"),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        part = self.vault.root / "harvester-resume" / (job_id + ".part")
        meta = part.with_suffix(".meta")
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    self.fail("Transfer finished before kill")
                if part.exists() and part.stat().st_size > 1024 * 1024:
                    break
                time.sleep(0.01)
            else:
                self.fail("No partial data observed")
            proc.kill()
            proc.communicate(timeout=5)
            self.assertFalse(meta.exists())
            Handler.range_requests.clear()
            address = self.run_harvester(
                "--resume-id", job_id, "--url", self.url("/resume-weak")
            ).stdout.strip()
            self.assertEqual(self.verify(address, RESUME_BODY)["resumed_from_bytes"], 0)
            self.assertFalse(Handler.range_requests)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    def test_resume_id_cannot_change_request(self):
        job_id = "e" * 32
        self.interrupt_checkpoint(job_id, "/resume")
        self.run_harvester("--resume-id", job_id, "--url", self.url("/resume-changed"), ok=False)
        self.assertTrue((self.vault.root / "harvester-resume" / (job_id + ".meta")).is_file())

    def test_resume_wrong_content_range_refused(self):
        job_id = "c" * 32
        self.interrupt_checkpoint(job_id, "/resume-invalid")
        self.run_harvester("--resume-id", job_id, "--url", self.url("/resume-invalid"), ok=False)
        self.assertFalse(list((self.vault.root / "manifests").glob("*/*")))
        self.assertFalse(list((self.vault.root / "harvester-resume").iterdir()))

    def test_corrupt_prefix_restarts_no_range(self):
        job_id = "d" * 32
        self.interrupt_checkpoint(job_id, "/resume")
        part = self.vault.root / "harvester-resume" / (job_id + ".part")
        with part.open("r+b") as f:
            f.write(b"corrupt")
        Handler.range_requests.clear()
        address = self.run_harvester(
            "--resume-id", job_id, "--url", self.url("/resume")
        ).stdout.strip()
        self.assertEqual(self.verify(address, RESUME_BODY)["resumed_from_bytes"], 0)
        self.assertFalse(Handler.range_requests)

    def queue_spec(self, path="/ok"):
        return Request(
            self.url(path), "test_fixture", "fixture-v1", "bin", "test-only", "not-an-observation"
        )

    def test_durable_queue_duplicate_run_and_explicit_repeat(self):
        queue = AcquisitionQueue(self.vault)
        spec = self.queue_spec()
        first = queue.enqueue(spec)
        self.assertEqual(queue.enqueue(spec), first)
        second = queue.enqueue(spec, repeat=True)
        self.assertNotEqual(first, second)
        result = AcquisitionQueue(self.vault).run(BIN, 1024**3, limit=1, ca_file=self.cert)
        self.assertEqual(len(result), 1)
        self.verify(result[0]["manifest"])
        remaining = queue.run(BIN, 1024**3, ca_file=self.cert)
        self.assertEqual(len(remaining), 1)
        self.verify(remaining[0]["manifest"])
        self.assertEqual(queue.run(BIN, 1024**3, ca_file=self.cert), [])
        self.assertEqual({r["state"] for r in queue.status()}, {"completed"})

    def test_bearer_is_strictly_bound_to_operator_authority(self):
        token = "fixture-token-not-a-real-credential"
        env = {
            **os.environ,
            "TERRAMIND_NASA_TOKEN": token,
            "TERRAMIND_NASA_TOKEN_HOST": f"127.0.0.1:{self.server.server_port}",
        }
        Handler.authorization.clear()
        address = self.run_harvester(
            "--provider", "NASA-CMR", "--url", self.url("/auth"), env=env
        ).stdout.strip()
        self.assertEqual(Handler.authorization[-1], "Bearer " + token)
        self.assertNotIn(token, self.vault._path("manifests", address).read_text())
        env["TERRAMIND_NASA_TOKEN_HOST"] = "not-the-source.example"
        self.run_harvester("--provider", "NASA-CMR", "--url", self.url("/auth"), env=env)
        self.assertIsNone(Handler.authorization[-1])

    def test_parallel_durable_queue_native_overlap(self):
        queue = AcquisitionQueue(self.vault)
        for i in range(4):
            queue.enqueue(self.queue_spec("/parallel" + str(i)))
        Handler.peak = 0
        result = queue.run(BIN, 1024**3, ca_file=self.cert, concurrency=4, per_host=2)
        self.assertEqual(len(result), 4)
        self.assertTrue(all(r["state"] == "completed" for r in result))
        self.assertEqual(Handler.peak, 2)
        for r in result:
            self.verify(r["manifest"])

    def test_throttle_pauses_only_queued_work_for_host(self):
        queue = AcquisitionQueue(self.vault)
        first = queue.enqueue(self.queue_spec("/throttle"))
        second = queue.enqueue(self.queue_spec("/parallel-after"))
        result = queue.run(BIN, 1024**3, ca_file=self.cert, concurrency=2, per_host=1)
        self.assertEqual({r["id"] for r in result}, {first, second})
        self.assertTrue(all(r["state"] == "failed" and "throttled" in r["error"] for r in result))
        self.assertFalse(list((self.vault.root / "manifests").glob("*/*")))

    def test_queue_reconciles_published_receipt_after_runner_crash(self):
        queue = AcquisitionQueue(self.vault)
        job_id = queue.enqueue(self.queue_spec())
        # Model the crash after the child committed its manifest but before the queue commit.
        with sqlite3.connect(queue.db_path) as db:
            db.execute(
                "UPDATE acquisition_job SET state='running',attempts=1 WHERE id=?", (job_id,)
            )
        address = self.run_harvester("--resume-id", job_id, "--url", self.url("/ok")).stdout.strip()
        result = queue.run(BIN, 1024**3, ca_file=self.cert)
        self.assertEqual(
            result, [{"id": job_id, "state": "completed", "manifest": address, "recovered": True}]
        )
        self.assertEqual(queue.status()[0]["attempts"], 1)
        self.assertEqual(len(list((self.vault.root / "manifests").glob("*/*"))), 1)

    def test_actual_queue_runner_kill_retains_child_lock_and_recovers(self):
        queue = AcquisitionQueue(self.vault)
        job_id = queue.enqueue(self.queue_spec("/resume"))
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "terramind",
                "--vault",
                str(self.vault.root),
                "queue-run",
                "--harvester",
                str(BIN),
                "--ca-file",
                str(self.cert),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        meta = self.vault.root / "harvester-resume" / (job_id + ".meta")
        try:
            deadline = time.monotonic() + 5
            while not meta.exists() and time.monotonic() < deadline:
                if proc.poll() is not None:
                    self.fail("Runner exited before checkpoint")
                time.sleep(0.01)
            self.assertTrue(meta.exists())
            self.assertEqual(queue.status()[0]["state"], "running")
            proc.kill()
            # The native child owns the inherited flock while its transfer continues.
            with self.assertRaisesRegex(ValueError, "Another queue"):
                queue.run(BIN, 1024**3, ca_file=self.cert)
            proc.communicate(timeout=10)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    result = queue.run(BIN, 1024**3, ca_file=self.cert)
                    break
                except ValueError as exc:
                    if "Another queue" not in str(exc):
                        raise
                    time.sleep(0.05)
            else:
                self.fail("Child did not release inherited lock")
            self.assertEqual(result[0]["state"], "completed")
            self.assertTrue(result[0]["recovered"])
            self.assertEqual(queue.status()[0]["attempts"], 1)
            self.verify(result[0]["manifest"], RESUME_BODY)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    def test_queue_rejects_changed_persisted_request(self):
        queue = AcquisitionQueue(self.vault)
        job_id = queue.enqueue(self.queue_spec())
        with sqlite3.connect(queue.db_path) as db:
            db.execute(
                "UPDATE acquisition_job SET spec_json=replace(spec_json,'fixture-v1','fixture-v2') WHERE id=?",
                (job_id,),
            )
        with self.assertRaisesRegex(IntegrityError, "request checksum"):
            queue.run(BIN, 1024**3, ca_file=self.cert)

    def test_queue_failed_job_waits_for_explicit_retry(self):
        queue = AcquisitionQueue(self.vault)
        job_id = queue.enqueue(self.queue_spec("/throttle"))
        self.assertEqual(queue.run(BIN, 1024**3, ca_file=self.cert)[0]["state"], "failed")
        self.assertEqual(queue.run(BIN, 1024**3, ca_file=self.cert), [])
        queue.retry(job_id)
        self.assertEqual(queue.run(BIN, 1024**3, ca_file=self.cert)[0]["state"], "failed")
        self.assertEqual(queue.status()[0]["attempts"], 2)

    def test_native_byte_limit(self):
        self.run_harvester("--file", str(self.sample), "--max-bytes", str(len(BODY) - 1), ok=False)
        self.run_harvester("--url", self.url("/ok"), "--max-bytes", str(len(BODY) - 1), ok=False)
        self.assertFalse(list((self.vault.root / "manifests").glob("*/*")))

    def test_no_plain_http_or_implicit_synthetic(self):
        self.run_harvester("--url", self.url("/ok").replace("https:", "http:"), ok=False)
        self.run_harvester(ok=False)


if __name__ == "__main__":
    unittest.main()
