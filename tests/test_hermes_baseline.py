import copy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from hermes_baseline import migrate


class BaselineTest(unittest.TestCase):
    def setUp(self):
        self.baseline = yaml.safe_load(
            (ROOT / "config/hermes/baseline.yaml").read_text()
        )

    def test_templates_and_profiles_are_already_migrated(self):
        for path in [
            ROOT / "config/hermes/config.yaml",
            *sorted((ROOT / "config/hermes/profiles").glob("*/config.yaml")),
        ]:
            with self.subTest(path=path):
                config = yaml.safe_load(path.read_text())
                self.assertNotIn("fallback_model", config)
                self.assertEqual(config, migrate(config, self.baseline))
                self.assertEqual(config["approvals"], self.baseline["approvals"])

    def test_migrates_old_config_preserving_operator_data_and_stricter_policy(self):
        config = {
            "model": {"provider": "custom", "default": "owner-choice"},
            "fallback_model": {"provider": "openrouter", "model": "fallback"},
            "command_allowlist": [
                "delete in root path",
                "script execution via heredoc",
                "owner-rule",
            ],
            "approvals": {
                "mode": "manual",
                "deny": ["owner-block"],
                "tools": {"*send*": "deny", "owner-tool": "deny"},
            },
            "mcp_servers": {"owner": {"headers": {"Authorization": "synthetic"}}},
            "platform_toolsets": {"telegram": ["file", "owner-toolset"]},
        }
        original = copy.deepcopy(config)
        result = migrate(config, self.baseline)
        self.assertEqual(config, original)
        self.assertEqual(result["model"], config["model"])
        self.assertEqual(result["fallback_providers"], [config["fallback_model"]])
        self.assertEqual(result["command_allowlist"], ["owner-rule"])
        self.assertEqual(result["approvals"]["mode"], "manual")
        self.assertIn("owner-block", result["approvals"]["deny"])
        self.assertEqual(result["approvals"]["tools"]["*send*"], "deny")
        self.assertEqual(result["mcp_servers"], config["mcp_servers"])
        self.assertEqual(result["platform_toolsets"], config["platform_toolsets"])
        self.assertEqual(result, migrate(result, self.baseline))

    def test_new_chain_takes_precedence_including_explicit_empty(self):
        for chain in ([], [{"provider": "custom", "model": "new"}]):
            result = migrate(
                {"fallback_model": {"model": "old"}, "fallback_providers": chain},
                self.baseline,
            )
            self.assertEqual(result["fallback_providers"], chain)
            self.assertNotIn("fallback_model", result)

    def test_invalid_policy_types_are_rejected(self):
        for config in [
            {"command_allowlist": "rm"},
            {"approvals": {"deny": "rm *"}},
            {"approvals": {"tools": ["send_message"]}},
        ]:
            with self.subTest(config=config), self.assertRaises(TypeError):
                migrate(config, self.baseline)

    def test_plan_and_invalid_profile_do_not_modify_any_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            main = home / "config.yaml"
            main.write_text("fallback_model: {provider: openrouter, model: old}\n")
            main.chmod(0o640)
            before = main.read_bytes()
            command = [
                sys.executable,
                str(ROOT / "scripts/hermes_baseline.py"),
                "--home",
                str(home),
                "--baseline",
                str(ROOT / "config/hermes/baseline.yaml"),
            ]
            planned = subprocess.run(
                [*command, "--check"], capture_output=True, text=True, check=False
            )
            self.assertEqual(planned.returncode, 0, planned.stderr)
            self.assertIn("1 config(s) would change", planned.stdout)
            self.assertEqual(main.read_bytes(), before)
            profile = home / "profiles/bad/config.yaml"
            profile.parent.mkdir(parents=True)
            profile.write_text("approvals: [synthetic-secret: [\n")
            failed = subprocess.run(
                command, capture_output=True, text=True, check=False
            )
            self.assertNotEqual(failed.returncode, 0)
            self.assertNotIn("synthetic-secret", failed.stderr)
            self.assertEqual(main.read_bytes(), before)
            profile.unlink()
            applied = subprocess.run(
                command, capture_output=True, text=True, check=False
            )
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertEqual(main.stat().st_mode & 0o777, 0o640)
            applied = subprocess.run(
                command, capture_output=True, text=True, check=False
            )
            self.assertIn("0 config(s) migrated", applied.stdout)


if __name__ == "__main__":
    unittest.main()
