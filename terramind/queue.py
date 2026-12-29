"""Durable local acquisition jobs. SQLite handles scheduling; C++ moves bytes.

A single queue runner owns the node queue lock, including while its native child
is alive. Jobs persist across crashes and a verified committed manifest wins over
a stale RUNNING row. No hidden network retries are performed.
"""

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from urllib.parse import urlsplit
import uuid

from .vault import SHA256, Vault, canonical, IntegrityError


@dataclass(frozen=True)
class Request:
    url: str
    provider: str
    version: str
    format: str
    rights: str
    level: str
    max_bytes: int = 128 * 1024 * 1024
    expected_sha256: str | None = None

    def validate(self):
        url = urlsplit(self.url)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or url.fragment
        ):
            raise ValueError("An HTTPS URL without credentials or fragment is required")
        if not 1 <= self.max_bytes <= 2**63 - 1:
            raise ValueError("Invalid maximum payload size")
        for name, value in (
            ("url", self.url),
            ("provider", self.provider),
            ("version", self.version),
            ("format", self.format),
            ("rights", self.rights),
            ("level", self.level),
        ):
            if (
                not value
                or len(value) > (8192 if name == "url" else 2048)
                or any(not 0x20 <= ord(c) <= 0x7E for c in value)
            ):
                raise ValueError(f"Invalid printable ASCII {name}")
        if self.expected_sha256 is not None and not SHA256.fullmatch(self.expected_sha256):
            raise ValueError("Expected checksum must be a lowercase SHA-256 digest")


class AcquisitionQueue:
    def __init__(self, vault: Vault):
        self.vault = vault
        self.vault.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.vault.root / "harvester-queue.sqlite3"

    @contextmanager
    def _locked(self):
        if os.name != "posix":
            raise ValueError("The native acquisition queue currently requires POSIX/Linux or WSL")
        import fcntl

        fd = os.open(self.vault.root / ".queue.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError(
                    "Another queue operation is active; retry after it finishes"
                ) from error
            yield fd
        finally:
            os.close(fd)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.db_path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("""CREATE TABLE IF NOT EXISTS acquisition_job (
                id TEXT PRIMARY KEY NOT NULL,
                spec_json TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('queued','running','completed','failed')),
                attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),
                manifest TEXT,
                error TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK ((state='completed')=(manifest IS NOT NULL))
            )""")
            db.execute(
                "CREATE INDEX IF NOT EXISTS acquisition_state ON acquisition_job(state, created_at, id)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS acquisition_hash ON acquisition_job(request_hash)"
            )
            db.commit()
            yield db
        finally:
            db.close()

    def enqueue(self, spec: Request, repeat: bool = False) -> str:
        spec.validate()
        encoded = canonical(asdict(spec))
        fingerprint = hashlib.sha256(encoded).hexdigest()
        with self._locked(), self._db() as db, db:
            if not repeat:
                old = db.execute(
                    """SELECT id FROM acquisition_job WHERE request_hash=?
                    ORDER BY created_at, id LIMIT 1""",
                    (fingerprint,),
                ).fetchone()
                if old:
                    return old["id"]
            job_id = uuid.uuid4().hex
            db.execute(
                """INSERT INTO acquisition_job(id,spec_json,request_hash,state)
                VALUES(?,?,?,'queued')""",
                (job_id, encoded.decode(), fingerprint),
            )
            return job_id

    def status(self) -> list[dict]:
        # Read a committed snapshot without waiting for a running native child.
        if not self.db_path.exists():
            return []
        db = sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA query_only=ON")
            return [
                dict(row)
                for row in db.execute("""SELECT id,state,attempts,manifest,error,
                    created_at,changed_at FROM acquisition_job ORDER BY created_at,rowid""")
            ]
        finally:
            db.close()

    def retry(self, job_id: str):
        with self._locked(), self._db() as db, db:
            updated = db.execute(
                """UPDATE acquisition_job SET state='queued',error=NULL,
                    changed_at=CURRENT_TIMESTAMP WHERE id=? AND state='failed'""",
                (job_id,),
            )
            if updated.rowcount != 1:
                raise ValueError("Only an existing failed job can be explicitly retried")

    def _verify_receipt(self, address: str, job_id: str, spec: Request):
        record = self.vault.verify(address)
        expected = {
            "schema": "terramind.acquisition.v1",
            "origin": "https",
            "acquisition_id": job_id,
            "source_uri": spec.url,
            "provider": spec.provider,
            "dataset_version": spec.version,
            "format": spec.format,
            "rights": spec.rights,
            "processing_level": spec.level,
            "expected_sha256": spec.expected_sha256,
        }
        if any(record.get(key) != value for key, value in expected.items()):
            raise IntegrityError("Native acquisition receipt does not match its queued request")
        if not 1 <= record["byte_size"] <= spec.max_bytes:
            raise IntegrityError("Native acquisition exceeded its queued payload limit")

    def _committed_receipts(self, jobs: dict[str, Request]) -> dict[str, str]:
        """Recover crash window between manifest publication and the SQLite commit."""
        result = {}
        if not jobs:
            return result
        for path in (self.vault.root / "manifests").glob("*/*"):
            address = path.parent.name + path.name
            if not SHA256.fullmatch(address):
                continue
            # Manifest corruption is an integrity failure, not a reason to resubmit.
            record = self.vault.manifest(address)
            job_id = record.get("acquisition_id")
            if job_id not in jobs:
                continue
            self._verify_receipt(address, job_id, jobs[job_id])
            if job_id in result and result[job_id] != address:
                raise IntegrityError("More than one committed receipt for the same job")
            result[job_id] = address
        return result

    @staticmethod
    def _complete(db, job_id, address):
        with db:
            updated = db.execute(
                """UPDATE acquisition_job SET state='completed',manifest=?,
                error=NULL,changed_at=CURRENT_TIMESTAMP WHERE id=? AND state IN ('queued','running')""",
                (address, job_id),
            )
            if updated.rowcount != 1:
                raise IntegrityError("Queue completion state changed unexpectedly")

    def run(
        self,
        harvester: Path,
        quota_bytes: int,
        limit: int = 100,
        ca_file: Path | None = None,
        concurrency: int = 4,
        per_host: int = 2,
    ) -> list[dict]:
        if (
            not 1 <= quota_bytes <= 2**63 - 1
            or not 1 <= limit <= 1000
            or not 1 <= concurrency <= 16
            or not 1 <= per_host <= 4
        ):
            raise ValueError("Invalid queue run limits")
        binary = harvester.resolve()
        if not binary.is_file() or not os.access(binary, os.X_OK):
            raise ValueError("Build the native Harvester before running the queue")
        results = []
        with self._locked() as lock_fd, self._db() as db:
            # A running job is recoverable once this process owns the inherited lock.
            # Also recover queued jobs that were explicitly retried after a crash.
            rows = list(
                db.execute("""SELECT id,spec_json,request_hash,state,attempts FROM acquisition_job
                    WHERE state IN ('queued','running') ORDER BY created_at,rowid""")
            )
            specs = {row["id"]: Request(**json.loads(row["spec_json"])) for row in rows}
            for row in rows:
                spec = specs[row["id"]]
                spec.validate()
                if hashlib.sha256(canonical(asdict(spec))).hexdigest() != row["request_hash"]:
                    raise IntegrityError("Durable job request checksum mismatch")
            # Fresh queue IDs cannot have a receipt. Only interrupted/retried
            # jobs need the recovery scan.
            completed = self._committed_receipts(
                {row["id"]: specs[row["id"]] for row in rows if row["attempts"] > 0}
            )
            for job_id, address in completed.items():
                self._complete(db, job_id, address)
                results.append(
                    {"id": job_id, "state": "completed", "manifest": address, "recovered": True}
                )
            with db:
                db.execute("""UPDATE acquisition_job SET state='queued',
                    changed_at=CURRENT_TIMESTAMP WHERE state='running'""")
            selected = [row["id"] for row in rows if row["id"] not in completed][:limit]
            if not selected:
                return results
            with db:
                for job_id in selected:
                    db.execute(
                        """UPDATE acquisition_job SET state='running', attempts=attempts+1,
                        error=NULL,changed_at=CURRENT_TIMESTAMP WHERE id=? AND state='queued'""",
                        (job_id,),
                    )
            command = [
                str(binary),
                "--vault",
                str(self.vault.root.resolve()),
                "--batch-stdin",
                "--quota-bytes",
                str(quota_bytes),
                "--concurrency",
                str(concurrency),
                "--per-host",
                str(per_host),
            ]
            if ca_file is not None:
                command += ["--ca-file", str(ca_file.resolve())]
            batch = []
            for job_id in selected:
                spec = specs[job_id]
                batch.append(
                    "\t".join(
                        (
                            job_id,
                            spec.url,
                            spec.provider,
                            spec.version,
                            spec.format,
                            spec.rights,
                            spec.level,
                            str(spec.max_bytes),
                            spec.expected_sha256 or "",
                        )
                    )
                )
            outputs = {}
            process_error = ""
            try:
                # The inherited flock covers every simultaneous transfer even
                # when the parent scheduler is killed.
                process = subprocess.run(
                    command,
                    input="\n".join(batch) + "\n",
                    capture_output=True,
                    text=True,
                    pass_fds=(lock_fd,),
                    check=False,
                )
                process_error = process.stderr.strip() or f"Native exit {process.returncode}"
                for line in process.stdout.splitlines():
                    fields = line.split("\t", 2)
                    if (
                        len(fields) != 3
                        or fields[0] not in selected
                        or fields[0] in outputs
                        or fields[1] not in ("completed", "failed")
                    ):
                        raise IntegrityError("Unexpected native batch receipt")
                    outputs[fields[0]] = fields[1:]
            except OSError as exc:
                process_error = str(exc)

            # A batch can produce zero, some, or all results before a process
            # failure. Verify actual published receipts before changing states.
            for job_id, (state, value) in outputs.items():
                if state == "completed":
                    self._verify_receipt(value, job_id, specs[job_id])
            unresolved = {
                job_id: specs[job_id]
                for job_id in selected
                if job_id not in outputs or outputs[job_id][0] != "completed"
            }
            recovered = self._committed_receipts(unresolved)
            for job_id in selected:
                if job_id in recovered:
                    address = recovered[job_id]
                    self._complete(db, job_id, address)
                    results.append(
                        {"id": job_id, "state": "completed", "manifest": address, "recovered": True}
                    )
                elif job_id in outputs and outputs[job_id][0] == "completed":
                    address = outputs[job_id][1]
                    self._complete(db, job_id, address)
                    results.append({"id": job_id, "state": "completed", "manifest": address})
                else:
                    error = (outputs[job_id][1] if job_id in outputs else process_error)[:4096]
                    with db:
                        db.execute(
                            """UPDATE acquisition_job SET state='failed',error=?,
                            changed_at=CURRENT_TIMESTAMP WHERE id=? AND state='running'""",
                            (error, job_id),
                        )
                    results.append({"id": job_id, "state": "failed", "error": error})
        return results
