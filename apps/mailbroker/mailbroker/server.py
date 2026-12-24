"""Stateless JSON-response MCP Streamable HTTP, authenticated before dispatch."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .broker import tools
from .google import BrokerError

MAX_BODY = 1_048_576
VERSIONS = {"2025-03-26", "2025-06-18", "2025-11-25"}


def rpc(broker, value):
    def error(code, text):
        return {
            "jsonrpc": "2.0",
            "id": value.get("id") if isinstance(value, dict) else None,
            "error": {"code": code, "message": text},
        }

    if not isinstance(value, dict) or value.get("jsonrpc") != "2.0":
        return error(-32600, "invalid_request")
    method = value.get("method")
    if method == "notifications/initialized":
        return None
    result = None
    if method == "initialize":
        version = value.get("params", {}).get("protocolVersion")
        if version not in VERSIONS:
            return error(-32602, "unsupported_version")
        result = {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "lona-mailbroker", "version": "0.1.0"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": tools()}
    elif method == "tools/call":
        args = value.get("params")
        if not isinstance(args, dict) or args.get("name") not in {
            t["name"] for t in tools()
        }:
            return error(-32601, "unknown_tool")
        try:
            data = broker.call(args["name"], args.get("arguments", {}))
            result = {
                "content": [{"type": "text", "text": json.dumps(data)}],
                "isError": False,
            }
        except BrokerError as exc:
            result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    else:
        return error(-32601, "unknown_method")
    return {"jsonrpc": "2.0", "id": value.get("id"), "result": result}


def server(broker, host="0.0.0.0", port=8772):
    class Handler(BaseHTTPRequestHandler):
        # Prevent request lines, bearer headers or query strings entering logs.
        def log_message(self, *args):
            pass

        def respond(self, code, data):
            body = json.dumps(data).encode() if data is not None else b""
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def setup(self):
            super().setup()
            self.connection.settimeout(20)

        def do_GET(self):
            if self.path != "/health":
                return self.respond(404, {"error": "not_found"})
            try:
                broker.google.refresh()
                self.respond(
                    200,
                    {
                        "status": "ok",
                        "scopes": sorted(
                            __import__("mailbroker.google", fromlist=["SCOPES"]).SCOPES
                        ),
                    },
                )
            except BrokerError as error:
                code = (
                    "rerun_mail_auth"
                    if str(error) == "rerun_mail_auth"
                    else "mail_unavailable"
                )
                self.respond(503, {"error": code})
            except Exception:  # noqa: BLE001 - redact all failures at the secret boundary
                self.respond(503, {"error": "mail_unavailable"})

        def do_POST(self):
            if self.path != "/mcp":
                return self.respond(404, {"error": "not_found"})
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer ") or not broker.authorized(auth[7:]):
                return self.respond(401, {"error": "unauthorized"})
            # Browser cross-origin requests cannot use the broker as an oracle.
            if self.headers.get("Origin"):
                return self.respond(403, {"error": "origin_denied"})
            if (
                self.headers.get_content_type() != "application/json"
                or self.headers.get("Transfer-Encoding")
            ):
                return self.respond(415, {"error": "invalid_content_type"})
            try:
                length = int(self.headers.get("Content-Length", "-1"))
            except ValueError:
                length = -1
            if length < 1 or length > MAX_BODY:
                return self.respond(413, {"error": "request_too_large"})
            try:
                raw = self.rfile.read(length)
                if len(raw) != length:
                    raise ValueError
                value = json.loads(raw)
                result = rpc(broker, value)
            except (ValueError, TypeError, RecursionError):
                return self.respond(400, {"error": "invalid_request"})
            except Exception:  # noqa: BLE001 - redact all failures at the secret boundary
                return self.respond(503, {"error": "broker_unavailable"})
            self.respond(202 if result is None else 200, result)

    return ThreadingHTTPServer((host, port), Handler)
