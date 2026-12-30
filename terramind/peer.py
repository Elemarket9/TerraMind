"""Decentralized, signed content-addressed research evidence exchange.

A peer signature authenticates the specified node, not the original provider
or a scientific conclusion. Imported evidence never activates a model.
"""

from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone
from tempfile import TemporaryDirectory, NamedTemporaryFile
from urllib.request import Request, build_opener
from urllib.parse import urlsplit, parse_qsl
from urllib.error import HTTPError
from http.server import BaseHTTPRequestHandler, HTTPServer
import ipaddress
import json
import os
import re
import ssl
import stat
import zipfile
from .vault import Vault, canonical, digest, IntegrityError, SHA256
from .catalog import NoRedirect

SCHEMA = "terramind.peer-bundle.v1"
DEFAULT_BUDGET = 512 * 1024 * 1024
MAX_FILES = 4000
MAX_OBJECT = 128 * 1024 * 1024
MAX_INDEX = 4 * 1024 * 1024
MAX_DEPTH = 128


def crypto():
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
            Ed25519PublicKey,
        )
        from cryptography.hazmat.primitives import serialization
        from cryptography.exceptions import InvalidSignature
    except ImportError as exc:
        raise ValueError("Peer exchange requires optional requirements-peer.txt") from exc
    return Ed25519PrivateKey, Ed25519PublicKey, serialization, InvalidSignature


def fingerprint(private):
    _, _, s, _ = crypto()
    raw = private.public_key().public_bytes(s.Encoding.Raw, s.PublicFormat.Raw)
    return digest(raw), raw.hex()


def keygen(path):
    path = Path(path)
    private, _, serialization, _ = crypto()
    k = private.generate()
    raw = k.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    node, public = fingerprint(k)
    return {"node_id": node, "public_key": public}


def load_key(path):
    private, _, _, _ = crypto()
    path = Path(path)
    # Avoid following symlinks or reading a public/unsafe private key file.
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or (os.name == "posix" and st.st_mode & 0o077):
            raise ValueError("Private signing key must be a private regular file")
        raw = f.read(33)
    if len(raw) != 32:
        raise ValueError("Expected raw Ed25519 private key")
    return private.from_private_bytes(raw)


def manifest_dependencies(m):
    """Explicit dependency schema; unknown formats fail closed."""
    s = m["schema"]
    if s == "terramind.ocean-sst-summary.v1":
        return [m["source"]]
    if s.startswith("terramind.transfer-"):
        from .transfer import manifest_refs

        return sorted(set(manifest_refs(m)))
    if s == "terramind.world.v1" or s.startswith("terramind.world-"):
        from .worlds import manifest_refs

        return sorted(set(manifest_refs(m)))
    if s.startswith("terramind.invention-"):
        from .invention import manifest_refs

        return sorted(set(manifest_refs(m)))
    fields = {
        "terramind.snapshot.v1": (),
        "terramind.acquisition.v1": (),
        "terramind.catalog.v1": ("pages",),
        "terramind.analysis.v1": ("input_snapshot",),
        "terramind.temporal.v1": ("snapshot",),
        "terramind.association.v1": ("inputs",),
        "terramind.raster.v1": ("source_acquisition",),
        "terramind.raster-analysis.v1": ("history", "target"),
        "terramind.lightning.v1": ("source_acquisition",),
        "terramind.scene-context.v1": ("rasters", "lightning"),
        "terramind.daily-series.v1": ("source_acquisition",),
        "terramind.ocean-water-level.v1": ("source_acquisition",),
        "terramind.challenge-plan.v1": (),
        "terramind.challenge-report.v1": ("plan", "inputs"),
        "terramind.kepler.v1": ("source_acquisition", "mirror_acquisition"),
        "terramind.dimming-hypothesis.v1": ("training",),
        "terramind.dimming-challenge.v1": ("hypothesis", "holdouts"),
        "terramind.dream-proposal.v1": ("training",),
        "terramind.dream-challenge.v1": ("proposal", "holdouts"),
        "terramind.oracle-model.v1": ("source",),
        "terramind.oracle-evaluation.v1": ("model", "source"),
        "terramind.oracle-issuance.v1": ("model", "source"),
        "terramind.oracle-resolution.v1": ("issuance", "source"),
        "terramind.symbolic-proposal.v1": ("inputs",),
        "terramind.symbolic-challenge.v1": ("proposal",),
        "terramind.evolution-assessment.v1": ("incumbent", "candidate", "source"),
        "terramind.evolution-event.v1": (
            "previous",
            "previous_active",
            "active",
            "assessment",
            "candidate",
        ),
        "terramind.wild-dream.v1": ("training",),
        "terramind.wild-screen.v1": ("proposal",),
        "terramind.wild-confirmation.v1": ("screen", "holdouts"),
    }
    if s not in fields:
        raise ValueError("Unknown peer dependency schema")
    refs = []
    for field in fields[s]:
        v = m.get(field)
        if v is None:
            continue
        refs.extend(v if isinstance(v, list) else [v])
    if s == "terramind.snapshot.v1":
        refs.extend(m.get("acquisitions", {}).values())
    if not all(isinstance(v, str) and SHA256.fullmatch(v) for v in refs):
        raise IntegrityError("Invalid peer artifact dependency")
    return sorted(set(refs))


def policy_check(m, noncommercial=False):
    if m.get("processing_level") in (
        "reference-discovery-only",
        "public-health-aggregate-estimates",
    ) or m["schema"] in (
        "terramind.reference-discovery.v1",
        "terramind.preclinical-evidence-benchmark.v1",
        "terramind.reference-factorial-proposal.v1",
        "terramind.reference-factorial-report.v1",
        "terramind.reference-factorial-report.v2",
    ):
        raise ValueError("Research references are local-only pending source-rights review")
    if m["schema"].startswith("terramind.question-") or m.get("format") in (
        "question-source-json",
        "question-source-xml",
    ):
        raise ValueError("Question evidence is local-only pending source-rights review")
    if m["schema"].startswith("terramind.sentinel-") or "sentinel_catalog_page" in m:
        raise ValueError("Sentinel product evidence is local-only pending source-rights review")
    if (
        m["schema"].startswith(
            (
                "terramind.online-research-",
                "terramind.research-cycle-",
                "terramind.coverage-",
                "terramind.bio-lab-",
                "terramind.bio-discovery.",
                "terramind.planet-",
                "terramind.eagle-eye-",
            )
        )
        or m["schema"] == "terramind.biodiversity-record-count.v1"
        or (
            m["schema"] == "terramind.acquisition.v1"
            and m.get("provider")
            in (
                "CROSSREF",
                "DATACITE",
                "GBIF",
                "SEABORN-IRIS-MIRROR",
                "PALMERPENGUINS",
                "OPERATOR-BIO-CSV",
                "NASA-EXOPLANET-ARCHIVE-KOI",
            )
        )
    ):
        raise ValueError(
            "Online research metadata is local-only pending reviewed source-rights workflow"
        )
    # Human attestations, trust policies and derived feedback may be private.
    # Only unbound, model-only research dossiers are shareable in this version.
    if m["schema"].startswith("terramind.transfer-") and not (
        m["schema"] == "terramind.transfer-dossier.v1"
        and m["policy"] is None
        and m["prior"] is None
    ):
        raise ValueError("Private transfer records require a future reviewed disclosure workflow")
    # Raw data rights are not inferred from a signature. This guard rejects
    # known restricted data unless explicit noncommercial acknowledgement.
    if m["schema"] == "terramind.acquisition.v1":
        rights = m["rights"].lower()
        if ("cc-by-nc" in rights or m["provider"] == "WDC-SILSO") and not noncommercial:
            raise ValueError(
                "Noncommercial source: explicit compatible transfer acknowledgement required"
            )
        if m["origin"] != "https":
            raise ValueError("Local-origin raw data not automatically shareable")
        u = urlsplit(m["source_uri"])
        if (
            u.scheme != "https"
            or u.username
            or u.password
            or u.fragment
            or any(
                k.lower() != "continuation-token"
                and re.search(
                    r"token|secret|credential|signature|password|api.?key|auth|session", k, re.I
                )
                for k, _ in parse_qsl(u.query, keep_blank_values=True)
            )
        ):
            raise ValueError("Source URL contains private or unapproved access details")
    if m["schema"] == "terramind.snapshot.v1" and m.get("origin") != "noaa_harvester":
        # Snapshot may have no native acquisition or may include local data.
        raise ValueError("Peer v1 shares native-provenance GHCN snapshots only")


def closure(vault, roots, max_bytes, noncommercial=False):
    if (
        not 1 <= len(roots) <= 20
        or len(set(roots)) != len(roots)
        or not all(isinstance(r, str) and SHA256.fullmatch(r) for r in roots)
    ):
        raise ValueError("Select 1–20 unique content-addressed research roots")
    manifests = {}
    objects = {}
    visiting = set()
    order = []
    total = 0

    def include(kind, ref):
        nonlocal total
        dest = manifests if kind == "manifests" else objects
        if ref in dest:
            return
        p = vault._path(kind, ref)
        n = p.stat().st_size
        if n > MAX_OBJECT or len(manifests) + len(objects) >= MAX_FILES or total + n > max_bytes:
            raise ValueError("Peer payload exceeds selected disk/file budget")
        if kind == "objects":
            if vault.verify_blob(ref) != n:
                raise IntegrityError("Object size changed")
        else:
            if n > MAX_INDEX:
                raise ValueError("Manifest exceeds peer bound")
        dest[ref] = n
        total += n

    def walk(ref, depth=0):
        if ref in visiting:
            raise IntegrityError("Recursive peer artifact dependency")
        if ref in manifests:
            return
        if depth > MAX_DEPTH:
            raise ValueError("Peer dependency chain exceeds bound")
        visiting.add(ref)
        include("manifests", ref)
        m = vault.manifest(ref)
        policy_check(m, noncommercial)
        for obj in vault._references(m):
            include("objects", obj)
        for child in manifest_dependencies(m):
            walk(child, depth + 1)
        visiting.remove(ref)
        order.append(ref)

    for root in roots:
        walk(root)
    for root in roots:
        vault.verify(root)
    entries = [
        {"kind": k, "sha256": r, "size": n}
        for k, d in (("manifests", manifests), ("objects", objects))
        for r, n in sorted(d.items())
    ]
    return entries, order, total


def bounds(max_bytes):
    if type(max_bytes) is not int or not 1024 * 1024 <= max_bytes <= 4 * 1024**3:
        raise ValueError("Peer budget must be 1 MiB–4 GiB")


def export_bundle(
    vault,
    roots,
    key_path,
    output,
    max_bytes=DEFAULT_BUDGET,
    acknowledge_rights=False,
    noncommercial=False,
):
    bounds(max_bytes)
    if not acknowledge_rights:
        raise ValueError("Explicit source rights and audience review acknowledgement required")
    private = load_key(key_path)
    node, public = fingerprint(private)
    entries, _, total = closure(vault, roots, max_bytes, noncommercial)
    index = {
        "schema": SCHEMA,
        "node_id": node,
        "public_key": public,
        "created_at": datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z"),
        "roots": sorted(roots),
        "entries": entries,
        "payload_bytes": total,
        "rights_acknowledged": True,
        "noncommercial": bool(noncommercial),
    }
    raw = canonical(index)
    sig = private.sign(raw)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Atomic creation, never clobber existing export.
    if output.exists():
        raise FileExistsError(str(output))
    with NamedTemporaryFile(dir=output.parent, delete=False) as temp:
        name = Path(temp.name)
    try:
        with zipfile.ZipFile(name, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as z:
            z.writestr("index.json", raw)
            z.writestr("signature.bin", sig)
            for e in entries:
                z.write(vault._path(e["kind"], e["sha256"]), e["kind"] + "/" + e["sha256"])
        with name.open("rb") as f:
            os.fsync(f.fileno())
        os.link(name, output)
    finally:
        name.unlink(missing_ok=True)
    return {
        "bundle_id": digest(raw),
        "node_id": node,
        "roots": index["roots"],
        "payload_bytes": total,
        "entries": len(entries),
    }


def validate_index(raw, signature, trusted, max_bytes):
    _, public, _, InvalidSignature = crypto()
    if not SHA256.fullmatch(trusted) or len(signature) != 64 or len(raw) > MAX_INDEX:
        raise ValueError("Invalid trusted fingerprint or signed index length")
    index = json.loads(raw)
    if not isinstance(index, dict) or raw != canonical(index) or index.get("schema") != SCHEMA:
        raise IntegrityError("Unrecognized signed peer index")
    pub = index.get("public_key")
    if not isinstance(pub, str) or not SHA256.fullmatch(pub):
        raise IntegrityError("Malformed peer public key")
    pub = bytes.fromhex(pub)
    if digest(pub) != trusted or index.get("node_id") != trusted:
        raise IntegrityError("Peer identity differs from pinned fingerprint")
    try:
        public.from_public_bytes(pub).verify(signature, raw)
    except InvalidSignature as exc:
        raise IntegrityError("Peer signature invalid") from exc
    entries = index.get("entries")
    roots = index.get("roots")
    if (
        index.get("rights_acknowledged") is not True
        or type(index.get("noncommercial")) is not bool
        or not isinstance(entries, list)
        or not 1 <= len(entries) <= MAX_FILES
        or not isinstance(roots, list)
        or not 1 <= len(roots) <= 20
        or not all(isinstance(r, str) and SHA256.fullmatch(r) for r in roots)
        or len(set(roots)) != len(roots)
    ):
        raise IntegrityError("Invalid signed peer closure")
    expected = {}
    total = 0
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or entry.get("kind") not in ("objects", "manifests")
            or not isinstance(entry.get("sha256"), str)
            or not SHA256.fullmatch(entry["sha256"])
            or type(entry.get("size")) is not int
            or not 0 <= entry["size"] <= MAX_OBJECT
        ):
            raise IntegrityError("Malformed signed object descriptor")
        path = entry["kind"] + "/" + entry["sha256"]
        if path in expected:
            raise IntegrityError("Duplicate signed member")
        expected[path] = entry
        total += entry["size"]
    if total > max_bytes or total != index.get("payload_bytes"):
        raise IntegrityError("Signed peer payload exceeds budget or size mismatch")
    if any("manifests/" + r not in expected for r in roots):
        raise IntegrityError("Missing signed root")
    return index, expected


def import_bundle(vault, source, trusted, max_bytes=DEFAULT_BUDGET, allow_noncommercial=False):
    bounds(max_bytes)
    source = Path(source)
    if source.stat().st_size > max_bytes + 16 * 1024 * 1024:
        raise ValueError("Peer bundle exceeds transport budget")
    with (
        TemporaryDirectory(prefix="terramind-peer-verify-") as tmp,
        zipfile.ZipFile(source, "r") as z,
    ):
        infos = z.infolist()
        if len(infos) > MAX_FILES + 2 or len({i.filename for i in infos}) != len(infos):
            raise IntegrityError("Duplicate or excessive bundle members")
        members = {i.filename: i for i in infos}
        for info in infos:
            if (
                info.compress_type != zipfile.ZIP_STORED
                or info.is_dir()
                or info.flag_bits & 1
                or stat.S_ISLNK(info.external_attr >> 16)
                or info.filename not in ("index.json", "signature.bin")
                and not re.fullmatch(r"(objects|manifests)/[0-9a-f]{64}", info.filename)
            ):
                raise IntegrityError("Unsafe peer archive member")
        if (
            "index.json" not in members
            or "signature.bin" not in members
            or members["index.json"].file_size > MAX_INDEX
            or members["signature.bin"].file_size != 64
        ):
            raise IntegrityError("Missing bounded signed index")
        raw = z.read("index.json")
        sig = z.read("signature.bin")
        index, expected = validate_index(raw, sig, trusted, max_bytes)
        if set(members) != (set(expected) | {"index.json", "signature.bin"}):
            raise IntegrityError("Unexpected or missing bundle member")
        if index["noncommercial"] and not allow_noncommercial:
            raise ValueError("Receiver must acknowledge noncommercial source conditions")
        stage = Vault(Path(tmp) / "vault")
        # No filesystem extraction paths from archive. Verify every payload
        # digest before assembling an isolated temporary Vault.
        for path, entry in expected.items():
            if members[path].file_size != entry["size"]:
                raise IntegrityError("Archive payload size mismatch")
            payload = z.read(path)
            if len(payload) != entry["size"] or digest(payload) != entry["sha256"]:
                raise IntegrityError("Peer payload digest mismatch")
            if entry["kind"] == "objects":
                stage.put(payload)
            else:
                m = json.loads(payload)
                if canonical(m) != payload:
                    raise IntegrityError("Noncanonical peer manifest")
                stage._validate_manifest(m)
                stage._write("manifests", payload)
        actual, order, total = closure(
            stage, index["roots"], max_bytes, index["noncommercial"] and allow_noncommercial
        )
        if actual != index["entries"] or total != index["payload_bytes"]:
            raise IntegrityError("Signed members do not equal exact dependency closure")
        # Stage verification completed before touching destination. Immutable
        # objects first; dependencies before roots. Interrupted publication
        # may leave harmless orphan objects but no invalid accepted root.
        for e in actual:
            if e["kind"] == "objects" and vault.put(stage.get(e["sha256"])) != e["sha256"]:
                raise IntegrityError("Destination object mismatch")
        for r in order:
            if vault.publish_manifest(stage.manifest(r)) != r:
                raise IntegrityError("Destination manifest mismatch")
        for root in index["roots"]:
            vault.verify(root)
        receipt = vault.put(
            canonical(
                {"schema": "terramind.peer-receipt.v1", "index": index, "signature_hex": sig.hex()}
            )
        )
    return {
        "bundle_id": digest(raw),
        "node_id": trusted,
        "roots": index["roots"],
        "receipt_blob": receipt,
        "payload_bytes": total,
        "entries": len(actual),
        "status": "verified_content_not_scientific_acceptance",
    }


def fetch_bundle(vault, url, trusted, max_bytes=DEFAULT_BUDGET, allow_noncommercial=False):
    bounds(max_bytes)
    u = urlsplit(url)
    try:
        loopback = ipaddress.ip_address(u.hostname).is_loopback
    except (ValueError, TypeError):
        loopback = False
    if (
        (u.scheme != "https" and not (u.scheme == "http" and loopback))
        or not u.hostname
        or u.username
        or u.password
        or u.query
        or u.fragment
    ):
        raise ValueError("Explicit HTTPS peer URL required; HTTP only for literal loopback")
    req = Request(
        url,
        headers={
            "Accept": "application/zip",
            "Accept-Encoding": "identity",
            "User-Agent": "TerraMind-peer/1",
        },
    )
    with TemporaryDirectory(prefix="terramind-peer-download-") as tmp:
        path = Path(tmp) / "bundle.zip"
        with build_opener(NoRedirect()).open(req, timeout=20) as response, path.open("wb") as f:
            n = 0
            declared = response.headers.get("Content-Length")
            limit = max_bytes + 16 * 1024 * 1024
            if (
                response.status != 200
                or response.geturl() != url
                or response.headers.get("Content-Encoding", "identity") != "identity"
            ):
                raise ValueError("Unexpected peer transport response")
            if declared is not None and (not declared.isdecimal() or int(declared) > limit):
                raise ValueError("Peer transport length exceeds budget")
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                n += len(chunk)
                if n > limit:
                    raise ValueError("Peer response exceeds budget")
                f.write(chunk)
            if declared is not None and n != int(declared):
                raise IntegrityError("Incomplete peer response")
        return import_bundle(vault, path, trusted, max_bytes, allow_noncommercial)


def make_server(bundle, host, port, cert=None, key=None):
    path = Path(bundle)
    original = path.stat()
    size = original.st_size
    if not 1 <= size <= 4 * 1024**3 + 16 * 1024 * 1024:
        raise ValueError("Bundle over serving bound")
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if (cert is None) != (key is None) or (not loopback and cert is None):
        raise ValueError("Non-loopback serving requires explicit TLS certificate and key")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/bundle.zip":
                self.send_error(404)
                return
            with path.open("rb") as f:
                current = os.fstat(f.fileno())
                if (current.st_size, current.st_dev, current.st_ino, current.st_mtime_ns) != (
                    size,
                    original.st_dev,
                    original.st_ino,
                    original.st_mtime_ns,
                ):
                    self.send_error(409)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(size))
                self.end_headers()
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)

        def log_message(self, *args):
            pass

    server = HTTPServer((host, port), Handler)
    if cert is not None:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
    return server


def serve(bundle, host="127.0.0.1", port=8765, cert=None, key=None):
    with make_server(bundle, host, port, cert, key) as s:
        print(
            f"Serving one explicitly selected evidence bundle on {host}:{s.server_port}/bundle.zip",
            flush=True,
        )
        s.serve_forever()


def replay_peer(vault, address):
    # Explicit offline replay only. No automatic native binary parsing of
    # peer-delivered payloads in this v1 exchange.
    m = vault.verify(address)
    kind = m["schema"]
    if kind == "terramind.snapshot.v1":
        from .ghcn import replay
    elif kind == "terramind.analysis.v1":
        from .anomaly import replay_analysis as replay
    elif kind in ("terramind.temporal.v1", "terramind.association.v1"):
        from .temporal import replay_temporal as replay
    elif kind == "terramind.ocean-water-level.v1":
        from .ocean_observations import replay
    elif kind == "terramind.daily-series.v1":
        from .solar import replay_solar as replay
    elif kind == "terramind.challenge-report.v1":
        from .challenger import replay_challenge as replay
    elif kind == "terramind.ocean-sst-summary.v1":
        from .ocean import replay
    elif kind == "terramind.transfer-dossier.v1":
        from .transfer import replay
    elif kind in (
        "terramind.world-report.v1",
        "terramind.world-summary.v1",
        "terramind.world-portfolio-progress.v1",
        "terramind.world-evolution-outcome.v1",
        "terramind.world-evolution-chain.v1",
        "terramind.world-repair-audit.v1",
    ):
        from .worlds import replay
    elif kind.startswith("terramind.oracle-"):
        from .oracle import replay_oracle as replay
    elif kind == "terramind.symbolic-proposal.v1":
        from .symbolic import replay_symbolic as replay
    elif kind == "terramind.symbolic-challenge.v1":
        from .symbolic import replay_challenge as replay
    elif kind == "terramind.evolution-assessment.v1":
        from .evolution import replay_assessment as replay
    elif kind in (
        "terramind.invention-screen.v1",
        "terramind.invention-confirmation.v1",
        "terramind.invention-assessment.v1",
        "terramind.invention-research-adapter.v1",
        "terramind.invention-water-screen.v1",
        "terramind.invention-water-confirmation.v1",
        "terramind.invention-plant-screen.v1",
        "terramind.invention-plant-confirmation.v1",
    ):
        from .invention import replay
    else:
        raise ValueError(
            "This peer root is integrity-verified but requires separate trusted native scientific replay"
        )
    return replay(vault, address)
