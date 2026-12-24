"""Run INSIDE the pinned image, offline; output only non-secret evidence."""

import importlib.util
import io
import json
import logging
import os
import secrets
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml


def main():
    with tempfile.TemporaryDirectory(prefix="brain-probe-") as temporary:
        root = Path(temporary)
        os.environ["HERMES_HOME"] = str(root)
        # Private fixture created in the container; never a live token.
        token = secrets.token_urlsafe(32)
        (root / "secrets").mkdir(mode=0o700)
        secret = root / "secrets/brain_mcp.env"
        secret.write_text("BRAIN_MCP_TOKEN=" + token + "\n")
        secret.chmod(0o600)
        guard_spec = importlib.util.spec_from_file_location(
            "brain_guard", "/fixture/scripts/hermes_brain.py"
        )
        guard = importlib.util.module_from_spec(guard_spec)
        guard_spec.loader.exec_module(guard)
        access_env = {
            "GROWTH_BRAIN_ENABLED": "true",
            "GROWTH_BRAIN_OWNER_ID": "1001",
            "TELEGRAM_ALLOWED_USERS": "1001",
        }
        (root / "config.yaml").write_bytes(
            Path("/fixture/config/hermes/config.yaml").read_bytes()
        )
        guard.sync(root, access_env)
        cfg = yaml.safe_load((root / "config.yaml").read_text())
        from gateway.config import GatewayConfig, Platform

        assert (
            GatewayConfig.from_dict(cfg).get_unauthorized_dm_behavior(Platform.TELEGRAM)
            == "ignore"
        )
        print("Telegram unauthorized DM policy: ignore_supported=true")
        cfg["secrets"] = {
            "command": {
                "enabled": True,
                "command": f"cat {secret}",
                "helper_timeout_seconds": 3,
            }
        }
        cfg["mcp_servers"]["brain"]["enabled"] = True
        (root / "config.yaml").write_text(yaml.safe_dump(cfg))
        from hermes_cli.env_loader import load_hermes_dotenv

        load_hermes_dotenv(hermes_home=root)
        from tools.mcp.transport import _interpolate_env_vars

        assert (
            _interpolate_env_vars(cfg["mcp_servers"]["brain"]["headers"])[
                "Authorization"
            ]
            == "Bearer " + token
        )
        from terminal_backends.local import _sanitize_subprocess_env
        from tools.code_execution_env import _scrub_child_env

        for name, env in [
            ("terminal", _sanitize_subprocess_env(dict(os.environ))),
            ("execute_code", _scrub_child_env(dict(os.environ))),
        ]:
            assert "BRAIN_MCP_TOKEN" not in env
            result = subprocess.run(
                ["python", "-c", 'import os; print("BRAIN_MCP_TOKEN" in os.environ)'],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            assert result.stdout.strip() == "False"
            print(f"Q1 {name}: child_token_present=false")
        print("Q2 root: helper_before_header=true")
        from agent.secret_scope import (
            build_profile_secret_scope,
            get_secret,
            reset_secret_scope,
            set_multiplex_active,
            set_secret_scope,
        )
        from hermes_cli.config import load_config
        from hermes_constants import (
            reset_hermes_home_override,
            set_hermes_home_override,
        )
        from tools.toolsets import _get_platform_tools

        set_multiplex_active(True)
        for profile in sorted(Path("/fixture/config/hermes/profiles").iterdir()):
            if not (profile / "config.yaml").exists():
                continue
            home = root / "profiles" / profile.name
            home.mkdir(parents=True)
            (home / "config.yaml").write_bytes((profile / "config.yaml").read_bytes())
            override = set_hermes_home_override(home)
            scope = set_secret_scope(
                build_profile_secret_scope(home), profile_home=str(home)
            )
            try:
                config = load_config()
                assert "brain" not in config.get("mcp_servers", {})
                assert not config.get("secrets", {}).get("command", {}).get("enabled")
                assert get_secret("BRAIN_MCP_TOKEN") is None
                assert "brain" not in _get_platform_tools(config, "telegram")
                print(
                    f"Q2 {profile.name}: inherited_mcp=false inherited_helper=false inherited_token=false"
                )
            finally:
                reset_secret_scope(scope)
                reset_hermes_home_override(override)
        set_multiplex_active(False)
        # Approve a fixture user through the real native pairing flow. It writes
        # both the grant store and the private dotenv allowlist; both must gate recall.
        from gateway.pairing import PairingStore

        previous_users = os.environ.get("TELEGRAM_ALLOWED_USERS")
        os.environ["TELEGRAM_ALLOWED_USERS"] = "1001"
        (root / ".env").write_text("TELEGRAM_ALLOWED_USERS=1001\n")
        try:
            store = PairingStore()
            code = store.generate_code("telegram", "2002", "fixture-peer")
            assert code is not None
            assert store.approve_code("telegram", code) is not None
            assert store.is_approved("telegram", "2002")
            assert guard.exposure_reason(access_env, root) is not None
            # Still blocked by the store if the mirrored allowlist is owner-only.
            (root / ".env").write_text("TELEGRAM_ALLOWED_USERS=1001\n")
            assert guard.exposure_reason(access_env, root) is not None
            guard.sync(root, access_env)
            assert not yaml.safe_load((root / "config.yaml").read_text())[
                "mcp_servers"
            ]["brain"]["enabled"]
            assert store.revoke("telegram", "2002")
            assert guard.exposure_reason(access_env, root) is None
            print(
                "Native pairing flow: approved_peer_disables_recall=true revoke_recovers_owner_gate=true"
            )
        finally:
            if previous_users is None:
                os.environ.pop("TELEGRAM_ALLOWED_USERS", None)
            else:
                os.environ["TELEGRAM_ALLOWED_USERS"] = previous_users
            (root / "config.yaml").write_text(yaml.safe_dump(cfg))
        assert "brain" in _get_platform_tools(cfg, "telegram")
        cron = _get_platform_tools(cfg, "cron")
        from cron.scheduler import _resolve_cron_enabled_toolsets

        default_job = _resolve_cron_enabled_toolsets({}, cfg)
        explicit_job = _resolve_cron_enabled_toolsets(
            {"enabled_toolsets": ["memory"]}, cfg
        )
        print(
            "AC3 current="
            + json.dumps(
                {
                    "root_telegram_brain": True,
                    "cron_platform_brain": "brain" in cron,
                    "cron_default_job_brain": "brain" in default_job,
                    "cron_explicit_job_brain": "brain" in explicit_job,
                },
                sort_keys=True,
            )
        )
        assert "brain" not in cron and "brain" not in default_job
        assert "brain" in explicit_job
        spec = importlib.util.spec_from_file_location(
            "brain_cron", "/fixture/scripts/hermes_brain_cron.py"
        )
        checker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(checker)
        cron_dir = root / "cron"
        cron_dir.mkdir(exist_ok=True)

        def audit(jobs):
            (cron_dir / "jobs.json").write_text(json.dumps({"jobs": jobs}))
            return checker.audit(root)

        assert audit([{"id": "default"}]) == []
        assert audit([{"id": "exposed", "enabled_toolsets": ["memory"]}]) == ["exposed"]
        assert audit([{"id": "alias", "enabled_toolsets": ["mcp-brain"]}]) == ["alias"]
        assert audit([{"id": "safe", "enabled_toolsets": ["memory", "no_mcp"]}]) == []
        assert audit([{"id": "empty", "enabled_toolsets": []}]) == []
        assert audit([{"id": "bad-type", "enabled_toolsets": "memory"}]) == ["bad-type"]
        assert audit(
            [{"id": "unknown", "enabled_toolsets": ["unresolvable-toolset"]}]
        ) == ["unknown"]
        assert audit(
            [{"id": "bad\nPRIVATE-CANARY", "enabled_toolsets": ["memory"]}]
        ) == ["invalid-id"]
        print(
            "AC3 cron: default_brain=false per_job_exposure_detected=true no_mcp_ok=true invalid_job_closed=true"
        )
        for command in [["hermes", "config", "show"], ["hermes", "mcp", "list"]]:
            result = subprocess.run(
                command, capture_output=True, text=True, check=False
            )
            assert result.returncode == 0
            assert token not in result.stdout + result.stderr
        import asyncio

        import httpx
        from hermes_cli import web_server

        async def dashboard_roundtrip():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=web_server.app),
                base_url="http://127.0.0.1",
            ) as client:
                denied = await client.get("/api/config")
                assert denied.status_code == 401
                assert token not in denied.text
                headers = {"X-Hermes-Session-Token": web_server._SESSION_TOKEN}
                response = await client.get("/api/config", headers=headers)
                assert response.status_code == 200
                dashboard_config = response.json()
                dashboard_hits = response.text.count(token)
                saved = await client.put(
                    "/api/config", json={"config": dashboard_config}, headers=headers
                )
                assert saved.status_code == 200
                assert token not in saved.text
                return dashboard_hits

        dashboard_hits = asyncio.run(dashboard_roundtrip())
        raw = (root / "config.yaml").read_text()
        on_disk = yaml.safe_load(raw)
        placeholder_ok = (
            on_disk["mcp_servers"]["brain"]["headers"]["Authorization"]
            == "Bearer ${BRAIN_MCP_TOKEN}"
        )
        print(
            f"Dashboard: unauth_status=401 unauth_canary_hits=0 authenticated_canary_hits={dashboard_hits} roundtrip_placeholder={placeholder_ok} disk_canary_hits={raw.count(token)}"
        )
        assert placeholder_ok and token not in raw
        # Exercise the real deploy backup command using only private disposable state.
        sandbox = root / "backup-sandbox"
        (sandbox / "data").mkdir(parents=True)
        shutil.copytree(
            root,
            sandbox / "data/hermes",
            ignore=shutil.ignore_patterns("backup-sandbox"),
        )
        shutil.copyfile("/fixture/deploy.sh", sandbox / "deploy.sh")
        (sandbox / "backups").mkdir()
        (sandbox / "backups/hermes-config-roundtrip.yaml").write_text(raw)
        result = subprocess.run(
            ["bash", "deploy.sh", "hermes", "backup"],
            cwd=sandbox,
            capture_output=True,
            check=False,
        )
        assert result.returncode == 0
        assert token.encode() not in result.stdout + result.stderr
        for path in (sandbox / "backups").glob("*.yaml"):
            assert token not in path.read_text()
        for path in (sandbox / "backups").glob("*.tar.gz"):
            with tarfile.open(path) as archive:
                assert not any(
                    name.startswith("data/hermes/secrets")
                    for name in archive.getnames()
                )
                for member in archive.getmembers():
                    if member.isfile():
                        assert token.encode() not in archive.extractfile(member).read()
        print(
            "Dashboard roundtrip: live_yaml_hits=0 config_backup_hits=0 tar_member_hits=0"
        )

        # Exercise Hermes's HTTP transport with authentication/rate-limit/timeout
        # failures at debug level, keeping captured log contents private.
        class FailureHandler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                if self.path == "/slow":
                    time.sleep(0.2)
                self.send_response(429 if self.path == "/busy" else 401)
                self.send_header("Content-Length", "0")
                self.end_headers()

        class FailureServer(ThreadingHTTPServer):
            def handle_error(self, *_):
                pass  # A timed-out fixture client may close before headers are sent.

        from tools.mcp.transport import _build_mcp_http_client

        logs = io.StringIO()
        log_handler = logging.StreamHandler(logs)
        loggers = [
            logging.getLogger(name) for name in ["httpx", "httpcore", "tools.mcp"]
        ]
        levels = [logger.level for logger in loggers]
        server = FailureServer(("127.0.0.1", 0), FailureHandler)
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        for logger in loggers:
            logger.setLevel(logging.DEBUG)
            logger.addHandler(log_handler)
        try:

            async def transport_failures():
                for route in ["/auth", "/busy", "/slow"]:
                    url = f"http://127.0.0.1:{server.server_port}" + route
                    async with _build_mcp_http_client(
                        httpx,
                        url,
                        headers={"Authorization": "Bearer " + token},
                        timeout=httpx.Timeout(0.05),
                        ssl_verify=True,
                        client_cert=None,
                    ) as client:
                        try:
                            response = await client.post(
                                url, json={"jsonrpc": "2.0", "id": 1, "method": "ping"}
                            )
                            response.raise_for_status()
                            raise AssertionError("Expected transport failure")
                        except (httpx.HTTPStatusError, httpx.TimeoutException):
                            pass

            asyncio.run(transport_failures())
            assert token not in logs.getvalue()
        finally:
            for logger, level in zip(loggers, levels, strict=True):
                logger.removeHandler(log_handler)
                logger.setLevel(level)
            server.shutdown()
            worker.join()
            server.server_close()
        print("MCP HTTP 401/429/timeout at debug: canary_hits=0")


if __name__ == "__main__":
    main()
