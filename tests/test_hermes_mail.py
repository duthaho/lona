"""Mail deployment gates, rollback, backups and static Compose isolation."""

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location(
    "hermes_mail", ROOT / "scripts/hermes_mail.py"
)
mail = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mail)


class MailConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT.parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        shutil.copytree(ROOT / "config/hermes-mail", self.root / "config/hermes-mail")
        (self.root / ".env").write_text(
            "MAIL_TELEGRAM_OWNER_ID=1001\nHERMES_UID=1000\nMAILBROKER_UID=10701\n"
        )
        mail.sync(self.root)
        self.home = self.root / "data/hermes-mail"
        (self.home / "secrets").mkdir(mode=0o700)
        (self.home / "secrets/mailbroker.env").write_text(
            "MAILBROKER_TOKEN=CLIENT_CANARY\n"
        )
        (self.home / "secrets/mailbroker.env").chmod(0o600)
        (self.home / ".env").write_text(
            "TELEGRAM_BOT_TOKEN=123:BOT_CANARY\nTELEGRAM_ALLOWED_USERS=1001\nTELEGRAM_GROUP_ALLOWED_CHATS=\n"
        )
        (self.home / ".env").chmod(0o600)

    def test_H5_owner_groups_and_runtime_config_drift(self):
        mail.validate_home(self.root)
        env_path = self.home / ".env"
        good = env_path.read_text()
        for changed in (
            good.replace("=1001", "=1001,2002"),
            good.replace("CHATS=\n", "CHATS=-1001\n"),
            good + "OPENROUTER_API_KEY=CANARY\n",
        ):
            env_path.write_text(changed)
            with self.assertRaises(ValueError):
                mail.validate_home(self.root)
        env_path.write_text(good)
        cfg = yaml.safe_load((self.home / "config.yaml").read_text())
        cfg["platform_toolsets"]["telegram"].append("terminal")
        (self.home / "config.yaml").write_text(yaml.safe_dump(cfg))
        with self.assertRaises(ValueError):
            mail.validate_home(self.root)
        mail.sync(self.root)
        mail.validate_home(self.root)
        (self.root / ".env").write_text(
            "MAIL_TELEGRAM_OWNER_ID=1001\nHERMES_UID=10701\nMAILBROKER_UID=10701\n"
        )
        with self.assertRaises(ValueError):
            mail.validate_home(self.root)

    def test_H5_persisted_pairing_cannot_widen_access(self):
        for relative in (
            "pairing/telegram-approved.json",
            "platforms/pairing/telegram-approved.json",
        ):
            path = self.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"2002": {}}))
            with self.assertRaises(ValueError):
                mail.validate_home(self.root)
            path.write_text(json.dumps({"1001": {}}))
            mail.validate_home(self.root)
            path.unlink()
        path = self.home / "pairing/telegram-approved.json"
        path.symlink_to(self.root / ".env")
        with self.assertRaises(ValueError):
            mail.validate_home(self.root)

    def test_H6_main_gateway_no_mail_and_all_templates_have_denies(self):
        home = self.root / "data/hermes"
        home.mkdir()
        (home / "config.yaml").write_text("mcp_servers: {mailbroker: {}}")
        with self.assertRaises(ValueError):
            mail.main_boundary(self.root)
        (home / "config.yaml").write_text("mcp_servers: {}")
        profile = home / "profiles/developer"
        profile.mkdir(parents=True)
        (profile / "config.yaml").write_text(
            'secrets: {command: "echo MAILBROKER_TOKEN"}'
        )
        with self.assertRaises(ValueError):
            mail.main_boundary(self.root)
        for path in [
            ROOT / "config/hermes/config.yaml",
            ROOT / "config/hermes/baseline.yaml",
            *ROOT.glob("config/hermes/profiles/*/config.yaml"),
        ]:
            cfg = yaml.safe_load(path.read_text())
            self.assertNotIn("mailbroker", cfg.get("mcp_servers", {}))
            self.assertEqual(cfg["approvals"]["tools"]["mcp_*forward*"], "deny")

    def test_C4_backup_merge_secrets_absent(self):
        base, exported = self.root / "base.tar.gz", self.root / "broker.tar"
        with tarfile.open(base, "w:gz") as archive:
            item = tarfile.TarInfo("data/hermes-mail/sessions/test")
            item.size = 7
            archive.addfile(item, io.BytesIO(b"content"))
        with tarfile.open(exported, "w") as archive:
            for name in ("state.db", "audit.log"):
                item = tarfile.TarInfo("data/mailbroker/" + name)
                item.size = 5
                archive.addfile(item, io.BytesIO(b"state"))
        mail.merge_backup(base, exported)
        with tarfile.open(base) as archive:
            self.assertEqual(
                set(archive.getnames()),
                {
                    "data/hermes-mail/sessions/test",
                    "data/mailbroker/state.db",
                    "data/mailbroker/audit.log",
                },
            )
        self.assertEqual(base.stat().st_mode & 0o777, 0o600)
        with tarfile.open(exported, "w") as archive:
            archive.add(
                self.home / ".env", arcname="data/mailbroker/secrets/google_oauth.json"
            )
        before = base.read_bytes()
        with self.assertRaises(ValueError):
            mail.merge_backup(base, exported)
        self.assertEqual(base.read_bytes(), before)
        for script in ("deploy.sh", "scripts/selfupdate.sh"):
            text = (ROOT / script).read_text()
            self.assertIn("--exclude='data/hermes-mail/.env'", text)
            self.assertIn("--exclude='data/hermes-mail/secrets'", text)
            self.assertIn("mail_export_backup", text)

    def test_C4_rollback_preserves_live_oauth_and_rotated_secrets(self):
        staging = self.root / "restore"
        dest = staging / "data/hermes-mail"
        dest.mkdir(parents=True)
        (dest / "auth.json").write_text("stale")
        (self.home / "auth.json").write_text("LATEST_OAUTH_CANARY")
        (self.home / "auth.json").chmod(0o600)
        mail.stage_restore(self.root, staging)
        self.assertEqual(
            (dest / ".env").read_bytes(), (self.home / ".env").read_bytes()
        )
        self.assertEqual(
            (dest / "secrets/mailbroker.env").read_bytes(),
            (self.home / "secrets/mailbroker.env").read_bytes(),
        )
        self.assertEqual((dest / "auth.json").read_text(), "LATEST_OAUTH_CANARY")
        self.assertEqual((dest / ".env").stat().st_mode & 0o777, 0o600)
        (self.home / "auth.json").unlink()
        mail.stage_restore(self.root, staging)
        self.assertFalse((dest / "auth.json").exists())
        (self.home / "secrets/mailbroker.env").unlink()
        (self.home / "secrets/mailbroker.env").symlink_to(self.root / ".env")
        with self.assertRaises(ValueError):
            mail.stage_restore(self.root, staging)

    def test_R6_doctor_members_names_only(self):
        group = SimpleNamespace(gr_mem=["operator", "agent"], gr_gid=987)
        with (
            patch.object(mail.grp, "getgrnam", return_value=group),
            patch.object(
                mail.pwd,
                "getpwall",
                return_value=[
                    SimpleNamespace(pw_name="primary-user", pw_gid=987),
                    SimpleNamespace(pw_name="other", pw_gid=100),
                ],
            ),
        ):
            self.assertEqual(
                mail.docker_members(), ["agent", "operator", "primary-user"]
            )

    def test_C5_compose_static_topology(self):
        for path in ROOT.glob("docker-compose*.yml"):
            shutil.copy(path, self.root / path.name)
        (self.root / ".env").write_text(
            "HERMES_DASHBOARD_PASSWORD=test\nHERMES_API_SERVER_KEY=test\nCOHUB_API_TOKEN=test\nMULTICA_POSTGRES_PASSWORD=test\nMULTICA_JWT_SECRET=test\nMULTICA_VCS_SECRET_KEY=test\n"
        )
        command = [
            "docker",
            "compose",
            "-f",
            "docker-compose.yml",
            "-f",
            "docker-compose.hermes.yml",
            "-f",
            "docker-compose.multica.yml",
            "--profile",
            "*",
            "config",
            "--no-env-resolution",
            "--format",
            "json",
        ]
        model = json.loads(
            subprocess.check_output(
                command,
                cwd=self.root,
                env={
                    k: v
                    for k, v in os.environ.items()
                    if k
                    not in {"COMPOSE_FILE", "COMPOSE_PROFILES", "COMPOSE_PROJECT_NAME"}
                },
            )
        )
        services = model["services"]
        for network, expected in [
            ("mail_internal", {"mailbroker", "hermes-mail"}),
            ("mailbroker_egress", {"mailbroker"}),
            ("hermes_mail_egress", {"hermes-mail"}),
        ]:
            self.assertEqual(
                {
                    name
                    for name, service in services.items()
                    if network in service["networks"]
                },
                expected,
            )
        self.assertTrue(model["networks"]["mail_internal"]["internal"])
        for network in ("mailbroker_egress", "hermes_mail_egress"):
            self.assertEqual(
                model["networks"][network]["driver_opts"][
                    "com.docker.network.driver.mtu"
                ],
                "1200",
            )
        self.assertEqual(services["hermes-mail"]["cap_drop"], ["ALL"])
        self.assertIn("no-new-privileges:true", services["hermes-mail"]["security_opt"])
        for name in ("mailbroker", "hermes-mail"):
            self.assertFalse(services[name].get("ports"))
            self.assertFalse(services[name].get("env_file"))
            self.assertNotIn("default", services[name]["networks"])
        for name, service in services.items():
            for volume in service.get("volumes", []):
                self.assertNotEqual(volume.get("source"), "/var/run/docker.sock")
                if volume.get("source", "").endswith("/data/mailbroker"):
                    self.assertEqual(name, "mailbroker")
        broker = services["mailbroker"]
        self.assertTrue(broker["read_only"])
        self.assertEqual(broker["cap_drop"], ["ALL"])
        self.assertIn("no-new-privileges:true", broker["security_opt"])


if __name__ == "__main__":
    unittest.main()
