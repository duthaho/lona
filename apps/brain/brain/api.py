"""Authenticated internal ingest only; no brain read API is exposed to Hermes."""

from __future__ import annotations

import hmac
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .security import BrainError


def server(service, token, host="0.0.0.0", port=8770):
    if len(token) < 32:
        raise BrainError("missing_internal_token")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def reply(self, status, body):
            encoded = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_POST(self):
            supplied = self.headers.get("X-Brain-Internal-Token", "")
            if not hmac.compare_digest(supplied.encode(), token.encode()):
                self.reply(401, {"error": {"code": "unauthorized"}})
                return
            if self.path != "/v1/inbound":
                self.reply(404, {"error": {"code": "not_found"}})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 150_000 or self.headers.get("Transfer-Encoding"):
                    raise BrainError("invalid_body_size")
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise BrainError("invalid_body_size")
                result = service.inbound(json.loads(raw))
                self.reply(202, result)
            except (ValueError, UnicodeError):
                self.reply(400, {"error": {"code": "invalid_json"}})
            except BrainError as exc:
                status = {
                    "forbidden": 403,
                    "receipt_conflict": 409,
                    "rate_limited": 429,
                }.get(str(exc), 400)
                self.reply(
                    status,
                    {"error": {"code": str(exc)}},
                )
            except Exception:  # noqa: BLE001 -- privacy boundary: contain SDK/body-bearing failures
                self.reply(500, {"error": {"code": "internal_error"}})

        def do_GET(self):
            self.reply(404, {"error": {"code": "not_found"}})

        def do_PUT(self):
            self.reply(405, {"error": {"code": "method_not_allowed"}})

        do_DELETE = do_PATCH = do_OPTIONS = do_PUT

    return ThreadingHTTPServer((host, port), Handler)
