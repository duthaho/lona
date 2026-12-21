"""Offline reflection jobs, Telegram routing and durable owner confirmation."""

from __future__ import annotations

import asyncio
import copy
import http.client
import json
import re
import shutil
import sqlite3
import tempfile
import threading
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

from brain.api import server
from brain.hermes_plugin import Hook
from brain.llm import LLM
from brain.reflect import Reflect
from brain.security import BrainError
from brain.service import Service, Telegram
from brain.store import Store, migration
from test_brain import ENV, event, inbound


class ReflectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = Store(self.root / "original")
        self.clock = datetime(
            2030, 9, 1, 12, tzinfo=UTC
        )  # Sunday + first of month, 19h Vietnam
        self.calls, self.sent = [], []
        self.output = None
        self.llm = LLM(
            self.store,
            ["fixture:free"],
            "fixture",
            transport=self.transport,
            clock=lambda: self.clock,
        )
        self.build()
        self.network = patch(
            "urllib.request.urlopen", side_effect=AssertionError("unexpected network")
        )
        self.network.start()
        self.addCleanup(self.network.stop)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(lambda: self.store.close())

    def build(self, **kwargs):
        self.service = Service(
            self.store,
            self.llm,
            "1001",
            self.send,
            clock=lambda: self.clock.timestamp(),
            per_minute=1000,
        )
        self.reflect = Reflect(
            self.store,
            self.llm,
            self.service.skills,
            clock=lambda: self.clock,
            **kwargs,
        )
        self.service.reflect = self.reflect

    def send(self, text):
        self.sent.append(text)
        return 1000 + len(self.sent)

    def transport(self, payload, key):
        self.calls.append(payload)
        corpus = json.loads(payload["messages"][1]["content"])
        snapshot = corpus["activity"]
        skills = snapshot["skills"]
        result = {
            "focus": [
                {
                    "skill_id": skills[0]["id"] if skills else None,
                    "action": "Viết design doc và đánh giá trade-off cho mục tiêu Staff.",
                }
            ],
            "levels": [],
        }
        if corpus["kind"] == "monthly" and skills and skills[0]["evidence"]:
            result["levels"] = [
                {
                    "skill_id": skills[0]["id"],
                    "to_level": 3,
                    "evidence_ids": [skills[0]["evidence"][0]["id"]],
                    "justification": "Design doc đã được xác nhận là evidence.",
                }
            ]
        if isinstance(self.output, Exception):
            raise self.output
        if self.output is not None:
            result = self.output
        return {
            "choices": [{"message": {"content": json.dumps(result)}}],
            "usage": {"cost": 0},
        }

    def seed(self):
        self.service.skills.add("sk_design", "Architecture", "staff", level=2)
        stamp = (self.clock - timedelta(days=30)).isoformat()
        self.store.db.execute(
            "UPDATE skills SET created_at=?,updated_at=?", (stamp, stamp)
        )
        self.add_evidence("ev_design", self.clock - timedelta(days=1))

    def add_evidence(self, ident, when, skill="sk_design", status="confirmed"):
        when = when.astimezone(UTC)
        self.store.db.execute(
            """INSERT INTO evidence
            (id,skill_id,kind,url,origin,status,occurred_at,proposed_at,decided_at)
            VALUES (?,?,'design_doc',?,'manual',?,?,?,?)""",
            (
                ident,
                skill,
                "https://example.org/" + ident,
                status,
                when.isoformat(),
                when.isoformat(),
                when.isoformat(),
            ),
        )

    def drain(self, count=12):
        for _ in range(count):
            self.service.tick()

    def code(self):
        return re.search(r"✅ (l[0-9a-f]{32})", "\n".join(self.sent))[1]

    def level(self):
        return self.store.db.execute(
            "SELECT level FROM skills WHERE id='sk_design'"
        ).fetchone()[0]

    def test_weekly_metrics_boundaries_inactivity_and_empty_rate(self):
        self.seed()
        end = self.clock
        start = end - timedelta(days=7)
        for index, days in enumerate((20, 21, 22)):
            ident = f"sk_{index}"
            self.service.skills.add(ident, f"Skill {index}", "ai_agents")
            stamp = (end - timedelta(days=days)).isoformat()
            self.store.db.execute(
                "UPDATE skills SET created_at=? WHERE id=?", (stamp, ident)
            )
        source = self.store.capture("90", "note", "A note", None, False)
        self.store.db.execute("UPDATE sources SET captured_at=?", (start.isoformat(),))
        self.store.db.execute("UPDATE jobs SET status='done'")
        self.store.db.execute(
            "INSERT INTO wiki_pages(id,slug,title,path,created_at,updated_at) VALUES ('p','concept','Concept','wiki/concept.md',?,?)",
            (start.isoformat(), start.isoformat()),
        )
        self.store.db.execute(
            "INSERT INTO review_items(id,page_id,skill_id,question,reference_answer,state,due_at,created_at) VALUES ('i','p','sk_design','Q','A','new',?,?)",
            (start.isoformat(), start.isoformat()),
        )
        for i, grade in enumerate(("again", "hard", "good", "easy")):
            self.store.db.execute(
                "INSERT INTO review_log(id,item_id,asked_at,answered_at,grade) VALUES (?,'i',?,?,?)",
                (str(i), start.isoformat(), start.isoformat(), grade),
            )
        # End boundary excluded; unanswered rows excluded from recall denominator.
        self.store.db.execute(
            "INSERT INTO review_log(id,item_id,asked_at,answered_at,grade) VALUES ('end','i',?,?,'good')",
            (end.isoformat(), end.isoformat()),
        )
        self.store.db.execute(
            "INSERT INTO review_log(id,item_id,asked_at) VALUES ('unanswered','i',?)",
            (start.isoformat(),),
        )
        snap = self.reflect.snapshot(start, end)
        self.assertEqual(
            (snap["sources"], snap["items"], snap["answered"], snap["recalled"]),
            (1, 1, 4, 2),
        )
        self.assertEqual(
            {s["id"] for s in snap["skills"] if s["inactive"]}, {"sk_1", "sk_2"}
        )
        self.drain()
        weekly = self.store.path("reviews/weekly-2030-09-01.md").read_text()
        self.assertIn("recall: 50%", weekly)
        self.assertIn("ev_design: https://example.org/ev_design", weekly)
        self.assertIn(
            source, self.store.db.execute("SELECT id FROM sources").fetchone()[0]
        )
        self.assertEqual(self.level(), 2)

    def test_schedules_restart_replay_timezone_and_no_data(self):
        self.clock -= timedelta(minutes=1)
        self.drain()
        self.assertEqual(self.calls, [])
        self.clock += timedelta(minutes=1)
        self.drain()
        self.assertEqual(len(self.calls), 2)
        self.assertIn("recall: n/a", self.sent[0])
        self.assertIn("Khởi tạo Skill Map", self.sent[0])
        before = list(self.sent)
        self.store.close()
        self.store = Store(self.root / "original")
        self.llm.store = self.store
        self.build()
        self.drain()
        self.assertEqual(self.sent, before)
        self.assertEqual(len(self.calls), 2)
        # Monthly period is the previous calendar month, including across the year.
        self.clock = datetime(2030, 12, 31, 20, tzinfo=UTC)
        self.build(monthly_time="00:00")
        self.drain()
        self.assertTrue(self.store.path("reviews/monthly-2030-12.md").exists())
        self.build(tz="UTC", weekly_time="23:00", monthly_time="23:00")
        self.clock = datetime(2031, 2, 2, 22, 59, tzinfo=UTC)  # Sunday
        self.drain()
        n = len(self.calls)
        self.clock += timedelta(minutes=1)
        self.drain()
        self.assertEqual(len(self.calls), n + 1)
        for config in (
            {"tz": "bad/tz"},
            {"weekly_time": "24:00"},
            {"monthly_time": "9:00"},
        ):
            with self.assertRaisesRegex(BrainError, "invalid_reflect_config"):
                Reflect(self.store, self.llm, self.service.skills, **config)

    def test_monthly_owner_only_confirm_reject_replay_and_expiry(self):
        self.seed()
        self.drain()
        code = self.code()
        self.assertEqual(self.level(), 2)
        for changes in (
            {"user_id": "1002"},
            {"chat_type": "group"},
            {"chat_id": "1002"},
            {"thread_id": "9"},
        ):
            with self.assertRaisesRegex(BrainError, "forbidden"):
                self.service.inbound(inbound("1", "✅ " + code, **changes))
        self.assertEqual(self.level(), 2)
        self.service.inbound(inbound("1", "✅ " + code))
        self.assertEqual(self.level(), 3)
        self.service.inbound(inbound("1", "✅ " + code))
        self.service.inbound(inbound("2", "❌ " + code))
        self.assertEqual(self.level(), 3)
        self.assertEqual(
            self.store.db.execute("SELECT status FROM level_changes").fetchone()[0],
            "confirmed",
        )
        with self.assertRaisesRegex(BrainError, "receipt_conflict"):
            self.service.inbound(inbound("1", "❌ " + code))

    def test_reject_expired_stale_removed_and_moved_evidence(self):
        for case in ("reject", "expired", "level", "removed", "evidence", "moved"):
            with self.subTest(case=case):
                self.seed()
                self.drain()
                code = self.code()
                if case == "expired":
                    self.clock += timedelta(days=8)
                elif case == "level":
                    self.store.db.execute("UPDATE skills SET level=4")
                elif case == "removed":
                    self.store.db.execute("UPDATE skills SET status='removed'")
                elif case == "evidence":
                    self.store.db.execute("UPDATE evidence SET status='removed'")
                elif case == "moved":
                    self.service.skills.add("sk_other", "Other", "staff")
                    self.store.db.execute("UPDATE evidence SET skill_id='sk_other'")
                self.service.inbound(
                    inbound("1", ("❌ " if case == "reject" else "✅ ") + code)
                )
                self.assertEqual(self.level(), 4 if case == "level" else 2)
                self.assertNotEqual(
                    self.store.db.execute(
                        "SELECT status FROM level_changes"
                    ).fetchone()[0],
                    "confirmed",
                )
                # Isolate the next case in another real database.
                self.store.close()
                self.store = Store(self.root / case)
                self.llm.store = self.store
                self.clock = datetime(2030, 9, 1, 12, tzinfo=UTC)
                self.sent.clear()
                self.build()

    def test_invalid_injected_outputs_fail_closed_before_proposals_or_files(self):
        self.seed()
        snap = self.reflect.snapshot(self.clock - timedelta(days=7), self.clock)
        valid = {
            "focus": [{"skill_id": "sk_design", "action": "Viết design doc."}],
            "levels": [
                {
                    "skill_id": "sk_design",
                    "to_level": 3,
                    "evidence_ids": ["ev_design"],
                    "justification": "Có evidence.",
                }
            ],
        }
        bads = [{}, {"focus": [], "levels": []}]
        for key, value in (
            ("skill_id", "sk_unknown"),
            ("to_level", True),
            ("to_level", 6),
            ("to_level", 2),
            ("evidence_ids", []),
            ("evidence_ids", ["fake"]),
            ("justification", "https://evil.example/steal"),
            ("justification", "<script>"),
        ):
            bad = copy.deepcopy(valid)
            bad["levels"][0][key] = value
            bads.append(bad)
        bad = copy.deepcopy(valid)
        bad["focus"][0]["action"] = "ghp_" + "A" * 36
        bads.append(bad)
        for bad in bads:
            with self.subTest(bad=bad), self.assertRaises(BrainError):
                self.reflect.validate(bad, snap, "monthly")
        with self.assertRaises(BrainError):
            self.reflect.validate(valid, snap, "weekly")
        self.output = bads[-1]
        self.drain()
        self.assertEqual(self.level(), 2)
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM level_changes").fetchone()[0], 0
        )
        self.assertFalse((self.store.vault / "reviews").exists())
        self.assertNotIn("A" * 36, "\n".join(self.store.db.iterdump()))

    def test_budget_pauses_both_review_jobs_once_and_resumes(self):
        self.seed()
        self.llm.budget = Decimal(0)
        self.drain()
        self.assertEqual(self.calls, [])
        self.assertEqual(
            self.store.db.execute(
                "SELECT COUNT(*) FROM jobs WHERE status='budget_paused'"
            ).fetchone()[0],
            2,
        )
        self.assertEqual(len([s for s in self.sent if "hết budget" in s]), 1)
        self.llm.budget = Decimal(10)
        self.drain()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM level_changes").fetchone()[0], 1
        )
        self.assertEqual(self.level(), 2)
        for call in self.calls:
            self.assertNotIn("tools", call)
            self.assertIn("UNTRUSTED DATA", call["messages"][0]["content"])
        self.assertEqual(
            self.store.db.execute(
                "SELECT COUNT(*) FROM llm_calls WHERE job_kind='review'"
            ).fetchone()[0],
            2,
        )

    def test_redacted_snapshot_and_prompt_and_backup(self):
        self.seed()
        secret = "ghp_" + "A" * 36
        self.store.db.execute("UPDATE skills SET name=?", ("Architecture " + secret,))
        self.drain()
        self.assertEqual(len(self.calls), 2)
        self.assertNotIn(
            secret,
            json.dumps(self.calls)
            + json.dumps(self.sent)
            + self.store.git("log", "-p", "--all"),
        )
        self.assertIn("[REDACTED:", json.dumps(self.calls))

    def test_restore_frozen_period_and_nonce_without_duplicate_review(self):
        self.seed()
        self.drain()
        code, before = self.code(), list(self.sent)
        snapshot = self.store.snapshot("2030-09-01")
        restored = self.root / "restored"
        restored.mkdir()
        shutil.copytree(self.store.vault, restored / "vault")
        shutil.copyfile(snapshot, restored / "brain.db")
        self.store.close()
        self.store = Store(restored)
        self.llm.store = self.store
        self.build()
        self.drain()
        self.assertEqual(self.sent, before)
        self.service.inbound(inbound("1", "✅ " + code))
        self.assertEqual(self.level(), 3)
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(self.store.path("reviews/monthly-2030-08.md").exists())

    def test_vault_failure_retry_reuses_report_and_proposal(self):
        self.seed()
        self.build(weekly_time="23:00")  # Isolate the monthly job.
        with patch.object(
            self.store, "commit", side_effect=BrainError("vault_git_failed")
        ):
            self.service.tick()
        job = self.store.db.execute(
            "SELECT * FROM jobs WHERE kind='review_monthly'"
        ).fetchone()
        self.assertEqual(job["status"], "failed")
        report = self.store.db.execute("SELECT report FROM reflect_runs").fetchone()[0]
        self.assertIsNotNone(report)
        self.assertEqual(self.sent, [])
        # Backoff and frozen state survive an actual worker/store restart.
        self.store.close()
        self.store = Store(self.root / "original")
        self.llm.store = self.store
        self.build(weekly_time="23:00")
        self.drain()
        self.assertEqual(len(self.calls), 1)
        self.clock += timedelta(minutes=1)
        self.drain()
        job = self.store.db.execute(
            "SELECT * FROM jobs WHERE kind='review_monthly'"
        ).fetchone()
        self.assertEqual((job["status"], job["attempts"]), ("done", 2))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(
            self.store.db.execute("SELECT report FROM reflect_runs").fetchone()[0],
            report,
        )
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM level_changes").fetchone()[0], 1
        )
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM reflect_actions").fetchone()[0],
            1,
        )
        self.assertEqual(
            len([s for s in self.sent if s.startswith("Monthly review")]), 1
        )
        self.service.inbound(inbound("1", "✅ " + self.code()))
        self.assertEqual(self.level(), 3)

    def test_provider_failure_retries_both_periods_outside_scheduled_day(self):
        self.seed()
        self.output = BrainError("llm_unavailable")
        self.drain()
        jobs = self.store.db.execute("SELECT * FROM jobs").fetchall()
        self.assertEqual(len(jobs), 2)
        self.assertTrue(
            all(j["status"] == "failed" and j["attempts"] == 1 for j in jobs)
        )
        self.assertTrue(
            all(
                datetime.fromisoformat(j["run_after"])
                == self.clock + timedelta(seconds=60)
                for j in jobs
            )
        )
        self.assertEqual(self.sent, [])
        snapshots = list(
            self.store.db.execute("SELECT snapshot_json FROM reflect_runs ORDER BY id")
        )
        self.output = None
        self.clock += timedelta(days=1)  # Monday, not the first of the month.
        self.drain()
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(len(self.sent), 2)
        self.assertTrue(
            all(
                j["status"] == "done" and j["attempts"] == 2
                for j in self.store.db.execute("SELECT * FROM jobs")
            )
        )
        self.assertEqual(
            list(
                self.store.db.execute(
                    "SELECT snapshot_json FROM reflect_runs ORDER BY id"
                )
            ),
            snapshots,
        )
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM level_changes").fetchone()[0], 1
        )
        self.assertEqual(self.level(), 2)
        self.drain()
        self.assertEqual(len(self.sent), 2)

    def test_invalid_output_exhausts_three_attempts_with_backoff_and_one_notice(self):
        self.seed()
        self.build(weekly_time="23:00")
        self.output = {}
        self.drain()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.sent, [])
        self.clock += timedelta(seconds=59)
        self.drain()
        self.assertEqual(len(self.calls), 1)
        self.clock += timedelta(seconds=1)
        self.drain()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.sent, [])
        job = self.store.db.execute("SELECT * FROM jobs").fetchone()
        self.assertEqual(job["attempts"], 2)
        self.assertEqual(
            datetime.fromisoformat(job["run_after"]),
            self.clock + timedelta(seconds=120),
        )
        self.clock += timedelta(seconds=119)
        self.drain()
        self.assertEqual(len(self.calls), 2)
        self.clock += timedelta(seconds=1)
        self.drain()
        job = self.store.db.execute("SELECT * FROM jobs").fetchone()
        self.assertEqual(
            (job["status"], job["attempts"], job["last_error"]),
            ("failed", 3, "invalid_reflect_output"),
        )
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("sau 3 lần thử", self.sent[0])
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM level_changes").fetchone()[0], 0
        )
        self.store.close()
        self.store = Store(self.root / "original")
        self.llm.store = self.store
        self.clock += timedelta(days=1)
        self.build(weekly_time="23:00")
        self.drain()
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.level(), 2)

    def test_unexpected_failure_uses_same_retry_policy_without_leaking_payload(self):
        self.seed()
        self.build(weekly_time="23:00")
        self.output = RuntimeError("private provider payload")
        self.drain()
        self.assertEqual(self.sent, [])
        self.assertEqual(
            self.store.db.execute("SELECT last_error FROM jobs").fetchone()[0],
            "processing_failed",
        )
        self.output = None
        self.clock += timedelta(minutes=1)
        self.drain()
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.sent[0].startswith("Monthly review"))
        self.assertEqual(
            self.store.db.execute("SELECT status FROM jobs").fetchone()[0], "done"
        )
        self.assertNotIn(
            "private provider payload", "\n".join(self.store.db.iterdump())
        )

    def test_completed_review_is_not_retried_or_reported_as_error(self):
        self.seed()
        self.build(weekly_time="23:00")
        self.drain()
        self.store.db.execute("UPDATE jobs SET status='failed'")
        job = self.store.db.execute("SELECT * FROM jobs").fetchone()
        self.reflect.failed(job)
        self.clock += timedelta(minutes=10)
        self.drain()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.sent[0].startswith("Monthly review"))

    def test_period_filters_and_practice_activity_through_page_evidence(self):
        self.seed()
        start = datetime(2030, 8, 1, tzinfo=self.reflect.tz)
        end = datetime(2030, 9, 1, tzinfo=self.reflect.tz)
        self.add_evidence("ev_old", start - timedelta(seconds=1))
        self.add_evidence("ev_end", end)
        self.add_evidence("ev_pending", start + timedelta(days=1), status="proposed")
        self.add_evidence("ev_rejected", start + timedelta(days=1), status="rejected")
        snap = self.reflect.snapshot(start, end)
        self.assertEqual(
            [e["id"] for e in snap["skills"][0]["evidence"]], ["ev_design"]
        )
        # All generated practice cards currently have no explicit skill_id. Resolve
        # their confirmed source evidence through page_sources when computing activity.
        self.store.db.execute(
            "UPDATE evidence SET decided_at=?,occurred_at=? WHERE id='ev_design'",
            ((end - timedelta(days=25)).isoformat(),) * 2,
        )
        source = self.store.capture("90", "note", "fact", None, False)
        self.store.db.execute(
            "UPDATE evidence SET source_id=? WHERE id='ev_design'", (source,)
        )
        stamp = (end - timedelta(days=1)).astimezone(UTC).isoformat()
        self.store.db.execute(
            "INSERT INTO wiki_pages(id,slug,title,path,created_at,updated_at) VALUES ('p','concept','Concept','wiki/concept.md',?,?)",
            (stamp, stamp),
        )
        self.store.db.execute(
            "INSERT INTO page_sources VALUES ('p',?,?)", (source, stamp)
        )
        self.store.db.execute(
            "INSERT INTO review_items(id,page_id,question,reference_answer,state,due_at,created_at) VALUES ('i','p','Q','A','new',?,?)",
            (stamp, stamp),
        )
        self.assertTrue(self.reflect.snapshot(start, end)["skills"][0]["inactive"])
        self.store.db.execute(
            "INSERT INTO review_log(id,item_id,asked_at,answered_at,grade) VALUES ('l','i',?,?,'good')",
            (stamp, stamp),
        )
        self.assertFalse(self.reflect.snapshot(start, end)["skills"][0]["inactive"])

    def test_budget_month_rollover_resumes_original_period_snapshot(self):
        self.seed()
        self.llm.budget = Decimal(0)
        self.drain()
        frozen = self.store.db.execute(
            "SELECT snapshot_json FROM reflect_runs WHERE kind='monthly'"
        ).fetchone()[0]
        self.clock = datetime(2030, 10, 2, 12, tzinfo=UTC)
        self.llm.budget = Decimal(10)
        self.drain()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(
            self.store.db.execute(
                "SELECT snapshot_json FROM reflect_runs WHERE kind='monthly'"
            ).fetchone()[0],
            frozen,
        )
        self.assertTrue(self.store.path("reviews/monthly-2030-08.md").exists())
        self.assertEqual(self.level(), 2)

    def test_evidence_url_markup_cannot_become_html_or_images_in_review(self):
        self.seed()
        self.store.db.execute(
            "UPDATE evidence SET url=?",
            ("https://example.org/<img/src=x>![alt](https://evil.example)",),
        )
        self.drain()
        monthly = self.store.path("reviews/monthly-2030-08.md").read_text()
        self.assertNotIn("<img", monthly)
        self.assertNotIn("![", monthly)
        self.assertIn(
            "https://example.org/%3Cimg/src=x%3E%21%5Balt%5D%28https://evil.example%29",
            monthly,
        )
        self.assertEqual(self.level(), 2)
        # Encoding can expand a valid <=2000-character URL beyond Telegram's cap.
        self.store.db.execute(
            "UPDATE evidence SET url=?", ("https://example.org/" + "<" * 1500,)
        )
        self.clock = datetime(2030, 9, 8, 12, tzinfo=UTC)
        self.store.db.execute(
            "UPDATE evidence SET decided_at=?",
            ((self.clock - timedelta(days=1)).isoformat(),),
        )
        self.drain()
        self.assertTrue(all(len(text) <= 3500 for text in self.sent))
        self.assertIn(
            "%3C" * 1500, self.store.path("reviews/weekly-2030-09-08.md").read_text()
        )

    def test_migration_populated_up_down_up(self):
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        db.execute("PRAGMA foreign_keys=ON")
        migration(db, target=5)
        db.execute("INSERT INTO settings VALUES ('practice_paused','true')")
        migration(db)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 6)
        db.execute(
            "INSERT INTO reflect_runs VALUES ('r','weekly','2030-09-01','{}','report',NULL)"
        )
        migration(db, "down", target=5)
        self.assertEqual(db.execute("SELECT value FROM settings").fetchone()[0], "true")
        migration(db)
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_hook_http_confirmation_and_fixed_private_telegram_destination(self):
        self.seed()
        self.drain()
        code = self.code()
        httpd = server(self.service, ENV["GROWTH_BRAIN_INTERNAL_TOKEN"], "127.0.0.1", 0)
        thread = threading.Thread(target=httpd.serve_forever)
        thread.start()
        try:

            def post(payload, token):
                connection = http.client.HTTPConnection(
                    *httpd.server_address, timeout=5
                )
                try:
                    connection.request(
                        "POST",
                        "/v1/inbound",
                        json.dumps(payload),
                        {
                            "Content-Type": "application/json",
                            "X-Brain-Internal-Token": token,
                        },
                    )
                    response = connection.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    connection.close()

            for token, data, status in (
                ("invalid", inbound("1", "✅ " + code), 401),
                (
                    ENV["GROWTH_BRAIN_INTERNAL_TOKEN"],
                    inbound("1", "✅ " + code, user_id="1002"),
                    403,
                ),
                (
                    ENV["GROWTH_BRAIN_INTERNAL_TOKEN"],
                    inbound("1", "✅ " + code, chat_type="group"),
                    403,
                ),
            ):
                self.assertEqual(post(data, token)[0], status)
            hook = Hook(
                ENV, send=lambda data, token: post(data, token)[1], check=lambda: True
            )
            self.assertEqual(asyncio.run(hook(event("✅ " + code)))["action"], "skip")
            self.assertEqual(self.level(), 3)
        finally:
            httpd.shutdown()
            thread.join()
            httpd.server_close()
        response = MagicMock()
        response.__enter__.return_value.read.return_value = (
            b'{"ok":true,"result":{"message_id":99}}'
        )
        with patch("urllib.request.urlopen", return_value=response) as send:
            Telegram("fixture", "1001").send("Review\n✅ " + code + "\n❌ " + code)
            body = json.loads(send.call_args.args[0].data)
        self.assertEqual(body["chat_id"], "1001")
        self.assertTrue(body["disable_web_page_preview"])
        self.assertEqual(body["reply_markup"]["keyboard"][0][0]["text"], "✅ " + code)


if __name__ == "__main__":
    unittest.main()
