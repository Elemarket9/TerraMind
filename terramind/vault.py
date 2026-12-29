"""Immutable, content-addressed local storage. No server or account required."""
from __future__ import annotations

import hashlib
import json
import os
import re
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

SHA256 = re.compile(r"[0-9a-f]{64}")


def canonical(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, ensure_ascii=False,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class IntegrityError(ValueError):
    pass


class Vault:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _path(self, kind: str, hash_: str) -> Path:
        if not SHA256.fullmatch(hash_):
            raise ValueError("Invalid SHA-256 address")
        return self.root / kind / hash_[:2] / hash_[2:]

    @contextmanager
    def _writer(self):
        """Coordinate POSIX writers with the native Harvester's exclusive lock."""
        self.root.mkdir(parents=True, exist_ok=True)
        if os.name != "posix":
            # The first native Harvester supports POSIX only.
            yield
            return
        import fcntl
        fd = os.open(self.root / ".writer.lock",
                     os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise IntegrityError("Vault already has a writer; retry after acquisition") from exc
            yield
        finally:
            os.close(fd)

    def _write(self, kind: str, payload: bytes) -> str:
        with self._writer():
            return self._write_locked(kind, payload)

    def _write_locked(self, kind: str, payload: bytes) -> str:
        address = digest(payload)
        path = self._path(kind, address)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            # A same-directory temporary file and atomic hard-link prevent a
            # competing process or interruption from publishing partial content.
            with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                temp = Path(tmp.name)
                try:
                    tmp.write(payload)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                except BaseException:
                    temp.unlink(missing_ok=True)
                    raise
            try:
                try:
                    os.link(temp, path)
                except FileExistsError:
                    pass
                if os.name == "posix":
                    fd = os.open(path.parent, os.O_RDONLY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
            finally:
                temp.unlink(missing_ok=True)
        if self._read(kind, address) != payload:
            raise IntegrityError("Hash collision or content mismatch")
        return address

    def _read(self, kind: str, address: str) -> bytes:
        payload = self._path(kind, address).read_bytes()
        if digest(payload) != address:
            raise IntegrityError(f"Corrupted {kind}: {address}")
        return payload

    def put(self, payload: bytes) -> str:
        return self._write("objects", payload)

    def get(self, address: str) -> bytes:
        return self._read("objects", address)

    def publish_manifest(self, value: dict) -> str:
        self._validate_manifest(value)
        for address in self._references(value):
            size = self.verify_blob(address)
            if value["schema"] == "terramind.acquisition.v1" and size != value["byte_size"]:
                raise IntegrityError("Acquisition byte size mismatch")
        return self._write("manifests", canonical(value))

    @staticmethod
    def _validate_manifest(value: dict) -> None:
        if not isinstance(value, dict):
            raise IntegrityError("Manifest must be an object")
        if value.get("schema") == "terramind.acquisition.v1":
            fields = ("acquired_at", "acquisition_id", "content_type",
                      "dataset_version", "etag", "format", "last_modified",
                      "metadata_origin", "origin", "processing_level", "provider",
                      "rights", "sha256", "source_uri", "started_at")
            if not all(isinstance(value.get(key), str) for key in fields):
                raise IntegrityError("Incomplete acquisition metadata")
            if not re.fullmatch(r"[0-9a-f]{32}", value["acquisition_id"]):
                raise IntegrityError("Invalid acquisition ID")
            for key in ("started_at", "acquired_at"):
                try:
                    datetime.strptime(value[key], "%Y-%m-%dT%H:%M:%SZ")
                except ValueError as exc:
                    raise IntegrityError("Invalid acquisition timestamp") from exc
            if value["started_at"] > value["acquired_at"]:
                raise IntegrityError("Reversed acquisition timestamps")
            if not SHA256.fullmatch(value["sha256"]):
                raise IntegrityError("Invalid acquisition address")
            if (type(value.get("byte_size")) is not int or value["byte_size"] <= 0
                    or value["byte_size"] > 2**63 - 1):
                raise IntegrityError("Invalid acquisition size")
            if value["origin"] not in ("local_file", "https"):
                raise IntegrityError("Unknown acquisition origin")
            if value["metadata_origin"] != "operator_supplied":
                raise IntegrityError("Unknown metadata origin")
            if value["origin"] == "https" and not value["source_uri"].startswith("https://"):
                raise IntegrityError("Invalid remote acquisition origin")
            if "expected_sha256" not in value:
                raise IntegrityError("Missing checksum provenance")
            expected = value["expected_sha256"]
            if expected is not None and expected != value["sha256"]:
                raise IntegrityError("Expected checksum mismatch")
            return
        if value.get("schema") != "terramind.snapshot.v1":
            raise IntegrityError("Unknown manifest format")
        inputs = value.get("inputs")
        output = value.get("observations")
        if not isinstance(inputs, dict) or not inputs or not isinstance(output, dict):
            raise IntegrityError("Incomplete snapshot")
        if not all(isinstance(record, dict) and isinstance(record.get("sha256"), str)
                   for record in [*inputs.values(), output]):
            raise IntegrityError("Invalid content references")

    @staticmethod
    def _references(value: dict):
        if value["schema"] == "terramind.acquisition.v1":
            yield value["sha256"]
            return
        for record in value["inputs"].values():
            yield record["sha256"]
        yield value["observations"]["sha256"]

    def manifest(self, address: str) -> dict:
        result = json.loads(self._read("manifests", address))
        self._validate_manifest(result)
        return result

    def verify(self, address: str) -> dict:
        manifest = self.manifest(address)
        for ref in self._references(manifest):
            size = self.verify_blob(ref)
            if (manifest["schema"] == "terramind.acquisition.v1"
                    and size != manifest["byte_size"]):
                raise IntegrityError("Acquisition byte size mismatch")
        if manifest["schema"] == "terramind.snapshot.v1" and (
            (manifest.get("origin") == "noaa_harvester") != ("acquisitions" in manifest)
        ):
            raise IntegrityError("Missing or inconsistent native provenance")
        if manifest["schema"] == "terramind.snapshot.v1" and "acquisitions" in manifest:
            acquisitions = manifest["acquisitions"]
            if (not isinstance(acquisitions, dict)
                    or acquisitions.keys() != {"stations", "daily", "version", "version_after"}):
                raise IntegrityError("Invalid native acquisition references")
            records = {}
            for name, ref in acquisitions.items():
                record = self.manifest(ref)
                if record["schema"] != "terramind.acquisition.v1":
                    raise IntegrityError("Expected native acquisition manifest")
                size = self.verify_blob(record["sha256"])
                source = "version" if name == "version_after" else name
                if (size != record["byte_size"] or record["origin"] != "https"
                        or manifest["inputs"][source]["reference_url"] != record["source_uri"]
                        or manifest["inputs"][source]["sha256"] != record["sha256"]):
                    raise IntegrityError("Native input provenance mismatch")
                records[name] = record
            if acquisitions["version"] == acquisitions["version_after"]:
                raise IntegrityError("Independent version acquisitions required")
            for name in ("stations", "daily"):
                if not records["version"]["acquired_at"] <= records[name]["started_at"] <= records[name]["acquired_at"] <= records["version_after"]["started_at"]:
                    raise IntegrityError("Version acquisitions do not bracket the source inputs")
        return manifest

    def verify_blob(self, address: str) -> int:
        """Verify large native inputs without reading the entire object into RAM."""
        checksum = hashlib.sha256()
        size = 0
        with self._path("objects", address).open("rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                checksum.update(chunk)
                size += len(chunk)
        if checksum.hexdigest() != address:
            raise IntegrityError(f"Corrupted objects: {address}")
        return size
