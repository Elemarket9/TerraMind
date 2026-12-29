"""Immutable, content-addressed local storage. No server or account required."""
from __future__ import annotations

import hashlib
import json
import os
import re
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

    def _write(self, kind: str, payload: bytes) -> str:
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
            self.get(address)
        return self._write("manifests", canonical(value))

    @staticmethod
    def _validate_manifest(value: dict) -> None:
        if value.get("schema") != "terramind.snapshot.v1":
            raise IntegrityError("Unknown snapshot format")
        inputs = value.get("inputs")
        output = value.get("observations")
        if not isinstance(inputs, dict) or not inputs or not isinstance(output, dict):
            raise IntegrityError("Incomplete snapshot")
        if not all(isinstance(record, dict) and isinstance(record.get("sha256"), str)
                   for record in [*inputs.values(), output]):
            raise IntegrityError("Invalid content references")

    @staticmethod
    def _references(value: dict):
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
            self.get(ref)
        return manifest
