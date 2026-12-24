"""Hermes recall template, single-owner deploy gate and warning-only availability."""

import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "hermes_brain", ROOT / "scripts/hermes_brain.py"
)
brain = importlib.util.module_from_spec(spec)
spec.loader.exec_module(brain)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.path = self.home / "config.yaml"
        self.path.write_bytes((ROOT / "config/hermes/config.yaml").read_bytes())
        self.env = {
            "GROWTH_BRAIN_ENABLED": "true",
            "GROWTH_BRAIN_OWNER_ID": "1001",
            "TELEGRAM_ALLOWED_USERS": "1001",
        }

    def reconcile(self, env):
        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            brain.sync(self.home, env)
        return yaml.safe_load(self.path.read_text()), output.getvalue()

    def test_template_allowlist_helper_and_scope(self):
        template = yaml.safe_load(self.path.read_text())
        self.assertEqual(template["mcp_servers"]["brain"], brain.SERVER)
        self.assertEqual(template["secrets"]["command"], brain.COMMAND)
        self.assertIn("no_mcp", template["platform_toolsets"]["cron"])
        self.assertNotIn(
            "BRAIN_MCP_TOKEN", template["terminal"].get("env_passthrough", [])
        )
        for profile in (ROOT / "config/hermes/profiles").glob("*/config.yaml"):
            config = yaml.safe_load(profile.read_text())
            self.assertNotIn("brain", config.get("mcp_servers", {}))
            self.assertNotIn("command", config.get("secrets", {}))

    def test_single_owner_gate_and_no_id_disclosure(self):
        safe, warnings = self.reconcile(self.env)
        self.assertTrue(safe["mcp_servers"]["brain"]["enabled"])
        self.assertIn("brain-token --client hermes", warnings)
        for override in [
            {"TELEGRAM_ALLOWED_USERS": "1001,2002"},
            {"TELEGRAM_ALLOWED_USERS": ""},
            {"GROWTH_BRAIN_OWNER_ID": ""},
            {"TELEGRAM_GROUP_ALLOWED_USERS": "1001"},
            {"TELEGRAM_GROUP_ALLOWED_CHATS": "-100123"},
        ]:
            config, warnings = self.reconcile({**self.env, **override})
            self.assertFalse(config["mcp_servers"]["brain"]["enabled"])
            for identifier in ["1001", "2002", "-100123"]:
                self.assertNotIn(identifier, warnings)

    def test_disable_after_enable_and_repeated_sync(self):
        self.reconcile(self.env)
        for flag in [None, "", "false", "TRUE", "1", '"true"', " true"]:
            env = dict(self.env)
            env.pop("GROWTH_BRAIN_ENABLED")
            if flag is not None:
                env["GROWTH_BRAIN_ENABLED"] = flag
            for _ in range(2):
                config, warnings = self.reconcile(env)
                self.assertFalse(config["mcp_servers"]["brain"]["enabled"])
                self.assertNotIn("credential missing", warnings)
        # A subsequent template deep merge cannot win over final reconciliation.
        self.path.write_bytes((ROOT / "config/hermes/config.yaml").read_bytes())
        config, _ = self.reconcile(self.env)
        self.assertTrue(config["mcp_servers"]["brain"]["enabled"])

    def test_passthrough_and_unsafe_config_fail_closed(self):
        config = yaml.safe_load(self.path.read_text())
        config["terminal"]["env_passthrough"] = ["BRAIN_*"]
        self.path.write_text(yaml.safe_dump(config))
        result, _ = self.reconcile(self.env)
        self.assertFalse(result["mcp_servers"]["brain"]["enabled"])
        self.path.unlink()
        target = self.home / "target"
        target.write_text("unchanged")
        self.path.symlink_to(target)
        with self.assertRaises(ValueError):
            self.reconcile(self.env)
        self.assertEqual(target.read_text(), "unchanged")

    def test_availability_warns_without_exposing_token(self):
        self.reconcile(self.env)
        with contextlib.redirect_stderr(io.StringIO()) as output:
            brain.doctor(self.home, self.env)
        self.assertIn("WARN Brain MCP unavailable", output.getvalue())
        with (
            patch.object(brain, "secret", return_value="fixture-private"),
            patch.object(brain.http.client, "HTTPConnection") as connection,
        ):
            connection.return_value.getresponse.return_value.status = 401
            with contextlib.redirect_stderr(io.StringIO()) as output:
                brain.doctor(
                    self.home, {**self.env, "GROWTH_BRAIN_MCP_BIND": "0.0.0.0"}
                )
            self.assertIn("not loopback", output.getvalue())
            self.assertNotIn("fixture-private", output.getvalue())

    def test_dashboard_bind_warns_in_doctor_and_sync(self):
        for bind in ["0.0.0.0", "192.0.2.17", "::", "external.invalid"]:
            env = {
                **self.env,
                "GROWTH_BRAIN_ENABLED": "false",
                "HERMES_DASHBOARD_BIND": bind,
            }
            with contextlib.redirect_stderr(io.StringIO()) as output:
                brain.doctor(self.home, env)
            self.assertIn(
                "WARN HERMES_DASHBOARD_BIND is not loopback", output.getvalue()
            )
            self.assertNotIn(bind, output.getvalue())
            _, warnings = self.reconcile(env)
            self.assertIn("WARN HERMES_DASHBOARD_BIND is not loopback", warnings)
        for bind in ["", "127.0.0.1", "127.0.0.2", "::1", "[::1]", "localhost"]:
            with contextlib.redirect_stderr(io.StringIO()) as output:
                brain.doctor(self.home, {"HERMES_DASHBOARD_BIND": bind})
            self.assertEqual(output.getvalue(), "")

    def test_quoted_opt_in_matches_other_dotenv_values(self):
        env_path = self.home / "fixture.env"
        for raw, expected in [
            ('"true"', True),
            ("'true'", True),
            ('"false"', False),
            ('"TRUE"', False),
        ]:
            env_path.write_text(
                f"GROWTH_BRAIN_ENABLED={raw}\nGROWTH_BRAIN_OWNER_ID=1001\nTELEGRAM_ALLOWED_USERS=1001\n"
            )
            env = brain.env_values(env_path)
            config, _ = self.reconcile(env)
            self.assertEqual(config["mcp_servers"]["brain"]["enabled"], expected)
