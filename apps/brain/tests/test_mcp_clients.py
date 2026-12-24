"""Named credentials, revocation and internal authority security regressions."""

import hashlib
import hmac
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_mcp as original
from brain.mcp import server, validate_internal_host
from brain.mcp_token import (
    generate,
    load_digests,
    revoke,
    validate_client,
    write_hermes_secret,
)


class ClientTests(unittest.TestCase):
    setUp = original.MCPTests.setUp
    request = original.MCPTests.request

    def test_rotate_revoke_without_restart_and_no_short_circuit(self):
        hermes = generate(self.root, "hermes")
        other = generate(self.root, "editor")
        with patch(
            "brain.mcp.hmac.compare_digest", wraps=hmac.compare_digest
        ) as compare:
            self.assertEqual(self.request(token=hermes)[0], 200)
            self.assertEqual(compare.call_count, 3)
        replacement = generate(self.root, "hermes")
        self.assertEqual(self.request(token=hermes)[0], 401)
        self.assertEqual(self.request(token=replacement)[0], 200)
        revoke(self.root, "hermes")
        self.assertEqual(self.request(token=replacement)[0], 401)
        self.assertEqual(self.request(token=other)[0], 200)
        self.assertEqual(self.request()[0], 200)

    def test_named_only_start_and_bad_client_isolated(self):
        token = generate(self.root, "hermes")
        (self.root / "secrets/mcp_token.sha256").unlink()
        httpd = server(self.root, port=0)
        httpd.server_close()
        generate(self.root, "broken")
        path = self.root / "secrets/mcp_tokens/broken.sha256"
        for contents in ["", "x" * 64, "a" * 63, "a" * 66, "\u00e9" * 32]:
            path.write_text(contents)
            self.assertEqual(self.request(token=token)[0], 200)
        path.chmod(0o644)
        self.assertEqual(self.request(token=token)[0], 200)
        path.unlink()
        path.symlink_to(self.root / "brain.db")
        self.assertEqual(self.request(token=token)[0], 200)
        (path.parent / ".token-temp").write_text("ignored")
        self.assertEqual(set(load_digests(self.root)), {"hermes"})

    def test_named_directory_links_modes_and_count_fail_closed(self):
        token = generate(self.root, "hermes")
        directory = self.root / "secrets/mcp_tokens"
        directory.chmod(0o755)
        self.assertEqual(self.request(token=token)[0], 401)
        self.assertEqual(self.request()[0], 200)
        directory.chmod(0o700)
        for i in range(31):
            generate(self.root, f"client-{i}")
        with self.assertRaises(ValueError):
            generate(self.root, "overflow")
        extra = directory / "overflow.sha256"
        extra.write_text("a" * 64)
        extra.chmod(0o600)
        self.assertEqual(self.request(token=token)[0], 401)
        extra.unlink()
        moved = directory.with_name("moved")
        directory.rename(moved)
        directory.symlink_to(moved, target_is_directory=True)
        self.assertEqual(self.request(token=token)[0], 401)
        with self.assertRaises(OSError):
            generate(self.root, "hermes")

    def test_bad_legacy_digest_logs_name_while_named_client_stays_valid(self):
        token = generate(self.root, "hermes")
        legacy = self.root / "secrets/mcp_token.sha256"
        legacy.chmod(0o644)
        with self.assertLogs("brain.mcp_token", level="WARNING") as logs:
            self.assertEqual(self.request(token=token)[0], 200)
        self.assertEqual(
            logs.output,
            ["WARNING:brain.mcp_token:Brain MCP unsafe token file: default"],
        )
        self.assertTrue(
            all(token not in line and self.token not in line for line in logs.output)
        )

    def test_internal_authority_origin_and_gate_order(self):
        self.assertEqual(validate_internal_host("brain"), "brain")
        # Existing fixture owns its cleanup, so use a separate listener.
        import http.client
        import json
        import threading

        httpd = server(self.root, port=0, internal_host="brain")
        thread = threading.Thread(target=httpd.serve_forever)
        thread.start()
        try:

            def request(host="brain:8771", origin=None, token=None, path="/mcp"):
                conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port)
                headers = {
                    "Host": host,
                    "Authorization": "Bearer " + (token or self.token),
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                }
                if origin is not None:
                    headers["Origin"] = origin
                conn.request(
                    "POST",
                    path,
                    json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
                    headers,
                )
                response = conn.getresponse()
                response.read()
                status = response.status
                conn.close()
                return status

            self.assertEqual(request(), 200)
            for origin in ["", "http://brain:8771", "http://evil.invalid"]:
                self.assertEqual(request(origin=origin), 403)
            for host in ["brain", "brain:8772", "evil:8771"]:
                self.assertEqual(request(host=host, token="wrong", path="/no"), 403)
            self.assertEqual(request(token="wrong", path="/no"), 404)
            self.assertEqual(request(token="wrong"), 401)
        finally:
            httpd.shutdown()
            thread.join()
            httpd.server_close()


class StorageTests(unittest.TestCase):
    def test_invalid_names_and_internal_hosts(self):
        for name in ["default", "../x", "", "X", "a" * 33, "a/b"]:
            with self.assertRaises(ValueError):
                validate_client(name)
        for host in ["Brain", "*", "a.b", "brain:8771", "-brain", "a" * 64, "brain\n"]:
            with self.assertRaises(ValueError):
                validate_internal_host(host)

    def test_plaintext_private_atomic_and_symlink_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            token = generate(root / "brain", "hermes")
            home = root / "hermes"
            write_hermes_secret(home, token, os.getuid(), os.getgid())
            path = home / "secrets/brain_mcp.env"
            self.assertEqual(path.read_text(), f"BRAIN_MCP_TOKEN={token}\n")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(
                load_digests(root / "brain")["hermes"],
                hashlib.sha256(token.encode()).digest(),
            )
            path.unlink()
            target = home / "untouched"
            target.write_text("unchanged")
            path.symlink_to(target)
            with self.assertRaises(ValueError):
                write_hermes_secret(home, token, os.getuid(), os.getgid())
            self.assertEqual(target.read_text(), "unchanged")
