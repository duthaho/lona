"""Smoke the built sidecar with real loopback publishing and private disposable state.

PYTHONPATH=apps/brain python3 tests/brain_mcp_container_test.py <image-tag>
No provider/Telegram jobs are queued. Always removes the exact container it starts.
"""

import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from brain.mcp_token import generate, revoke

image = sys.argv[1]
name = "duth-283-mcp-" + uuid.uuid4().hex[:12]
Path("output").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir="output") as directory:
    root = Path(directory).resolve()
    data = root / "data"
    token = generate(data)
    hermes_token = generate(data, "hermes")
    config = root / "hermes.yaml"
    config.write_text("model:\n  provider: openrouter\n  default: fixture:free\n")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    args = [
        "docker",
        "run",
        "--detach",
        "--rm",
        "--name",
        name,
        "--read-only",
        "--tmpfs",
        "/tmp",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges:true",
        "-p",
        f"127.0.0.1:{port}:8771",
        "-v",
        f"{data}:/data",
        "-v",
        f"{config}:/config/hermes.yaml:ro",
    ]
    for key, value in {
        "GROWTH_BRAIN_ENABLED": "true",
        "GROWTH_BRAIN_OWNER_ID": "1001",
        "TELEGRAM_ALLOWED_USERS": "1001",
        "GROWTH_BRAIN_INTERNAL_TOKEN": "fixture-" + "x" * 40,
        "GROWTH_BRAIN_MCP_PORT": str(port),
        "GROWTH_BRAIN_MCP_INTERNAL_HOST": "brain",
    }.items():
        args += ["-e", key + "=" + value]
    try:
        subprocess.run(args + [image], check=True, capture_output=True)
        for attempt in range(100):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
            try:
                conn.request(
                    "POST",
                    "/mcp",
                    json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),
                    {
                        "Authorization": "Bearer " + token,
                        "Accept": "application/json, text/event-stream",
                        "Content-Type": "application/json",
                    },
                )
                response = conn.getresponse()
                assert response.status == 200, response.status
                assert len(json.loads(response.read())["result"]["tools"]) == 4
                break
            except (OSError, http.client.HTTPException):
                if attempt == 99:
                    raise
                time.sleep(0.1)
            finally:
                conn.close()
        bindings = json.loads(subprocess.check_output(["docker", "inspect", name]))[0][
            "NetworkSettings"
        ]["Ports"]
        assert bindings["8771/tcp"] == [{"HostIp": "127.0.0.1", "HostPort": str(port)}]
        assert not bindings.get("8770/tcp")
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        conn.request("POST", "/mcp", "{}", {"Authorization": "Bearer wrong"})
        response = conn.getresponse()
        assert response.status == 401
        response.read()
        conn.close()

        def internal_request(credential, origin=None):
            client = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            headers = {
                "Host": "brain:8771",
                "Authorization": "Bearer " + credential,
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            }
            if origin is not None:
                headers["Origin"] = origin
            client.request(
                "POST", "/mcp", '{"jsonrpc":"2.0","id":2,"method":"ping"}', headers
            )
            response = client.getresponse()
            status = response.status
            response.read()
            client.close()
            return status

        assert internal_request(hermes_token) == 200
        assert internal_request(hermes_token, "http://brain:8771") == 403
        replacement = generate(data, "hermes")
        assert internal_request(hermes_token) == 401
        assert internal_request(replacement) == 200
        revoke(data, "hermes")
        assert internal_request(replacement) == 401
        assert internal_request(token) == 200
        logs = subprocess.run(["docker", "logs", name], check=True, capture_output=True)
        for credential in [token, hermes_token, replacement]:
            assert credential.encode() not in logs.stdout + logs.stderr
        print(
            "Named Hermes: internal Host, Origin rejection, rotate/revoke without restart, log canary PASS"
        )
        print(
            "Docker sidecar: loopback MCP listener, four tools, auth, unpublished ingest PASS"
        )
    finally:
        subprocess.run(
            ["docker", "rm", "--force", name], capture_output=True, check=False
        )
