"""Immutable, content-addressed local storage. No server or account required."""
from __future__ import annotations

import hashlib
import json
import os
import re
from urllib.parse import urlsplit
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
        if value.get("schema") == "terramind.analysis.v1":
            candidates=value.get("candidates")
            if (not isinstance(value.get("algorithm"),str)
                    or not isinstance(value.get("parameters"),dict)
                    or not isinstance(value.get("counts"),dict)
                    or not isinstance(value.get("input_snapshot"),str)
                    or not SHA256.fullmatch(value["input_snapshot"])
                    or not isinstance(candidates,dict)
                    or not isinstance(candidates.get("sha256"),str)
                    or not SHA256.fullmatch(candidates["sha256"])
                    or type(candidates.get("count")) is not int or candidates["count"]<0):
                raise IntegrityError("Invalid analysis manifest")
            return
        if value.get("schema") == "terramind.catalog.v1":
            pages=value.get("pages")
            index=value.get("index")
            if (value.get("provider") not in ("nasa","copernicus") or value.get("catalog_only") is not True
                    or not isinstance(value.get("query"),dict)
                    or not isinstance(pages,list) or not 1<=len(pages)<=100
                    or not all(isinstance(ref,str) and SHA256.fullmatch(ref) for ref in pages)
                    or not isinstance(index,dict) or not isinstance(index.get("sha256"),str)
                    or not SHA256.fullmatch(index["sha256"]) or type(index.get("count")) is not int
                    or not 0<=index["count"]<=1000):
                raise IntegrityError("Invalid bounded catalog manifest")
            return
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
        if value["schema"] == "terramind.analysis.v1":
            yield value["candidates"]["sha256"]
            return
        if value["schema"] == "terramind.catalog.v1":
            yield value["index"]["sha256"]
            return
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
        if manifest["schema"] == "terramind.analysis.v1":
            source=self.manifest(manifest["input_snapshot"])
            if source["schema"]!="terramind.snapshot.v1":
                raise IntegrityError("Analysis input is not an observation snapshot")
            self.verify(manifest["input_snapshot"])
        if manifest["schema"] == "terramind.catalog.v1":
            provider="NASA-CMR" if manifest["provider"]=="nasa" else "Copernicus-CDSE"
            authority,path=(("cmr.earthdata.nasa.gov","/search/granules.json")
                            if manifest["provider"]=="nasa" else
                            ("catalogue.dataspace.copernicus.eu","/odata/v1/Products"))
            if self.verify_blob(manifest["index"]["sha256"])>32*1024*1024:
                raise IntegrityError("Catalog index exceeds size bound")
            index=json.loads(self.get(manifest["index"]["sha256"]))
            if not isinstance(index,list) or len(index)!=manifest["index"]["count"]:
                raise IntegrityError("Catalog index count mismatch")
            for ref in manifest["pages"]:
                page=self.manifest(ref)
                if (page["schema"]!="terramind.acquisition.v1" or page["provider"]!=provider
                        or page["processing_level"]!="catalog-metadata" or page["origin"]!="https"
                        or self.verify_blob(page["sha256"])!=page["byte_size"]):
                    raise IntegrityError("Catalog page provenance mismatch")
                url=urlsplit(page["source_uri"])
                if url.scheme!="https" or url.netloc!=authority or url.path!=path or url.fragment:
                    raise IntegrityError("Catalog page URL mismatch")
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
