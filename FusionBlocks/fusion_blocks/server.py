"""Local HTTP server between the editor window and the add-in.

Plain standard library, no Fusion imports, so it can be tested outside Fusion.

- Binds to 127.0.0.1 only, on a free port.
- Every API call needs the per-session token (sent in the X-Blocks-Token
  header). The editor gets the token once, in the URL the add-in opens.
- The Host header must be the loopback address, to block DNS-rebinding pages.
- API calls are POST /api/<method> with a JSON object body; the reply is
  {"ok": true, "result": ...} or {"ok": false, "error": {...}}.
- Static files for the editor are served from ``static_dir`` without a token.
"""

import hmac
import json
import math
import mimetypes
import os
import secrets
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from . import config


def _finite(value):
    """Replace NaN/infinity (invalid JSON for browsers) with None, recursively."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(v) for v in value]
    return value


class MethodNotFound(Exception):
    """Raised by a dispatch function for an unknown API method."""


class RemoteCallError(Exception):
    """An error raised while running a call, with the original traceback."""

    def __init__(self, message, trace=None, error_type=None):
        super().__init__(message)
        self.trace = trace
        self.error_type = error_type


class BlocksServer:
    """Serves the editor and dispatches API calls.

    ``dispatch(method, params)`` is called on a server thread. It must return
    something JSON-serializable, or raise MethodNotFound / any exception.
    """

    def __init__(self, dispatch, static_dir, host=config.SERVER_HOST,
                 port=config.SERVER_PORT, token=None):
        self._dispatch = dispatch
        self._static_dir = os.path.realpath(static_dir)
        self._host = host
        self._port = port
        self.token = token or secrets.token_urlsafe(24)
        self._httpd = None
        self._thread = None

    # -- lifecycle -------------------------------------------------------
    def start(self):
        handler = _make_handler(self)
        self._httpd = ThreadingHTTPServer((self._host, self._port), handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, name="FusionBlocksServer", daemon=True)
        self._thread.start()
        return self.url

    def stop(self):
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    @property
    def port(self):
        return self._httpd.server_address[1] if self._httpd else None

    @property
    def base_url(self):
        return "http://{}:{}".format(self._host, self.port)

    @property
    def url(self):
        """URL that opens the editor with the session token."""
        return "{}/?token={}".format(self.base_url, self.token)

    # -- helpers used by the handler ------------------------------------
    def allowed_hosts(self):
        port = self.port
        return {"127.0.0.1:{}".format(port), "localhost:{}".format(port)}

    def check_token(self, value):
        return bool(value) and hmac.compare_digest(value, self.token)

    def static_path(self, url_path):
        """Map a URL path to a file under static_dir, or None if outside it."""
        rel = url_path.lstrip("/") or "index.html"
        full = os.path.realpath(os.path.join(self._static_dir, rel))
        if full != self._static_dir and not full.startswith(self._static_dir + os.sep):
            return None
        return full if os.path.isfile(full) else None

    def call(self, method, params):
        return self._dispatch(method, params)


def _make_handler(server):
    class Handler(BaseHTTPRequestHandler):
        server_version = "FusionBlocks/0.1"

        def log_message(self, fmt, *args):  # keep Fusion's console quiet
            pass

        # -- common ------------------------------------------------------
        def _host_ok(self):
            return self.headers.get("Host", "") in server.allowed_hosts()

        def _send_json(self, status, payload):
            body = json.dumps(_finite(payload)).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _error(self, status, error_type, message, trace=None):
            err = {"type": error_type, "message": message}
            if trace:
                err["trace"] = trace
            self._send_json(status, {"ok": False, "error": err})

        # -- GET: static files ------------------------------------------
        def do_GET(self):
            if not self._host_ok():
                return self._error(403, "Forbidden", "Bad Host header")
            path = urlsplit(self.path).path
            if path.startswith("/api/"):
                return self._error(405, "MethodNotAllowed", "Use POST for API calls")
            full = server.static_path(path)
            if full is None:
                return self._error(404, "NotFound", "No such file")
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            with open(full, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        # -- POST: API ----------------------------------------------------
        def do_POST(self):
            if not self._host_ok():
                return self._error(403, "Forbidden", "Bad Host header")
            if not server.check_token(self.headers.get(config.TOKEN_HEADER, "")):
                return self._error(401, "Unauthorized", "Missing or wrong token")
            path = urlsplit(self.path).path
            if not path.startswith("/api/") or len(path) <= len("/api/"):
                return self._error(404, "NotFound", "Unknown endpoint")
            method = path[len("/api/"):]

            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self._error(400, "BadRequest", "Bad Content-Length")
            if length > config.MAX_REQUEST_BYTES:
                return self._error(413, "TooLarge", "Request body too large")
            raw = self.rfile.read(length) if length else b""
            try:
                params = json.loads(raw.decode("utf-8")) if raw else {}
            except (ValueError, UnicodeDecodeError):
                return self._error(400, "BadRequest", "Body is not valid JSON")
            if not isinstance(params, dict):
                return self._error(400, "BadRequest", "Body must be a JSON object")

            try:
                result = server.call(method, params)
            except MethodNotFound:
                return self._error(404, "MethodNotFound", "Unknown method: " + method)
            except RemoteCallError as e:
                return self._error(500, e.error_type or "RemoteCallError", str(e), e.trace)
            except TypeError as e:
                return self._error(400, "BadParams", str(e))
            except Exception as e:  # noqa: BLE001 - report everything to the UI
                return self._error(500, type(e).__name__, str(e), traceback.format_exc())
            self._send_json(200, {"ok": True, "result": result})

    return Handler
