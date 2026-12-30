"""Immutable, content-addressed local storage. No server or account required."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

SHA256 = re.compile(r"[0-9a-f]{64}")


def canonical(value: object) -> bytes:
    return (
        json.dumps(
            value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        )
        + "\n"
    ).encode("utf-8")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class IntegrityError(ValueError):
    pass


class VaultBusyError(IntegrityError):
    """A concurrent writer owns the Vault; retry without discarding source state."""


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

        fd = os.open(self.root / ".writer.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise VaultBusyError("Vault already has a writer; retry after acquisition") from exc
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

    def publish_bounded_acquisition(self, payload: bytes, value: dict, max_total_bytes: int) -> str:
        """Publish bytes and their manifest under one capacity-checked writer lock.

        The pre-download estimate is not a reservation. Recheck the actual
        storage increase while holding the same lock as other Vault writers.
        This bounds this acquisition's commit, not subsequent unrelated writes.
        """
        self._validate_manifest(value)
        if (
            value["schema"] != "terramind.acquisition.v1"
            or value["sha256"] != digest(payload)
            or value["byte_size"] != len(payload)
            or type(max_total_bytes) is not int
            or max_total_bytes <= 0
        ):
            raise IntegrityError("Invalid bounded acquisition")
        encoded = canonical(value)
        with self._writer():
            used = sum(
                (Path(directory) / name).stat().st_size
                for directory, _, names in os.walk(self.root, followlinks=False)
                for name in names
                if not (Path(directory) / name).is_symlink()
            )
            additional = sum(
                len(data)
                for kind, data in (("objects", payload), ("manifests", encoded))
                if not self._path(kind, digest(data)).exists()
            )
            if (
                used + additional > max_total_bytes
                or shutil.disk_usage(self.root).free < additional
            ):
                raise ValueError("Vault archive capacity exhausted; preserve prior data")
            self._write_locked("objects", payload)
            return self._write_locked("manifests", encoded)

    @staticmethod
    def _validate_array(descriptor):
        sizes = {
            "|i1": 1,
            "|u1": 1,
            "<i2": 2,
            "<u2": 2,
            "<i4": 4,
            "<u4": 4,
            "<i8": 8,
            "<u8": 8,
            "<f4": 4,
            "<f8": 8,
        }
        if (
            not isinstance(descriptor, dict)
            or not isinstance(descriptor.get("sha256"), str)
            or not SHA256.fullmatch(descriptor["sha256"])
            or descriptor.get("dtype") not in sizes
            or descriptor.get("order") != "C"
            or not isinstance(descriptor.get("shape"), list)
            or not 1 <= len(descriptor["shape"]) <= 2
            or not all(type(n) is int and 1 <= n <= 4_000_000 for n in descriptor["shape"])
        ):
            raise IntegrityError("Invalid scientific array descriptor")
        count = math.prod(descriptor["shape"])
        if (
            count > 4_000_000
            or type(descriptor.get("byte_size")) is not int
            or descriptor["byte_size"] != count * sizes[descriptor["dtype"]]
        ):
            raise IntegrityError("Scientific array size or pixel cap mismatch")

    @staticmethod
    def _validate_manifest(value: dict) -> None:
        if not isinstance(value, dict):
            raise IntegrityError("Manifest must be an object")
        if value.get("schema") in ("terramind.coverage-plan.v1", "terramind.coverage-report.v1"):
            from .coverage import validate

            validate(value)
            return
        if value.get("schema") in (
            "terramind.sentinel-raster.v1",
            "terramind.sentinel-raster-analysis.v1",
        ):
            from . import sentinel_raster

            sentinel_raster.validate(value)
            return
        if value.get("schema") == "terramind.sentinel-netcdf.v1":
            from . import sentinel_netcdf

            sentinel_netcdf.validate(value)
            return
        if value.get("schema") == "terramind.sentinel-pod.v1":
            from . import sentinel_pod

            sentinel_pod.validate(value)
            return
        if isinstance(value.get("schema"), str) and value["schema"].startswith(
            "terramind.research-cycle-"
        ):
            from .research_cycle import validate

            validate(value)
            return
        if isinstance(value.get("schema"), str) and value["schema"].startswith(
            "terramind.online-research-"
        ):
            from .online_research import validate

            validate(value)
            return
        if value.get("schema") in ("terramind.bio-discovery.v1", "terramind.bio-discovery.v2"):
            from .bio_discovery import validate

            validate(value)
            return
        if value.get("schema") in ("terramind.planet-catalog.v1", "terramind.planet-screen.v1"):
            from .planet_catalog import validate

            validate(value)
            return
        if isinstance(value.get("schema"), str) and value["schema"].startswith(
            "terramind.bio-lab-"
        ):
            from .bio_lab import validate

            validate(value)
            return
        if value.get("schema") == "terramind.biodiversity-record-count.v1":
            from .biodiversity_records import validate

            validate(value)
            return
        if value.get("schema") == "terramind.usgs-earthquakes.v1":
            from .earthquakes import validate

            validate(value)
            return
        if value.get("schema") == "terramind.eagle-eye-tess.v1":
            from .eagle_eye_tess import validate

            validate(value)
            return
        if value.get("schema") == "terramind.eagle-eye-tile.v1":
            from .eagle_eye_tile import validate

            validate(value)
            return
        if value.get("schema") == "terramind.eagle-eye-sky.v1":
            from .eagle_eye_sky import validate

            validate(value)
            return
        if value.get("schema") in (
            "terramind.eagle-followup-plan.v1",
            "terramind.eagle-followup-report.v1",
        ):
            from .eagle_followup import validate

            validate(value)
            return
        if value.get("schema") in ("terramind.eagle-eye-plan.v1", "terramind.eagle-eye-report.v1"):
            from .eagle_eye import validate

            validate(value)
            return
        if value.get("schema") == "terramind.live-empirical-report.v1":
            from .live_empirical import validate

            validate(value)
            return
        if value.get("schema") == "terramind.ocean-water-level.v1":
            from .ocean_observations import validate

            validate(value)
            return
        if value.get("schema") == "terramind.ocean-sst-summary.v1":
            from .ocean import validate

            validate(value)
            return
        if isinstance(value.get("schema"), str) and value["schema"].startswith(
            "terramind.transfer-"
        ):
            from .transfer import validate

            validate(value)
            return
        if isinstance(value.get("schema"), str) and (
            value["schema"] == "terramind.world.v1"
            or value["schema"].startswith("terramind.world-")
        ):
            from .worlds import validate

            validate(value)
            return
        if isinstance(value.get("schema"), str) and value["schema"].startswith(
            "terramind.invention-"
        ):
            from .invention import validate_manifest

            validate_manifest(value)
            return
        if value.get("schema") in ("terramind.raster.v1", "terramind.raster-analysis.v1"):
            arrays = value.get("arrays")
            if not isinstance(arrays, dict) or not arrays or len(arrays) > 16:
                raise IntegrityError("Invalid scientific array set")
            for item in arrays.values():
                Vault._validate_array(item)
            if value["schema"] == "terramind.raster.v1":
                required = {"Rad", "DQF", "x", "y", "radiance", "usable", "x_radians", "y_radians"}
                if (
                    arrays.keys() != required
                    or not isinstance(value.get("source_acquisition"), str)
                    or not SHA256.fullmatch(value["source_acquisition"])
                    or not isinstance(value.get("grid"), dict)
                    or not isinstance(value.get("grid_identity"), str)
                    or digest(canonical(value["grid"])) != value["grid_identity"]
                ):
                    raise IntegrityError("Invalid native raster manifest")
                shape = arrays["radiance"]["shape"]
                if len(shape) != 2 or any(
                    arrays[key]["shape"] != shape for key in ("Rad", "DQF", "usable")
                ):
                    raise IntegrityError("Native raster array shape mismatch")
                if (
                    value["grid"].get("shape") != shape
                    or value["grid"].get("x") != arrays["x_radians"]["sha256"]
                    or value["grid"].get("y") != arrays["y_radians"]["sha256"]
                ):
                    raise IntegrityError("Grid identity does not bind native coordinate arrays")
                if (
                    arrays["x_radians"]["shape"] != [shape[1]]
                    or arrays["y_radians"]["shape"] != [shape[0]]
                    or arrays["x"]["shape"] != [shape[1]]
                    or arrays["y"]["shape"] != [shape[0]]
                    or arrays["radiance"]["dtype"] != "<f8"
                    or arrays["usable"]["dtype"] != "|u1"
                ):
                    raise IntegrityError("Native raster coordinate or dtype mismatch")
            else:
                required = {
                    "eligible",
                    "candidate",
                    "support_count",
                    "baseline_median",
                    "baseline_mad",
                    "deviation",
                }
                refs = value.get("history")
                if (
                    arrays.keys() != required
                    or not isinstance(refs, list)
                    or not 2 <= len(refs) <= 16
                    or not all(isinstance(x, str) and SHA256.fullmatch(x) for x in refs)
                    or len(set(refs)) != len(refs)
                    or not isinstance(value.get("target"), str)
                    or not SHA256.fullmatch(value["target"])
                    or value["target"] in refs
                ):
                    raise IntegrityError("Invalid raster analysis manifest")
                shapes = [x["shape"] for x in arrays.values()]
                if len(shapes[0]) != 2 or any(x != shapes[0] for x in shapes):
                    raise IntegrityError("Raster analysis array shape mismatch")
            return
        if value.get("schema") in (
            "terramind.wild-dream.v1",
            "terramind.wild-screen.v1",
            "terramind.wild-confirmation.v1",
        ):
            kind = value["schema"]
            algo = {
                "terramind.wild-dream.v1": "dream.wide-search.v1",
                "terramind.wild-screen.v1": "challenger.cold-screen.v1",
                "terramind.wild-confirmation.v1": "challenger.cold-confirm.v1",
            }[kind]
            if kind == "terramind.wild-confirmation.v1":
                holdouts = value.get("holdouts")
                if not isinstance(holdouts, list) or not 1 <= len(holdouts) <= 8:
                    raise IntegrityError("Invalid wide DREAM holdouts")
                refs = [value.get("screen"), *holdouts]
            else:
                refs = [value.get("training" if kind == "terramind.wild-dream.v1" else "proposal")]
                desc = value.get("trace" if kind == "terramind.wild-dream.v1" else "rows")
                if (
                    not isinstance(desc, dict)
                    or not isinstance(desc.get("sha256"), str)
                    or not SHA256.fullmatch(desc["sha256"])
                    or type(desc.get("count")) is not int
                    or not 0 <= desc["count"] <= 5000
                ):
                    raise IntegrityError("Invalid wide DREAM evidence")
            if (
                value.get("algorithm") != algo
                or not all(isinstance(r, str) and SHA256.fullmatch(r) for r in refs)
                or len(set(refs)) != len(refs)
            ):
                raise IntegrityError("Invalid wide DREAM manifest")
            return
        if value.get("schema") == "terramind.evolution-assessment.v1":
            rows = value.get("rows")
            refs = [value.get(k) for k in ("incumbent", "candidate", "source")]
            if (
                value.get("algorithm") != "evolution.forecast-comparison.v1"
                or not isinstance(rows, dict)
                or not isinstance(rows.get("sha256"), str)
                or not SHA256.fullmatch(rows["sha256"])
                or type(rows.get("count")) is not int
                or not 0 <= rows["count"] <= 100000
                or not all(isinstance(r, str) and SHA256.fullmatch(r) for r in refs)
                or len(set(refs)) != 3
                or value.get("verdict")
                not in ("eligible_research_promotion", "reject", "insufficient_evidence")
            ):
                raise IntegrityError("Invalid EVOLUTION assessment")
            return
        if value.get("schema") == "terramind.evolution-event.v1":
            if (
                value.get("algorithm") != "evolution.registry-event.v1"
                or type(value.get("sequence")) is not int
                or value["sequence"] < 1
                or value.get("action") not in ("initialize", "promote", "reject", "rollback")
                or not isinstance(value.get("active"), str)
                or not SHA256.fullmatch(value["active"])
                or any(
                    r is not None and (not isinstance(r, str) or not SHA256.fullmatch(r))
                    for r in [
                        value.get(k)
                        for k in ("previous", "previous_active", "assessment", "candidate")
                    ]
                )
                or value.get("scope") != "local research model only"
            ):
                raise IntegrityError("Invalid EVOLUTION research event")
            return
        if value.get("schema") in (
            "terramind.symbolic-proposal.v1",
            "terramind.symbolic-challenge.v1",
        ):
            proposal = value["schema"] == "terramind.symbolic-proposal.v1"
            desc = value.get("search_trace" if proposal else "rows")
            refs = value.get("inputs") if proposal else [value.get("proposal")]
            if (
                not isinstance(desc, dict)
                or not isinstance(desc.get("sha256"), str)
                or not SHA256.fullmatch(desc["sha256"])
                or type(desc.get("count")) is not int
                or not 0 <= desc["count"] <= 100000
                or not isinstance(refs, list)
                or len(refs) != (2 if proposal else 1)
                or not all(isinstance(r, str) and SHA256.fullmatch(r) for r in refs)
                or value.get("algorithm")
                != (
                    "genesis.symbolic-regression.v1"
                    if proposal
                    else "challenger.symbolic-holdout.v1"
                )
            ):
                raise IntegrityError("Invalid symbolic research manifest")
            return
        if value.get("schema") in (
            "terramind.oracle-model.v1",
            "terramind.oracle-evaluation.v1",
            "terramind.oracle-issuance.v1",
            "terramind.oracle-resolution.v1",
        ):
            kind = value["schema"]
            algo = {
                "terramind.oracle-model.v1": "oracle.daily-forecast.v1",
                "terramind.oracle-evaluation.v1": "oracle.historical-evaluation.v1",
                "terramind.oracle-issuance.v1": "oracle.forecast-issuance.v1",
                "terramind.oracle-resolution.v1": "oracle.forecast-resolution.v1",
            }[kind]
            refs = [value.get("source")]
            if kind != "terramind.oracle-model.v1":
                refs.append(
                    value.get("issuance" if kind == "terramind.oracle-resolution.v1" else "model")
                )
            if value.get("algorithm") != algo or not all(
                isinstance(r, str) and SHA256.fullmatch(r) for r in refs
            ):
                raise IntegrityError("Invalid ORACLE manifest identity")
            if kind in ("terramind.oracle-model.v1", "terramind.oracle-evaluation.v1"):
                desc = value.get("audit" if kind == "terramind.oracle-model.v1" else "rows")
                if (
                    not isinstance(desc, dict)
                    or not isinstance(desc.get("sha256"), str)
                    or not SHA256.fullmatch(desc["sha256"])
                    or type(desc.get("count")) is not int
                    or not 0 <= desc["count"] <= 500000
                ):
                    raise IntegrityError("Invalid ORACLE evidence descriptor")
            return
        if value.get("schema") in ("terramind.dream-proposal.v1", "terramind.dream-challenge.v1"):
            proposal = value["schema"] == "terramind.dream-proposal.v1"
            rows = value.get("periodogram" if proposal else "predictions")
            holdouts = value.get("holdouts")
            if not proposal and (not isinstance(holdouts, list) or not 1 <= len(holdouts) <= 8):
                raise IntegrityError("Invalid DREAM holdouts")
            refs = [value.get("training")] if proposal else [value.get("proposal"), *holdouts]
            if (
                not isinstance(rows, dict)
                or not isinstance(rows.get("sha256"), str)
                or not SHA256.fullmatch(rows["sha256"])
                or type(rows.get("count")) is not int
                or not 0 <= rows["count"] <= 500000
                or not all(isinstance(r, str) and SHA256.fullmatch(r) for r in refs)
                or len(set(refs)) != len(refs)
                or value.get("algorithm")
                != ("dream.competing-photometry.v1" if proposal else "challenger.dream-holdout.v1")
            ):
                raise IntegrityError("Invalid DREAM research manifest")
            return
        if value.get("schema") in (
            "terramind.kepler.v1",
            "terramind.dimming-hypothesis.v1",
            "terramind.dimming-challenge.v1",
        ):
            kind = value["schema"]
            descriptor = value.get(
                {
                    "terramind.kepler.v1": "rows",
                    "terramind.dimming-hypothesis.v1": "periodogram",
                    "terramind.dimming-challenge.v1": "events",
                }[kind]
            )
            if kind == "terramind.dimming-challenge.v1":
                holdouts = value.get("holdouts")
                if not isinstance(holdouts, list) or not 1 <= len(holdouts) <= 8:
                    raise IntegrityError("Invalid astronomical holdouts")
                refs = [value.get("hypothesis"), *holdouts]
            else:
                refs = [
                    value.get("source_acquisition" if kind == "terramind.kepler.v1" else "training")
                ]
                if kind == "terramind.kepler.v1" and value.get("mirror_acquisition") is not None:
                    refs.append(value["mirror_acquisition"])
            if (
                not isinstance(descriptor, dict)
                or not isinstance(descriptor.get("sha256"), str)
                or not SHA256.fullmatch(descriptor["sha256"])
                or type(descriptor.get("count")) is not int
                or not 0 <= descriptor["count"] <= 100000
                or not all(isinstance(r, str) and SHA256.fullmatch(r) for r in refs)
                or len(set(refs)) != len(refs)
                or value.get("algorithm")
                != {
                    "terramind.kepler.v1": "barsack.kepler-lightcurve.v1",
                    "terramind.dimming-hypothesis.v1": "genesis.periodic-dimming.v1",
                    "terramind.dimming-challenge.v1": "challenger.frozen-ephemeris.v1",
                }[kind]
            ):
                raise IntegrityError("Invalid astronomy manifest")
            return
        if value.get("schema") == "terramind.challenge-plan.v1":
            from .challenger import validate_plan

            validate_plan(value)
            return
        if value.get("schema") in ("terramind.daily-series.v1", "terramind.challenge-report.v1"):
            daily = value["schema"] == "terramind.daily-series.v1"
            descriptor = value.get("rows" if daily else "support_rows")
            inputs = value.get("inputs")
            if not daily and not isinstance(inputs, list):
                raise IntegrityError("Invalid challenge input references")
            refs = [value.get("source_acquisition")] if daily else [value.get("plan"), *inputs]
            if (
                not isinstance(descriptor, dict)
                or not isinstance(descriptor.get("sha256"), str)
                or not SHA256.fullmatch(descriptor["sha256"])
                or type(descriptor.get("count")) is not int
                or not 0 <= descriptor["count"] <= 100000
                or len(refs) != (1 if daily else 3)
                or not all(isinstance(x, str) and SHA256.fullmatch(x) for x in refs)
                or len(set(refs)) != len(refs)
                or value.get("algorithm")
                != ("barsack.solar-daily.v1" if daily else "challenger.daily-association.v1")
            ):
                raise IntegrityError("Invalid daily or challenge manifest")
            if not daily and value.get("verdict") not in (
                "insufficient_evidence",
                "criteria_not_met",
                "survives_registered_checks",
            ):
                raise IntegrityError("Invalid challenge verdict")
            return
        if value.get("schema") in ("terramind.lightning.v1", "terramind.scene-context.v1"):
            lightning = value["schema"] == "terramind.lightning.v1"
            rows = value.get("rows")
            groups = (
                [[value.get("source_acquisition")]]
                if lightning
                else [value.get("rasters"), value.get("lightning")]
            )
            bounds = [1] if lightning else [16, 60]
            if (
                not isinstance(rows, dict)
                or not isinstance(rows.get("sha256"), str)
                or not SHA256.fullmatch(rows["sha256"])
                or type(rows.get("count")) is not int
                or not 0 <= rows["count"] <= 6_000_000
                or any(
                    not isinstance(g, list)
                    or not 1 <= len(g) <= n
                    or not all(isinstance(r, str) and SHA256.fullmatch(r) for r in g)
                    or len(set(g)) != len(g)
                    for g, n in zip(groups, bounds)
                )
                or value.get("algorithm")
                != ("goes-glm-l2-flash.v1" if lightning else "barsack.glm-abi-scene-context.v1")
                or value.get("platform") not in ("G16", "G17", "G18", "G19")
            ):
                raise IntegrityError("Invalid GLM research manifest")
            return
        if value.get("schema") in ("terramind.temporal.v1", "terramind.association.v1"):
            temporal = value["schema"] == "terramind.temporal.v1"
            descriptor = value.get("rows" if temporal else "pairs")
            refs = [value.get("snapshot")] if temporal else value.get("inputs")
            if (
                not isinstance(refs, list)
                or len(refs) != (1 if temporal else 2)
                or not all(isinstance(x, str) and SHA256.fullmatch(x) for x in refs)
                or len(set(refs)) != len(refs)
                or not isinstance(descriptor, dict)
                or not isinstance(descriptor.get("sha256"), str)
                or not SHA256.fullmatch(descriptor["sha256"])
                or type(descriptor.get("count")) is not int
                or not 0 <= descriptor["count"] <= 500000
                or not isinstance(value.get("parameters"), dict)
                or value.get("algorithm")
                != (
                    "barsack.seasonal-multiscale.v1"
                    if temporal
                    else "barsack.matched-rank-holdout.v1"
                )
            ):
                raise IntegrityError("Invalid temporal research manifest")
            return
        if value.get("schema") == "terramind.analysis.v1":
            candidates = value.get("candidates")
            if (
                not isinstance(value.get("algorithm"), str)
                or not isinstance(value.get("parameters"), dict)
                or not isinstance(value.get("counts"), dict)
                or not isinstance(value.get("input_snapshot"), str)
                or not SHA256.fullmatch(value["input_snapshot"])
                or not isinstance(candidates, dict)
                or not isinstance(candidates.get("sha256"), str)
                or not SHA256.fullmatch(candidates["sha256"])
                or type(candidates.get("count")) is not int
                or candidates["count"] < 0
            ):
                raise IntegrityError("Invalid analysis manifest")
            return
        if value.get("schema") == "terramind.catalog.v1":
            pages = value.get("pages")
            index = value.get("index")
            if (
                value.get("provider") not in ("nasa", "copernicus", "goes")
                or value.get("catalog_only") is not True
                or not isinstance(value.get("query"), dict)
                or not isinstance(pages, list)
                or not 1 <= len(pages) <= 100
                or not all(isinstance(ref, str) and SHA256.fullmatch(ref) for ref in pages)
                or not isinstance(index, dict)
                or not isinstance(index.get("sha256"), str)
                or not SHA256.fullmatch(index["sha256"])
                or type(index.get("count")) is not int
                or not 0 <= index["count"] <= 1000
            ):
                raise IntegrityError("Invalid bounded catalog manifest")
            return
        if value.get("schema") == "terramind.acquisition.v1":
            fields = (
                "acquired_at",
                "acquisition_id",
                "content_type",
                "dataset_version",
                "etag",
                "format",
                "last_modified",
                "metadata_origin",
                "origin",
                "processing_level",
                "provider",
                "rights",
                "sha256",
                "source_uri",
                "started_at",
            )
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
            if (
                type(value.get("byte_size")) is not int
                or value["byte_size"] <= 0
                or value["byte_size"] > 2**63 - 1
            ):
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
        if not all(
            isinstance(record, dict) and isinstance(record.get("sha256"), str)
            for record in [*inputs.values(), output]
        ):
            raise IntegrityError("Invalid content references")

    @staticmethod
    def _references(value: dict):
        if value["schema"] in ("terramind.coverage-plan.v1", "terramind.coverage-report.v1"):
            from .coverage import blob_refs

            yield from blob_refs(value)
            return
        if value.get("schema") in (
            "terramind.sentinel-raster.v1",
            "terramind.sentinel-raster-analysis.v1",
        ):
            from . import sentinel_raster

            yield from sentinel_raster.blob_refs(value)
            return
        if value.get("schema") == "terramind.sentinel-netcdf.v1":
            from . import sentinel_netcdf

            yield from sentinel_netcdf.blob_refs(value)
            return
        if value.get("schema") == "terramind.sentinel-pod.v1":
            return
        if value["schema"].startswith(("terramind.online-research-", "terramind.research-cycle-")):
            return
        if value["schema"] in (
            "terramind.bio-discovery.v1",
            "terramind.bio-discovery.v2",
            "terramind.planet-catalog.v1",
            "terramind.planet-screen.v1",
        ):
            return
        if value["schema"].startswith("terramind.bio-lab-"):
            from .bio_lab import blob_refs

            yield from blob_refs(value)
            return
        if value["schema"] == "terramind.eagle-eye-tess.v1":
            return
        if value["schema"] == "terramind.eagle-eye-tile.v1":
            return
        if value["schema"] == "terramind.eagle-eye-sky.v1":
            from .eagle_eye_sky import blob_refs

            yield from blob_refs(value)
            return
        if value["schema"] in (
            "terramind.eagle-followup-plan.v1",
            "terramind.eagle-followup-report.v1",
        ):
            from .eagle_followup import blob_refs

            yield from blob_refs(value)
            return
        if value["schema"] in ("terramind.eagle-eye-plan.v1", "terramind.eagle-eye-report.v1"):
            from .eagle_eye import blob_refs

            yield from blob_refs(value)
            return
        if value["schema"] == "terramind.biodiversity-record-count.v1":
            return
        if value["schema"] == "terramind.ocean-water-level.v1":
            yield value["rows"]["sha256"]
            return
        if value["schema"] in (
            "terramind.ocean-sst-summary.v1",
            "terramind.usgs-earthquakes.v1",
            "terramind.live-empirical-report.v1",
        ):
            return
        if value["schema"].startswith("terramind.transfer-"):
            return
        if value["schema"] == "terramind.world.v1" or value["schema"].startswith(
            "terramind.world-"
        ):
            from .worlds import blob_refs

            yield from blob_refs(value)
            return
        if value["schema"].startswith("terramind.invention-"):
            from .invention import blob_refs

            yield from blob_refs(value)
            return
        if value["schema"] in ("terramind.raster.v1", "terramind.raster-analysis.v1"):
            for descriptor in value["arrays"].values():
                yield descriptor["sha256"]
            return
        if value["schema"] in (
            "terramind.wild-dream.v1",
            "terramind.wild-screen.v1",
            "terramind.wild-confirmation.v1",
        ):
            if value["schema"] != "terramind.wild-confirmation.v1":
                yield value["trace" if value["schema"] == "terramind.wild-dream.v1" else "rows"][
                    "sha256"
                ]
            return
        if value["schema"] == "terramind.evolution-assessment.v1":
            yield value["rows"]["sha256"]
            return
        if value["schema"] == "terramind.evolution-event.v1":
            return
        if value["schema"] in ("terramind.symbolic-proposal.v1", "terramind.symbolic-challenge.v1"):
            yield value[
                "search_trace" if value["schema"] == "terramind.symbolic-proposal.v1" else "rows"
            ]["sha256"]
            return
        if value["schema"] in (
            "terramind.oracle-model.v1",
            "terramind.oracle-evaluation.v1",
            "terramind.oracle-issuance.v1",
            "terramind.oracle-resolution.v1",
        ):
            if value["schema"] in ("terramind.oracle-model.v1", "terramind.oracle-evaluation.v1"):
                yield value["audit" if value["schema"] == "terramind.oracle-model.v1" else "rows"][
                    "sha256"
                ]
            return
        if value["schema"] in ("terramind.dream-proposal.v1", "terramind.dream-challenge.v1"):
            yield value[
                "periodogram" if value["schema"] == "terramind.dream-proposal.v1" else "predictions"
            ]["sha256"]
            return
        if value["schema"] in (
            "terramind.kepler.v1",
            "terramind.dimming-hypothesis.v1",
            "terramind.dimming-challenge.v1",
        ):
            yield value[
                {
                    "terramind.kepler.v1": "rows",
                    "terramind.dimming-hypothesis.v1": "periodogram",
                    "terramind.dimming-challenge.v1": "events",
                }[value["schema"]]
            ]["sha256"]
            return
        if value["schema"] == "terramind.challenge-plan.v1":
            return
        if value["schema"] in ("terramind.daily-series.v1", "terramind.challenge-report.v1"):
            yield value[
                "rows" if value["schema"] == "terramind.daily-series.v1" else "support_rows"
            ]["sha256"]
            return
        if value["schema"] in ("terramind.lightning.v1", "terramind.scene-context.v1"):
            yield value["rows"]["sha256"]
            return
        if value["schema"] in ("terramind.temporal.v1", "terramind.association.v1"):
            yield value["rows" if value["schema"] == "terramind.temporal.v1" else "pairs"]["sha256"]
            return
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
            if manifest["schema"] == "terramind.acquisition.v1" and size != manifest["byte_size"]:
                raise IntegrityError("Acquisition byte size mismatch")
        if manifest["schema"] in ("terramind.coverage-plan.v1", "terramind.coverage-report.v1"):
            from .coverage import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] == "terramind.acquisition.v1" and any(
            key.startswith("sentinel_") for key in manifest
        ):
            from .sentinel_source import verify_product_link

            verify_product_link(self, manifest)
        if manifest.get("schema") in (
            "terramind.sentinel-raster.v1",
            "terramind.sentinel-raster-analysis.v1",
        ):
            from . import sentinel_raster

            sentinel_raster.verify_links(self, manifest)
            return manifest
        if manifest.get("schema") == "terramind.sentinel-netcdf.v1":
            from . import sentinel_netcdf

            sentinel_netcdf.verify_links(self, manifest)
            return manifest
        if manifest.get("schema") == "terramind.sentinel-pod.v1":
            from . import sentinel_pod

            sentinel_pod.verify_links(self, manifest)
            return manifest
        if manifest["schema"].startswith("terramind.research-cycle-"):
            from .research_cycle import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"].startswith("terramind.online-research-"):
            from .online_research import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] in ("terramind.bio-discovery.v1", "terramind.bio-discovery.v2"):
            from .bio_discovery import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] in ("terramind.planet-catalog.v1", "terramind.planet-screen.v1"):
            from .planet_catalog import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"].startswith("terramind.bio-lab-"):
            from .bio_lab import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] == "terramind.biodiversity-record-count.v1":
            from .biodiversity_records import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] == "terramind.usgs-earthquakes.v1":
            from .earthquakes import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] == "terramind.eagle-eye-tess.v1":
            from .eagle_eye_tess import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] == "terramind.eagle-eye-tile.v1":
            from .eagle_eye_tile import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] == "terramind.eagle-eye-sky.v1":
            from .eagle_eye_sky import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] in (
            "terramind.eagle-followup-plan.v1",
            "terramind.eagle-followup-report.v1",
        ):
            from .eagle_followup import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] in ("terramind.eagle-eye-plan.v1", "terramind.eagle-eye-report.v1"):
            from .eagle_eye import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] == "terramind.live-empirical-report.v1":
            from .live_empirical import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] == "terramind.ocean-water-level.v1":
            from .ocean_observations import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] == "terramind.ocean-sst-summary.v1":
            from .ocean import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"].startswith("terramind.transfer-"):
            from .transfer import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] == "terramind.world.v1" or manifest["schema"].startswith(
            "terramind.world-"
        ):
            from .worlds import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"].startswith("terramind.invention-"):
            from .invention import verify_links

            verify_links(self, manifest)
            return manifest
        if manifest["schema"] in ("terramind.raster.v1", "terramind.raster-analysis.v1"):
            for descriptor in manifest["arrays"].values():
                if self.verify_blob(descriptor["sha256"]) != descriptor["byte_size"]:
                    raise IntegrityError("Scientific array bytes do not match descriptor")
            if manifest["schema"] == "terramind.raster.v1":
                record = self.manifest(manifest["source_acquisition"])
                if (
                    record["schema"] != "terramind.acquisition.v1"
                    or record["provider"] != "NOAA-GOES"
                ):
                    raise IntegrityError("Raster source acquisition mismatch")
                self.verify(manifest["source_acquisition"])
            else:
                for ref in [*manifest["history"], manifest["target"]]:
                    raster = self.manifest(ref)
                    if (
                        raster["schema"] != "terramind.raster.v1"
                        or raster["grid_identity"] != manifest.get("grid_identity")
                        or raster["arrays"]["radiance"]["shape"]
                        != manifest["arrays"]["candidate"]["shape"]
                    ):
                        raise IntegrityError("Analysis source or native grid mismatch")
                    self.verify(ref)
        if manifest["schema"] in (
            "terramind.wild-dream.v1",
            "terramind.wild-screen.v1",
            "terramind.wild-confirmation.v1",
        ):
            kind = manifest["schema"]
            if kind == "terramind.wild-confirmation.v1":
                refs = [
                    (manifest["screen"], "terramind.wild-screen.v1"),
                    *[(ref, "terramind.kepler.v1") for ref in manifest["holdouts"]],
                ]
            else:
                refs = (
                    [(manifest["training"], "terramind.kepler.v1")]
                    if kind == "terramind.wild-dream.v1"
                    else [(manifest["proposal"], "terramind.wild-dream.v1")]
                )
                desc = manifest["trace" if kind == "terramind.wild-dream.v1" else "rows"]
                if (
                    self.verify_blob(desc["sha256"]) > 64 * 1024 * 1024
                    or len(self.get(desc["sha256"]).splitlines()) != desc["count"]
                ):
                    raise IntegrityError("Wide DREAM trace count/bound mismatch")
            for ref, expected in refs:
                if self.manifest(ref)["schema"] != expected:
                    raise IntegrityError("Wide DREAM source provenance mismatch")
                self.verify(ref)
        if manifest["schema"] == "terramind.evolution-assessment.v1":
            desc = manifest["rows"]
            if (
                self.verify_blob(desc["sha256"]) > 64 * 1024 * 1024
                or len(self.get(desc["sha256"]).splitlines()) != desc["count"]
            ):
                raise IntegrityError("EVOLUTION evidence count/bound mismatch")
            for key in ("incumbent", "candidate", "source"):
                ref = manifest[key]
                s = self.manifest(ref)
                if s["schema"] not in (
                    ("terramind.daily-series.v1", "terramind.snapshot.v1")
                    if key == "source"
                    else ("terramind.oracle-model.v1",)
                ):
                    raise IntegrityError("EVOLUTION input provenance mismatch")
                self.verify(ref)
        if manifest["schema"] == "terramind.evolution-event.v1":
            for key in ("active", "previous_active", "candidate", "assessment", "previous"):
                ref = manifest.get(key)
                if ref is None:
                    continue
                expected = (
                    "terramind.evolution-event.v1"
                    if key == "previous"
                    else "terramind.evolution-assessment.v1"
                    if key == "assessment"
                    else "terramind.oracle-model.v1"
                )
                if self.manifest(ref)["schema"] != expected:
                    raise IntegrityError("EVOLUTION event reference mismatch")
                if key != "previous":
                    self.verify(ref)
        if manifest["schema"] in (
            "terramind.symbolic-proposal.v1",
            "terramind.symbolic-challenge.v1",
        ):
            proposal = manifest["schema"] == "terramind.symbolic-proposal.v1"
            desc = manifest["search_trace" if proposal else "rows"]
            if (
                self.verify_blob(desc["sha256"]) > 64 * 1024 * 1024
                or len(self.get(desc["sha256"]).splitlines()) != desc["count"]
            ):
                raise IntegrityError("Symbolic trace count/bound mismatch")
            for ref in manifest["inputs"] if proposal else [manifest["proposal"]]:
                s = self.manifest(ref)
                if s["schema"] not in (
                    ("terramind.daily-series.v1", "terramind.snapshot.v1")
                    if proposal
                    else ("terramind.symbolic-proposal.v1",)
                ):
                    raise IntegrityError("Symbolic input provenance mismatch")
                self.verify(ref)
        if manifest["schema"] in (
            "terramind.oracle-model.v1",
            "terramind.oracle-evaluation.v1",
            "terramind.oracle-issuance.v1",
            "terramind.oracle-resolution.v1",
        ):
            kind = manifest["schema"]
            if kind in ("terramind.oracle-model.v1", "terramind.oracle-evaluation.v1"):
                desc = manifest["audit" if kind == "terramind.oracle-model.v1" else "rows"]
                if (
                    self.verify_blob(desc["sha256"]) > 64 * 1024 * 1024
                    or len(self.get(desc["sha256"]).splitlines()) != desc["count"]
                ):
                    raise IntegrityError("ORACLE evidence bound/count mismatch")
            ref = manifest["source"]
            source = self.manifest(ref)
            if source["schema"] not in ("terramind.daily-series.v1", "terramind.snapshot.v1"):
                raise IntegrityError("ORACLE observation provenance mismatch")
            self.verify(ref)
            if kind != "terramind.oracle-model.v1":
                ref = manifest["issuance" if kind == "terramind.oracle-resolution.v1" else "model"]
                expected = (
                    "terramind.oracle-issuance.v1"
                    if kind == "terramind.oracle-resolution.v1"
                    else "terramind.oracle-model.v1"
                )
                if self.manifest(ref)["schema"] != expected:
                    raise IntegrityError("ORACLE model/issuance provenance mismatch")
                self.verify(ref)
        if manifest["schema"] in ("terramind.dream-proposal.v1", "terramind.dream-challenge.v1"):
            proposal = manifest["schema"] == "terramind.dream-proposal.v1"
            desc = manifest["periodogram" if proposal else "predictions"]
            if (
                self.verify_blob(desc["sha256"]) > 64 * 1024 * 1024
                or len(self.get(desc["sha256"]).splitlines()) != desc["count"]
            ):
                raise IntegrityError("DREAM artifact count or bound mismatch")
            refs = (
                [(manifest["training"], "terramind.kepler.v1")]
                if proposal
                else [
                    (manifest["proposal"], "terramind.dream-proposal.v1"),
                    *[(ref, "terramind.kepler.v1") for ref in manifest["holdouts"]],
                ]
            )
            for ref, expected in refs:
                source = self.manifest(ref)
                if source["schema"] != expected:
                    raise IntegrityError("DREAM input schema mismatch")
                self.verify(ref)
        if manifest["schema"] in (
            "terramind.kepler.v1",
            "terramind.dimming-hypothesis.v1",
            "terramind.dimming-challenge.v1",
        ):
            kind = manifest["schema"]
            desc = manifest[
                {
                    "terramind.kepler.v1": "rows",
                    "terramind.dimming-hypothesis.v1": "periodogram",
                    "terramind.dimming-challenge.v1": "events",
                }[kind]
            ]
            if (
                self.verify_blob(desc["sha256"]) > 64 * 1024 * 1024
                or len(self.get(desc["sha256"]).splitlines()) != desc["count"]
            ):
                raise IntegrityError("Astronomy artifact count or bound mismatch")
            refs = (
                [(manifest["source_acquisition"], "terramind.acquisition.v1")]
                if kind == "terramind.kepler.v1"
                else [(manifest["training"], "terramind.kepler.v1")]
                if kind == "terramind.dimming-hypothesis.v1"
                else [
                    (manifest["hypothesis"], "terramind.dimming-hypothesis.v1"),
                    *[(ref, "terramind.kepler.v1") for ref in manifest["holdouts"]],
                ]
            )
            if kind == "terramind.kepler.v1" and manifest.get("mirror_acquisition") is not None:
                refs.append((manifest["mirror_acquisition"], "terramind.acquisition.v1"))
            for ref, expected in refs:
                source = self.manifest(ref)
                if source["schema"] != expected or (
                    expected == "terramind.acquisition.v1"
                    and source["provider"] != "NASA-MAST-KEPLER"
                ):
                    raise IntegrityError("Astronomy input schema/provenance mismatch")
                self.verify(ref)
        if manifest["schema"] in ("terramind.daily-series.v1", "terramind.challenge-report.v1"):
            daily = manifest["schema"] == "terramind.daily-series.v1"
            rows = manifest["rows" if daily else "support_rows"]
            if (
                self.verify_blob(rows["sha256"]) > 64 * 1024 * 1024
                or len(self.get(rows["sha256"]).splitlines()) != rows["count"]
            ):
                raise IntegrityError("Daily or challenge artifact bound/count mismatch")
            if daily:
                source = self.manifest(manifest["source_acquisition"])
                if source["schema"] != "terramind.acquisition.v1" or source[
                    "provider"
                ] != manifest.get("provider"):
                    raise IntegrityError("Solar acquisition provenance mismatch")
                self.verify(manifest["source_acquisition"])
            else:
                p = self.manifest(manifest["plan"])
                if p["schema"] != "terramind.challenge-plan.v1":
                    raise IntegrityError("Expected registered challenge plan")
                self.verify(manifest["plan"])
                for ref in manifest["inputs"]:
                    source = self.manifest(ref)
                    if source["schema"] not in (
                        "terramind.daily-series.v1",
                        "terramind.temporal.v1",
                    ):
                        raise IntegrityError("Invalid challenge source")
                    self.verify(ref)
        if manifest["schema"] in ("terramind.lightning.v1", "terramind.scene-context.v1"):
            if self.verify_blob(manifest["rows"]["sha256"]) > 64 * 1024 * 1024:
                raise IntegrityError("GLM research artifact exceeds size bound")
            if len(self.get(manifest["rows"]["sha256"]).splitlines()) != manifest["rows"]["count"]:
                raise IntegrityError("GLM research artifact row count mismatch")
            if manifest["schema"] == "terramind.lightning.v1":
                source = self.manifest(manifest["source_acquisition"])
                if (
                    source["schema"] != "terramind.acquisition.v1"
                    or source["provider"] != "NOAA-GOES"
                ):
                    raise IntegrityError("GLM source acquisition mismatch")
                self.verify(manifest["source_acquisition"])
            else:
                for ref in manifest["rasters"]:
                    source = self.manifest(ref)
                    if (
                        source["schema"] != "terramind.raster.v1"
                        or source["grid_identity"] != manifest.get("grid_identity")
                        or source["grid"]["platform"] != manifest["platform"]
                    ):
                        raise IntegrityError("ABI context source mismatch")
                    self.verify(ref)
                for ref in manifest["lightning"]:
                    source = self.manifest(ref)
                    if (
                        source["schema"] != "terramind.lightning.v1"
                        or source["platform"] != manifest["platform"]
                    ):
                        raise IntegrityError("GLM context source mismatch")
                    self.verify(ref)
        if manifest["schema"] in ("terramind.temporal.v1", "terramind.association.v1"):
            temporal = manifest["schema"] == "terramind.temporal.v1"
            descriptor = manifest["rows" if temporal else "pairs"]
            if self.verify_blob(descriptor["sha256"]) > 128 * 1024 * 1024:
                raise IntegrityError("Temporal artifact exceeds size bound")
            if len(self.get(descriptor["sha256"]).splitlines()) != descriptor["count"]:
                raise IntegrityError("Temporal artifact row count mismatch")
            for ref in [manifest["snapshot"]] if temporal else manifest["inputs"]:
                source = self.manifest(ref)
                if source["schema"] != (
                    "terramind.snapshot.v1" if temporal else "terramind.temporal.v1"
                ):
                    raise IntegrityError("Temporal source schema mismatch")
                self.verify(ref)
        if manifest["schema"] == "terramind.analysis.v1":
            source = self.manifest(manifest["input_snapshot"])
            if source["schema"] != "terramind.snapshot.v1":
                raise IntegrityError("Analysis input is not an observation snapshot")
            self.verify(manifest["input_snapshot"])
        if manifest["schema"] == "terramind.catalog.v1":
            if manifest["provider"] == "goes":
                satellite = manifest["query"].get("satellite")
                if type(satellite) is not int or satellite not in (16, 17, 18, 19):
                    raise IntegrityError("Invalid GOES catalog satellite")
                provider = "NOAA-GOES"
                authority, path = f"noaa-goes{satellite}.s3.amazonaws.com", "/"
            elif manifest["provider"] == "nasa":
                provider = "NASA-CMR"
                authority, path = "cmr.earthdata.nasa.gov", "/search/granules.json"
            else:
                provider = "Copernicus-CDSE"
                authority, path = "catalogue.dataspace.copernicus.eu", "/odata/v1/Products"
            if self.verify_blob(manifest["index"]["sha256"]) > 32 * 1024 * 1024:
                raise IntegrityError("Catalog index exceeds size bound")
            index = json.loads(self.get(manifest["index"]["sha256"]))
            if not isinstance(index, list) or len(index) != manifest["index"]["count"]:
                raise IntegrityError("Catalog index count mismatch")
            for ref in manifest["pages"]:
                page = self.manifest(ref)
                if (
                    page["schema"] != "terramind.acquisition.v1"
                    or page["provider"] != provider
                    or page["processing_level"] != "catalog-metadata"
                    or page["origin"] != "https"
                    or self.verify_blob(page["sha256"]) != page["byte_size"]
                ):
                    raise IntegrityError("Catalog page provenance mismatch")
                url = urlsplit(page["source_uri"])
                if (
                    url.scheme != "https"
                    or url.netloc != authority
                    or url.path != path
                    or url.fragment
                ):
                    raise IntegrityError("Catalog page URL mismatch")
        if manifest["schema"] == "terramind.snapshot.v1" and (
            (manifest.get("origin") == "noaa_harvester") != ("acquisitions" in manifest)
        ):
            raise IntegrityError("Missing or inconsistent native provenance")
        if manifest["schema"] == "terramind.snapshot.v1" and "acquisitions" in manifest:
            acquisitions = manifest["acquisitions"]
            if not isinstance(acquisitions, dict) or acquisitions.keys() != {
                "stations",
                "daily",
                "version",
                "version_after",
            }:
                raise IntegrityError("Invalid native acquisition references")
            records = {}
            for name, ref in acquisitions.items():
                record = self.manifest(ref)
                if record["schema"] != "terramind.acquisition.v1":
                    raise IntegrityError("Expected native acquisition manifest")
                size = self.verify_blob(record["sha256"])
                source = "version" if name == "version_after" else name
                if (
                    size != record["byte_size"]
                    or record["origin"] != "https"
                    or manifest["inputs"][source]["reference_url"] != record["source_uri"]
                    or manifest["inputs"][source]["sha256"] != record["sha256"]
                ):
                    raise IntegrityError("Native input provenance mismatch")
                records[name] = record
            if acquisitions["version"] == acquisitions["version_after"]:
                raise IntegrityError("Independent version acquisitions required")
            for name in ("stations", "daily"):
                if (
                    not records["version"]["acquired_at"]
                    <= records[name]["started_at"]
                    <= records[name]["acquired_at"]
                    <= records["version_after"]["started_at"]
                ):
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
