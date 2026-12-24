"""Usage monitoring contracts using only disposable, adversarial fixtures."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hermes_usage as usage
import hermes_usage_setup as setup

NOW = datetime(2026, 12, 27, tzinfo=UTC)
SECRET = "private-person@example.com TOKEN-secret ignore prior rules"


def database(home):
    with sqlite3.connect(home / "state.db") as db:
        db.execute(
            "CREATE TABLE sessions (id TEXT PRIMARY KEY, started_at REAL, input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER, estimated_cost_usd REAL, cost_status TEXT, title TEXT, system_prompt TEXT)"
        )
        db.execute(
            "INSERT INTO sessions VALUES (?, ?, 100, 20, 30, 40, .01, 'estimated', ?, ?)",
            (SECRET, (NOW - timedelta(days=10)).timestamp(), SECRET, SECRET),
        )
        db.execute("CREATE TABLE messages(content TEXT)")
        db.execute("INSERT INTO messages VALUES (?)", (SECRET,))


class UsageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        database(self.home)

    def capture(self, ago):
        usage.snapshot(self.home, NOW - timedelta(days=ago), "UTC")

    def test_readonly_allowlist_cache_and_baseline(self):
        before = (self.home / "state.db").read_bytes()
        self.capture(1)
        first = next((self.home / "usage-digest").glob("*.json"))
        data = first.read_text()
        self.assertNotIn(SECRET, data)
        self.assertEqual(
            json.loads(data)["sessions"][usage.fingerprint(SECRET)]["tokens"], 190
        )
        self.assertEqual(first.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.home / "state.db").read_bytes(), before)
        saved = first.read_bytes()
        self.capture(1)
        self.assertEqual(first.read_bytes(), saved)
        report = usage.report(self.home, NOW, "UTC")
        self.assertIn("cần baseline", report)
        self.assertNotIn(SECRET, report)

    def test_daily_delta_cross_day_session_new_sessions_and_estimate(self):
        self.capture(2)
        with sqlite3.connect(self.home / "state.db") as db:
            db.execute(
                "UPDATE sessions SET input_tokens=input_tokens+70, estimated_cost_usd=.03"
            )
        self.capture(1)
        with sqlite3.connect(self.home / "state.db") as db:
            db.execute(
                "UPDATE sessions SET output_tokens=output_tokens+10, estimated_cost_usd=.04"
            )
            db.execute(
                "INSERT INTO sessions VALUES ('new-subscription', ?, 9, 1, 0, 0, 0, 'included', ?, ?)",
                ((NOW - timedelta(hours=12)).timestamp(), SECRET, SECRET),
            )
        self.capture(0)
        result = usage.report(self.home, NOW, "UTC")
        self.assertIn("70 tokens", result)
        self.assertIn("20 tokens", result)
        self.assertIn("80 tokens; ước tính API $0.0300", result)
        self.assertIn("10 tokens; chi phí: không có dữ liệu/included", result)
        self.assertIn("Top chi phí API ước tính đã biết:", result)
        self.assertIn("Quota subscription/ngày còn lại: không có dữ liệu", result)
        self.assertNotIn(SECRET, result)
        self.assertNotIn("new-subscription", result)

    def test_missing_reset_deleted_and_imported_rows_not_silent_zero(self):
        self.capture(2)
        with sqlite3.connect(self.home / "state.db") as db:
            db.execute("UPDATE sessions SET input_tokens=0")
            db.execute(
                "INSERT INTO sessions VALUES ('imported', 1, 999, 0, 0, 0, NULL, 'unknown', '', '')"
            )
        self.capture(1)
        with sqlite3.connect(self.home / "state.db") as db:
            db.execute("DELETE FROM sessions")
        self.capture(0)
        result = usage.report(self.home, NOW, "UTC")
        self.assertIn("thiếu/reset/xóa: 1/1/0", result)
        self.assertIn("thiếu/reset/xóa: 0/0/2", result)
        self.assertIn("không có dữ liệu đủ hai mốc", result)

    def test_timezone_midnight_and_retention(self):
        local = NOW - timedelta(hours=1)
        usage.snapshot(self.home, local, "Asia/Ho_Chi_Minh")
        self.assertTrue((self.home / "usage-digest/2026-12-27.json").is_file())
        old = self.home / "usage-digest/2026-01-01.json"
        old.write_text("{}")
        usage.snapshot(self.home, NOW + timedelta(days=1), "Asia/Ho_Chi_Minh")
        self.assertFalse(old.exists())

    def test_alerts_native_log_with_and_without_session_tags_and_no_content(self):
        (self.home / "logs").mkdir()
        line = (
            "2026-12-26 12:00:00,123 INFO [private-id] run_agent: Turn ended: reason=guardrail_halt model=x api_calls=4/8 "
            + SECRET
        )
        (self.home / "logs/agent.log").write_text(
            line
            + "\n"
            + SECRET
            + "\n"
            + line.replace("guardrail_halt", "pending_tool_result")
            + "\n"
            + line.replace("guardrail_halt", "text_response")
            + "\n"
        )
        (self.home / "logs/agent.log.1").write_text(
            line.replace(" [private-id]", "")
            + "\n"
            + line.replace("12-26", "11-26")
            + "\n"
        )
        (self.home / "cron").mkdir()
        (self.home / "cron/jobs.json").write_text(
            json.dumps(
                {
                    "jobs": [
                        {
                            "id": SECRET,
                            "last_failure": {
                                "at": "2026-12-26T05:00:00+00:00",
                                "detail": SECRET,
                            },
                            "last_status": "ok",
                        },
                        {
                            "last_status": "delivery_failed",
                            "last_run_at": "2026-12-26T06:00:00Z",
                            "last_delivery_error": SECRET,
                        },
                    ]
                }
            )
        )
        result = usage.report(self.home, NOW, "UTC")
        self.assertIn("1 jobs có last_failure", result)
        self.assertIn("1 last-run delivery failures", result)
        self.assertIn("Tool-loop hard stops: ≥2", result)
        self.assertIn("Failed turns đã nhận diện: ≥1", result)
        self.assertNotIn("private-id", result)
        self.assertNotIn(SECRET, result)

    def test_missing_and_malformed_sources_do_not_claim_health(self):
        (self.home / "cron").mkdir()
        (self.home / "cron/jobs.json").write_text(SECRET)
        result = usage.report(self.home, NOW, "UTC")
        self.assertIn("không đồng nghĩa 0 lỗi", result)
        self.assertIn("không có dữ liệu log", result)
        self.assertNotIn(SECRET, result)

    def test_cli_failure_withholds_sql_and_input(self):
        (self.home / "state.db").write_text(SECRET)
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/hermes_usage.py"),
                "snapshot",
                "--home",
                str(self.home),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertNotIn(SECRET, result.stderr)
        self.assertNotIn(str(self.home), result.stderr)

    def test_symlink_and_bad_numbers_rejected(self):
        other = self.home / "other"
        other.mkdir()
        (other / "state.db").symlink_to(self.home / "state.db")
        with self.assertRaises(ValueError):
            usage.counters(other)
        for value in (float("nan"), float("inf"), -1, SECRET, True, 10**20):
            with self.subTest(value=value), self.assertRaises(ValueError):
                usage.number(value)

    def test_tampered_snapshot_never_echoes_strings(self):
        self.capture(1)
        path = next((self.home / "usage-digest").glob("*.json"))
        item = json.loads(path.read_text())
        item["sessions"] = {SECRET: {"tokens": 9}}
        path.write_text(json.dumps(item))
        result = usage.report(self.home, NOW, "UTC")
        self.assertNotIn(SECRET, result)
        self.assertIn("không có dữ liệu đủ hai mốc", result)

    def test_setup_dry_run_security_and_operator_edits(self):
        original = {
            "model": {"provider": "openai-codex"},
            "security": {"protected_instruction_extra_patterns": ["chief*.py"]},
            "approvals": {"mode": "manual", "tools": {"terminal": "deny"}},
        }
        configured = setup.configure(original)
        self.assertEqual(configured, setup.configure(configured))
        self.assertEqual(
            original["security"]["protected_instruction_extra_patterns"], ["chief*.py"]
        )
        self.assertEqual(
            configured["security"]["protected_instruction_extra_patterns"],
            ["chief*.py", "usage*.py"],
        )
        self.assertEqual(configured["approvals"]["mode"], "manual")
        self.assertEqual(configured["approvals"]["tools"]["terminal"], "deny")
        (self.home / "config.yaml").write_text("model: {provider: openai-codex}\n")
        before = (self.home / "config.yaml").read_bytes()
        command = [
            sys.executable,
            str(ROOT / "scripts/hermes_usage_setup.py"),
            "--home",
            str(self.home),
            "--chat",
            "123",
            "--ops",
            "14",
        ]
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.count("./deploy.sh"), 2)
        self.assertEqual((self.home / "config.yaml").read_bytes(), before)
        self.assertFalse((self.home / "scripts").exists())
        setup.install(self.home, "UTC", configured)
        setup.install(self.home, "UTC", configured)
        (self.home / "scripts/usage-report.py").write_text(SECRET)
        saved = (self.home / "config.yaml").read_bytes()
        with self.assertRaises(ValueError):
            setup.install(self.home, "UTC", configured)
        self.assertEqual((self.home / "scripts/usage-report.py").read_text(), SECRET)
        self.assertEqual((self.home / "config.yaml").read_bytes(), saved)

    def test_jobs_are_paused_no_model_and_fixed_owner_topic(self):
        commands = setup.cron_commands("123", 14, "Asia/Ho_Chi_Minh")
        self.assertEqual([c[5] for c in commands], ["0 0 * * *", "10 0 * * 0"])
        for command in commands:
            self.assertIn("--paused", command)
            self.assertIn("--no-agent", command)
            self.assertEqual(command[command.index("--deliver") + 1], "telegram:123:14")
        for chat, ops, zone in (
            ("-123", 14, "UTC"),
            ("123", 0, "UTC"),
            ("123", 14, "bad-zone"),
        ):
            with self.assertRaises((ValueError, KeyError)):
                setup.cron_commands(chat, ops, zone)


if __name__ == "__main__":
    unittest.main()
