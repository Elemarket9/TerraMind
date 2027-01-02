"""Local-only, same-origin interface to the optional Gemini research mode."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path

from . import gemini_research as research
from . import gemini_review as reviewer
from .vault import Vault


def server(
    vault,
    harvester,
    *,
    port=8787,
    provider=research.call_gemini,
    review_provider=research._generate,
):
    """The service is deliberately loopback only. No CORS or remote key entry."""
    if not 0 <= port <= 65535:
        raise ValueError("Invalid local port")
    guard = threading.BoundedSemaphore(1)
    csrf = secrets.token_urlsafe(32)
    assets_root = files("terramind").joinpath("gemini_assets")
    assets = {
        "/": (assets_root.joinpath("index.html").read_text(encoding="utf-8"), "text/html"),
        "/style.css": (assets_root.joinpath("style.css").read_text(encoding="utf-8"), "text/css"),
        "/app.js": (
            assets_root.joinpath("app.js")
            .read_text(encoding="utf-8")
            .replace("__TERRAMIND_LOCAL_TOKEN__", csrf),
            "application/javascript",
        ),
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            # Do not log user questions, credentials, or raw provider errors.
            pass

        def _host(self):
            p = self.server.server_port
            return self.headers.get("Host") in (f"127.0.0.1:{p}", f"localhost:{p}")

        def _reply(self, status, payload, content_type="application/json"):
            if isinstance(payload, dict):
                payload = json.dumps(payload, ensure_ascii=False).encode()
            elif isinstance(payload, str):
                payload = payload.encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            )
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            if not self._host():
                self._reply(403, {"error": "Local host required"})
                return
            if self.path not in assets:
                self._reply(404, {"error": "Not found"})
                return
            payload, mime = assets[self.path]
            self._reply(200, payload, mime)

        def do_POST(self):
            if (
                not self._host()
                or self.headers.get("Origin") != "http://" + self.headers["Host"]
                or not secrets.compare_digest(
                    self.headers.get("X-TerraMind-Token", "").encode("utf-8"), csrf.encode("ascii")
                )
            ):
                self._reply(403, {"error": "Local same-origin session required"})
                return
            if self.path not in ("/api/plan", "/api/run", "/api/replay", "/api/review"):
                self._reply(404, {"error": "Not found"})
                return
            if not guard.acquire(blocking=False):
                self._reply(409, {"error": "A research operation is already running"})
                return
            try:
                if self.headers.get_content_type() != "application/json" or self.headers.get(
                    "Transfer-Encoding"
                ):
                    raise ValueError("JSON request required")
                if len(self.headers.get_all("Content-Length", [])) != 1:
                    raise ValueError("Content length required")
                length = int(self.headers["Content-Length"])
                if not 1 <= length <= 8192:
                    raise ValueError("Request exceeded size limit")
                self.connection.settimeout(15)
                data = research._json(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise TypeError("JSON object required")
                if (
                    self.path == "/api/plan"
                    and set(data) == {"question", "public_question"}
                    and data["public_question"] is True
                ):
                    ref, value = research.plan(vault, data["question"], provider=provider)
                    result = {"plan_sha256": ref, "plan": value}
                elif (
                    self.path == "/api/run"
                    and set(data) == {"address", "confirmed"}
                    and data["confirmed"] is True
                    and research._hash(data["address"])
                ):
                    ref, value = research.run(vault, data["address"], harvester=harvester)
                    result = {"report_sha256": ref, "report": value}
                elif (
                    self.path == "/api/replay"
                    and set(data) == {"address"}
                    and research._hash(data["address"])
                ):
                    result = {"report": research.replay(vault, data["address"])}
                elif (
                    self.path == "/api/review"
                    and set(data) == {"address", "public_evidence"}
                    and data["public_evidence"] is True
                    and research._hash(data["address"])
                ):
                    ref, record = reviewer.review(vault, data["address"], provider=review_provider)
                    result = {"review_sha256": ref, "review": record}
                else:
                    raise ValueError("Explicit plan confirmation and valid request are required")
            except research.GeminiError as exc:
                self._reply(502, {"error": str(exc)})
            except (ValueError, KeyError, TypeError, OSError, ArithmeticError):
                self._reply(
                    400,
                    {
                        "error": "Research request rejected or source unavailable. Check the question, station IDs, dates and local CLI evidence."
                    },
                )
            else:
                self._reply(200, result)
            finally:
                guard.release()

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local TerraMind Gemini Research Studio")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--vault", type=Path, default=Path(".terramind-gemini-vault"))
    parser.add_argument(
        "--harvester", type=Path, default=Path("harvester/build/terramind_harvester")
    )
    args = parser.parse_args(argv)
    if not os.environ.get("GEMINI_API_KEY"):
        print("GEMINI_API_KEY not set. The UI works, but live planning is unavailable.")
    with server(Vault(args.vault), args.harvester, port=args.port) as httpd:
        print(f"TerraMind Research Studio: http://127.0.0.1:{httpd.server_port}", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
