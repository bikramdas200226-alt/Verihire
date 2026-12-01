"""VeriHire HTTP server: serves the REST API and the responsive LinkedIn-style PWA frontend."""

from __future__ import annotations

import json
import mimetypes
import os
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from api_common import ApiResponse
from auth import SESSION_COOKIE_NAME, SESSION_TTL_DAYS
from db import init_db
from handlers import handle_api_request
from handlers_extra import UPLOAD_NAME_RE, get_uploads_dir

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
ROOT_STATIC_WHITELIST = frozenset({
    "index.html",
    "styles.css",
    "app.js",
    "manifest.json",
    "sw.js",
    "icon-192.svg",
    "icon-512.svg",
})
MAX_BODY_BYTES = 3_500_000  # Supports 2 MB base64-encoded PDF/image uploads

mimetypes.add_type("application/manifest+json", ".json")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("application/javascript", ".js")


class VeriHireRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler dispatching API calls and static PWA files."""

    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        """Quiet request logging in test mode, standard concise logs otherwise."""
        if os.environ.get("VERIHIRE_QUIET") == "1":
            return
        super().log_message(format, *args)

    def _read_json_body(self) -> tuple[dict[str, Any] | None, str | None]:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError:
            return None, "Invalid Content-Length header."
        if length < 0 or length > MAX_BODY_BYTES:
            return None, "Request body too large."
        if length == 0:
            return {}, None
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, "Malformed JSON payload."
        if not isinstance(parsed, dict):
            return None, "JSON body must be an object."
        return parsed, None

    def _send_api_response(self, resp: ApiResponse) -> None:
        encoded = json.dumps(resp.payload).encode("utf-8")
        self.send_response(resp.status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")

        is_https = self.headers.get("X-Forwarded-Proto", "").lower() == "https"

        if resp.set_cookie_token:
            cookie = SimpleCookie()
            cookie[SESSION_COOKIE_NAME] = resp.set_cookie_token
            cookie[SESSION_COOKIE_NAME]["path"] = "/"
            cookie[SESSION_COOKIE_NAME]["httponly"] = True
            cookie[SESSION_COOKIE_NAME]["samesite"] = "Lax"
            cookie[SESSION_COOKIE_NAME]["max-age"] = SESSION_TTL_DAYS * 86400
            if is_https:
                cookie[SESSION_COOKIE_NAME]["secure"] = True
            self.send_header("Set-Cookie", cookie.output(header="").strip())
        elif resp.clear_cookie:
            cookie = SimpleCookie()
            cookie[SESSION_COOKIE_NAME] = ""
            cookie[SESSION_COOKIE_NAME]["path"] = "/"
            cookie[SESSION_COOKIE_NAME]["httponly"] = True
            cookie[SESSION_COOKIE_NAME]["samesite"] = "Lax"
            cookie[SESSION_COOKIE_NAME]["max-age"] = 0
            if is_https:
                cookie[SESSION_COOKIE_NAME]["secure"] = True
            self.send_header("Set-Cookie", cookie.output(header="").strip())

        self.end_headers()
        self.wfile.write(encoded)

    def _dispatch_api(self, method: str) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        body: dict[str, Any] = {}
        if method in {"POST", "PUT", "PATCH"}:
            parsed_body, err = self._read_json_body()
            if err is not None:
                self._send_api_response(ApiResponse(400, {"error": err}))
                return
            body = parsed_body or {}
        resp = handle_api_request(method, parsed.path, query, self.headers, body)
        self._send_api_response(resp)

    def _serve_static(self, raw_path: str) -> None:
        rel = raw_path.lstrip("/") or "index.html"
        target = (STATIC_DIR / rel).resolve()
        static_root = STATIC_DIR.resolve()
        if static_root not in target.parents and target != static_root:
            self.send_error(403, "Forbidden")
            return
        if not target.is_file():
            if not (STATIC_DIR / "index.html").is_file() and rel in ROOT_STATIC_WHITELIST:
                root_candidate = (BASE_DIR / rel).resolve()
                if root_candidate.is_file():
                    target = root_candidate
            if not target.is_file():
                # SPA fallback for non-file routes
                if (STATIC_DIR / "index.html").is_file():
                    target = STATIC_DIR / "index.html"
                elif (BASE_DIR / "index.html").is_file():
                    target = BASE_DIR / "index.html"
                else:
                    msg = (
                        b"<!DOCTYPE html><html><body style='font-family:sans-serif;padding:24px'>"
                        b"<h2>VeriHire Frontend Files Missing</h2>"
                        b"<p>The backend API is running, but the <code>static/</code> folder "
                        b"(including <code>index.html</code>) was not found in the deployment.</p>"
                        b"<p>Please upload the <code>static/</code> folder to your repository and redeploy.</p>"
                        b"</body></html>"
                    )
                    self.send_response(503)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(msg)))
                    self.end_headers()
                    self.wfile.write(msg)
                    return

        data = target.read_bytes()
        mime, _ = mimetypes.guess_type(str(target))
        content_type = mime or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {
            "application/javascript",
            "application/manifest+json",
        }:
            content_type = f"{content_type}; charset=utf-8"

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if target.name in {"sw.js", "index.html"}:
            self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _serve_upload(self, raw_path: str) -> None:
        name = raw_path[len("/api/uploads/"):]
        if not UPLOAD_NAME_RE.fullmatch(name):
            self._send_api_response(ApiResponse(404, {"error": "Uploaded file not found."}))
            return
        file_path = (get_uploads_dir() / name).resolve()
        if not file_path.is_file():
            self._send_api_response(ApiResponse(404, {"error": "Uploaded file not found."}))
            return
        data = file_path.read_bytes()
        mime, _ = mimetypes.guess_type(str(file_path))
        self.send_response(200)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f'inline; filename="{name}"')
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/uploads/"):
            self._serve_upload(parsed.path)
        elif parsed.path.startswith("/api/"):
            self._dispatch_api("GET")
        else:
            self._serve_static(parsed.path)

    def do_POST(self) -> None:  # noqa: N802
        if urlparse(self.path).path.startswith("/api/"):
            self._dispatch_api("POST")
        else:
            self.send_error(405, "Method Not Allowed")

    def do_PUT(self) -> None:  # noqa: N802
        if urlparse(self.path).path.startswith("/api/"):
            self._dispatch_api("PUT")
        else:
            self.send_error(405, "Method Not Allowed")

    def do_PATCH(self) -> None:  # noqa: N802
        if urlparse(self.path).path.startswith("/api/"):
            self._dispatch_api("PATCH")
        else:
            self.send_error(405, "Method Not Allowed")


def create_server(host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    """Initialize the SQLite database and create a configured HTTP server."""
    init_db()
    return ThreadingHTTPServer((host, port), VeriHireRequestHandler)


def main() -> None:
    """Start the VeriHire server on the configured host and port."""
    cloud_port = os.environ.get("PORT")
    default_host = "0.0.0.0" if cloud_port else "127.0.0.1"
    host = os.environ.get("VERIHIRE_HOST", default_host)
    port = int(cloud_port or os.environ.get("VERIHIRE_PORT", "8000"))
    server = create_server(host=host, port=port)
    print(f"VeriHire running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down VeriHire...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
