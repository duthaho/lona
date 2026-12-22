"""Offline contract tests; provider and Telegram are recorders, not live services."""

from __future__ import annotations

import asyncio
import http.client
import json
import shutil
import sqlite3
import tempfile
import threading
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from brain.api import server
from brain.hermes_plugin import Hook
from brain.llm import LLM
from brain.practice import Practice, grade_result
from brain.security import BrainError
from brain.service import Service, Telegram
from brain.store import Store, migration
from brain.wiki import apply
from fsrs import Card, Rating, Scheduler
from test_brain import ENV, distill, event, inbound


class PracticeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = Store(self.root / "original")
        self.clock = datetime(2030, 1, 2, 1, 0, tzinfo=UTC)  # 08:00 in Vietnam
        self.calls, self.sent = [], []
        self.output = None
        self.llm = LLM(
            self.store,
            ["fixture:free"],
            "fixture-key",
            transport=self.transport,
            clock=lambda: self.clock,
        )
        self.build()
        self.network = patch(
            "urllib.request.urlopen", side_effect=AssertionError("unexpected network")
        )
        self.network.start()
        self.addCleanup(self.network.stop)
        self.addCleanup(lambda: self.temp.cleanup())
        self.addCleanup(lambda: self.store.close())

    def build(self, **kwargs):
        self.practice = Practice(
            self.store, self.llm, clock=lambda: self.clock, **kwargs
        )
        self.service = Service(
            self.store,
            self.llm,
            "1001",
            self.send,
            practice=self.practice,
            clock=lambda: self.clock.timestamp(),
            per_minute=1000,
        )

    def send(self, text):
        self.sent.append(text)
        return 10000 + len(self.sent)

    def transport(self, payload, key):
        self.calls.append(payload)
        data = json.loads(payload["messages"][1]["content"])
        if isinstance(self.output, Exception):
            raise self.output
        result = self.output
        if result is None:
            result = (
                {
                    "question": "Retrieval là gì?",
                    "reference_answer": "Retrieval tìm thông tin liên quan.",
                }
                if "markdown" in data
                else {"grade": "good", "correct": True, "explanation": "Đúng ý chính."}
            )
        return {
            "choices": [{"message": {"content": json.dumps(result)}}],
            "usage": {"cost": 0},
        }

    def seed(self, count=1):
        for i in range(count):
            source = self.store.capture(
                str(100 + i), "note", "Retrieval tìm thông tin liên quan.", None, False
            )
            result = distill(source, slug=f"concept-{i}")
            result["pages"][0]["aliases"] = [f"concept-{i}"]
            result["pages"][0]["title"] = f"Concept {i}"
            apply(result, self.store, source)
        # These sources have already been distilled directly, so clear their queue claims.
        self.store.db.execute("UPDATE jobs SET status='done' WHERE kind='distill'")

    def drain(self, count=30):
        for _ in range(count):
            self.service.tick()

    def first_log(self):
        return self.store.db.execute(
            "SELECT * FROM review_log ORDER BY rowid LIMIT 1"
        ).fetchone()

    def answer(self, message="1", text="Retrieval tìm thông tin liên quan.", **kwargs):
        return self.service.inbound(
            inbound(message, f"/b answer {self.first_log()['id']} {text}", **kwargs)
        )

    def test_ac11_generation_schedule_default_cap_restart_and_custom_timezone(self):
        self.seed(8)
        self.clock -= timedelta(minutes=1)
        self.drain(2)
        self.assertEqual(self.calls, [])
        self.clock += timedelta(minutes=1)
        self.drain()
        self.assertEqual(len([s for s in self.sent if s.startswith("Practice:")]), 5)
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM review_log").fetchone()[0], 5
        )
        self.store.close()
        self.store = Store(self.root / "original")
        self.llm.store = self.store
        self.build()
        self.drain()
        self.assertEqual(len([s for s in self.sent if s.startswith("Practice:")]), 5)
        for call in self.calls:
            self.assertNotIn("tools", call)
        self.assertTrue(
            self.store.db.execute("SELECT fsrs_json FROM review_items").fetchone()[0]
        )

    def test_ac11_empty_and_not_due_and_cap_override(self):
        self.build(tz="UTC", daily_cap=2, practice_time="01:00")
        self.drain(2)
        self.assertEqual(self.sent, [])
        self.seed(3)
        self.drain()
        self.assertEqual(len([s for s in self.sent if s.startswith("Practice:")]), 2)
        self.store.db.execute(
            "UPDATE review_items SET due_at='2040-01-01T00:00:00+00:00'"
        )
        self.store.db.execute(
            "UPDATE review_log SET answered_at=?", (self.clock.isoformat(),)
        )
        self.clock += timedelta(days=1)
        self.drain()
        # Only the as-yet ungenerated third page can be due.
        self.assertLessEqual(
            len([s for s in self.sent if s.startswith("Practice:")]), 3
        )

    def test_now_before_morning_generates_and_dispatches_after_async_job(self):
        self.seed(2)
        self.clock -= timedelta(hours=1)
        self.service.inbound(inbound("1", "/b practice now"))
        self.drain()
        self.assertEqual(len([s for s in self.sent if s.startswith("Practice:")]), 2)
        self.service.inbound(inbound("1", "/b practice now"))
        self.drain()
        self.assertEqual(len([s for s in self.sent if s.startswith("Practice:")]), 2)
        self.clock += timedelta(days=1)
        self.drain()
        self.assertEqual(len([s for s in self.sent if s.startswith("Practice:")]), 2)

    def test_ac12_all_ratings_match_real_fsrs_and_persist(self):
        self.seed()
        self.drain()
        item = self.store.db.execute("SELECT * FROM review_items").fetchone()
        initial = item["fsrs_json"]
        for n, grade in enumerate(("again", "hard", "good", "easy"), 1):
            with self.subTest(grade=grade):
                self.store.db.execute(
                    "UPDATE review_items SET fsrs_json=?,reps=0,lapses=0", (initial,)
                )
                self.store.db.execute(
                    "UPDATE review_log SET answered_at=NULL,answer_text=NULL,grade=NULL"
                )
                self.store.db.execute(
                    "DELETE FROM deliveries WHERE id LIKE 'grade-result:%'"
                )
                self.output = {
                    "grade": grade,
                    "correct": grade != "again",
                    "explanation": "Theo rubric.",
                }
                self.answer(str(n))
                self.service.tick()
                saved = self.store.db.execute("SELECT * FROM review_items").fetchone()
                expected, _ = Scheduler(enable_fuzzing=False).review_card(
                    Card.from_json(initial), Rating(n), review_datetime=self.clock
                )
                if grade == "again":
                    expected.due = self.clock + timedelta(minutes=10)
                self.assertEqual(saved["fsrs_json"], expected.to_json())
                self.assertEqual(saved["reps"], 1)
                self.assertEqual(self.first_log()["grade"], grade)
                self.assertTrue(self.first_log()["llm_call_id"])
                self.service.flush()
                self.assertTrue(
                    any(
                        s.startswith(grade + ":") and "Đáp án tham chiếu:" in s
                        for s in self.sent
                    )
                )

    def test_ac12_again_priority_with_full_cap_and_near_next_morning(self):
        self.build(daily_cap=1)
        self.seed(2)
        self.drain()
        self.clock += timedelta(hours=23, minutes=55)  # answer just before next morning
        self.output = {"grade": "again", "correct": False, "explanation": "Chưa đúng."}
        self.answer()
        self.service.tick()
        old = self.first_log()["item_id"]
        self.clock += timedelta(minutes=5)
        self.drain(2)
        # Retry is not due; its reserved slot must not go to a fresh card.
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM review_log").fetchone()[0], 1
        )
        self.clock += timedelta(minutes=5)
        self.drain(2)
        logs = self.store.db.execute(
            "SELECT * FROM review_log ORDER BY rowid"
        ).fetchall()
        self.assertEqual(len(logs), 2)
        self.assertEqual(logs[1]["item_id"], old)
        self.assertEqual(
            datetime.fromisoformat(logs[1]["asked_at"])
            - datetime.fromisoformat(logs[0]["answered_at"]),
            timedelta(minutes=10),
        )

    def test_ac13_carry_over_one_reminder_per_day_pause_resume_and_replay(self):
        self.seed(7)
        self.drain()
        for day in range(3):
            self.clock = self.clock.replace(hour=12)  # 19:00 local
            self.drain(3)
            self.assertEqual(
                len([s for s in self.sent if s.startswith("Bạn còn câu")]), day + 1
            )
            self.store.close()
            self.store = Store(self.root / "original")
            self.llm.store = self.store
            self.build()
            self.drain(3)
            self.assertEqual(
                len([s for s in self.sent if s.startswith("Bạn còn câu")]), day + 1
            )
            self.clock = (self.clock + timedelta(days=1)).replace(hour=1)
            self.drain()
        for row in self.store.db.execute("SELECT item_ids_json FROM practice_sessions"):
            self.assertEqual(len(json.loads(row[0])), 5)
        # The same skipped items carry over; no growing pile of review logs.
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM review_log").fetchone()[0], 5
        )
        self.service.inbound(inbound("1", "/b practice pause"))
        self.clock += timedelta(days=1)
        self.service.inbound(inbound("2", "/b practice now"))
        self.drain()
        before = len([s for s in self.sent if s.startswith("Practice:")])
        self.service.inbound(inbound("3", "/b practice resume"))
        self.service.inbound(
            inbound("1", "/b practice pause")
        )  # old replay cannot re-pause
        self.assertFalse(self.practice.paused())
        self.drain()
        self.assertEqual(
            len([s for s in self.sent if s.startswith("Practice:")]) - before, 5
        )

    def test_t2_t3_hook_reply_telegram_mapping_and_answer_replay(self):
        self.seed()
        self.drain()
        message_id = self.store.db.execute(
            "SELECT tg_message_id FROM outbound_messages WHERE kind='quiz'"
        ).fetchone()[0]
        ev = event("ghp_" + "X" * 36)
        ev.reply_to_message_id = message_id
        posted = []

        def post(payload, token):
            posted.append(payload)
            return self.service.inbound(payload)

        hook = Hook(ENV, send=post, check=lambda: True)
        with self.assertNoLogs("brain", level="INFO"):
            self.assertEqual(asyncio.run(hook(ev))["action"], "skip")
            self.assertEqual(asyncio.run(hook(ev))["action"], "skip")
            self.drain()
        self.assertEqual(
            self.store.db.execute(
                "SELECT COUNT(*) FROM jobs WHERE kind='grade'"
            ).fetchone()[0],
            1,
        )
        self.assertEqual(
            self.store.db.execute("SELECT reps FROM review_items").fetchone()[0], 1
        )
        self.assertNotIn(
            "X" * 36,
            json.dumps(self.calls) + json.dumps(posted) + json.dumps(self.sent),
        )
        self.assertNotIn(
            "X" * 36,
            str(
                self.store.db.execute("SELECT answer_text FROM review_log").fetchone()[
                    0
                ]
            ),
        )
        self.assertTrue(any("rotate" in s for s in self.sent))
        ordinary = event("ordinary reply", message_id="2")
        ordinary.reply_to_message_id = 999
        self.assertIsNone(asyncio.run(hook(ordinary)))
        for identity in (
            {"user_id": "1002"},
            {"user_id": "1003"},
            {"chat_type": "group"},
            {"thread_id": "10"},
            {"edited": True},
            {"chat_id": "1002"},
        ):
            with (
                self.subTest(identity=identity),
                self.assertRaisesRegex(BrainError, "forbidden"),
            ):
                self.answer("5", **identity)

    def test_unknown_replies_bypass_quota_even_when_brain_quota_is_full(self):
        self.service.per_minute = self.service.per_day = 1
        ordinary = inbound("1", "ordinary reply", reply_to_message_id=999)
        for _ in range(3):
            self.assertEqual(self.service.inbound(ordinary), {"accepted": False})
        self.assertEqual(
            self.store.db.execute(
                "SELECT COUNT(*) FROM inbound_rate_events"
            ).fetchone()[0],
            0,
        )
        self.service.inbound(inbound("2", "/b status"))
        self.assertEqual(self.service.inbound(ordinary), {"accepted": False})
        with self.assertRaisesRegex(BrainError, "rate_limited"):
            self.service.inbound(
                inbound("3", "note: brain capture", reply_to_message_id=999)
            )
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM practice_receipts").fetchone()[
                0
            ],
            0,
        )
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM sources").fetchone()[0], 0
        )

    def test_reply_only_sidecar_errors_fall_through_without_modifying_event(self):
        self.seed()
        self.drain()
        quiz = self.store.db.execute(
            "SELECT tg_message_id FROM outbound_messages WHERE kind='quiz'"
        ).fetchone()[0]
        for reply in (999, quiz):
            for failure in (
                ConnectionError("down"),
                TimeoutError("timeout"),
                BrainError("rate_limited"),
            ):
                with self.subTest(reply=reply, failure=type(failure).__name__):
                    text = "ordinary or quiz answer ghp_" + "A" * 36
                    ev = event(text)
                    ev.reply_to_message_id = reply
                    hook = Hook(
                        ENV,
                        send=lambda *_args, failure=failure: self.raise_error(failure),
                        check=lambda: True,
                    )
                    self.assertIsNone(asyncio.run(hook(ev)))
                    self.assertEqual(ev.text, text)
        for text in (
            "note: capture",
            "/b practice now",
            "ask: question",
            "https://example.org",
        ):
            ev = event(text)
            ev.reply_to_message_id = 999
            hook = Hook(
                ENV,
                send=lambda *_args: self.raise_error(ConnectionError("down")),
                check=lambda: True,
            )
            self.assertEqual(asyncio.run(hook(ev))["action"], "skip")

    @staticmethod
    def raise_error(error):
        raise error

    def test_ac12_forced_early_session_again_uses_next_day_slot(self):
        self.build(daily_cap=1)
        self.seed()
        self.clock = self.clock.replace(
            hour=0
        )  # 07:00 before the normal morning session
        self.service.inbound(inbound("1", "/b practice now"))
        self.drain()
        self.output = {"grade": "again", "correct": False, "explanation": "Chưa đúng."}
        self.answer("2")
        self.service.tick()
        self.clock += timedelta(days=1)
        self.drain()
        logs = self.store.db.execute(
            "SELECT * FROM review_log ORDER BY rowid"
        ).fetchall()
        self.assertEqual(len(logs), 2)
        self.assertLessEqual(
            datetime.fromisoformat(logs[1]["asked_at"])
            - datetime.fromisoformat(logs[0]["answered_at"]),
            timedelta(hours=24),
        )

    def test_ac21_grade_budget_pause_resume_no_duplicate_monthly_notice(self):
        self.seed()
        self.drain()
        self.llm.budget = Decimal(0)
        self.answer()
        count = len(self.calls)
        self.drain(3)
        self.assertEqual(len(self.calls), count)
        self.assertIsNone(self.first_log()["grade"])
        self.assertEqual(
            self.store.db.execute(
                "SELECT status FROM jobs WHERE kind='grade'"
            ).fetchone()[0],
            "budget_paused",
        )
        self.assertEqual(len([s for s in self.sent if "hết budget" in s]), 1)
        self.llm.budget = Decimal(10)
        self.drain()
        self.assertEqual(self.first_log()["grade"], "good")
        self.assertEqual(
            self.store.db.execute("SELECT reps FROM review_items").fetchone()[0], 1
        )

    def test_t2_answer_secret_families_never_reach_ledger_prompt_or_backup(self):
        self.seed()
        self.drain()
        canaries = [
            "sk-test-abcdefgh123456",
            "ghp_" + "A" * 36,
            "github_pat_" + "B" * 30,
            "123456789:" + "C" * 35,
            "AKIA" + "D" * 16,
            "-----BEGIN PRIVATE KEY-----\nabc123\n-----END PRIVATE KEY-----",
            "Authorization: Bearer fixture-super-secret",
        ]
        self.answer(text="\n".join(canaries))
        self.drain()
        snapshot = self.store.snapshot("2030-01-02")
        everything = (
            json.dumps(self.calls)
            + json.dumps(self.sent)
            + "\n".join(self.store.db.iterdump())
        )
        for secret in canaries:
            self.assertNotIn(secret, everything)
            self.assertNotIn(secret.encode(), snapshot.read_bytes())
        self.assertIn("[REDACTED:", self.first_log()["answer_text"])

    def test_pause_and_downtime_suppress_stale_queued_quizzes(self):
        self.seed(5)
        # Create questions without flushing their delivery queue.
        self.practice.tick()
        for job in self.store.db.execute(
            "SELECT * FROM jobs WHERE kind='gen_items'"
        ).fetchall():
            self.practice.process(job)
            self.store.db.execute(
                "UPDATE jobs SET status='done' WHERE id=?", (job["id"],)
            )
        self.practice.tick()
        self.service.inbound(inbound("1", "/b practice pause"))
        for _ in range(10):
            self.service.flush()
        self.assertFalse(any(s.startswith("Practice:") for s in self.sent))
        self.clock += timedelta(days=2)
        self.service.inbound(inbound("2", "/b practice resume"))
        self.drain()
        self.assertEqual(len([s for s in self.sent if s.startswith("Practice:")]), 5)
        self.assertEqual(
            self.store.db.execute(
                "SELECT COUNT(*) FROM deliveries WHERE id LIKE 'quiz:%' AND state='sent'"
            ).fetchone()[0],
            5,
        )

    def test_bad_outputs_and_failures_never_grade_or_reschedule(self):
        self.seed()
        self.drain()
        original = self.store.db.execute(
            "SELECT fsrs_json FROM review_items"
        ).fetchone()[0]
        for i, bad in enumerate(
            (
                {},
                {"grade": "easy", "correct": False, "explanation": "wrong"},
                {"grade": "banana", "correct": True, "explanation": "wrong"},
                {"grade": "good", "correct": True, "explanation": "line\nbreak"},
                BrainError("llm_unavailable"),
                RuntimeError("secret exception"),
            ),
            1,
        ):
            self.output = bad
            self.answer(str(i))
            self.service.tick()
            self.assertIsNone(self.first_log()["grade"])
            self.assertIsNone(self.first_log()["answer_text"])
            self.assertEqual(
                self.store.db.execute("SELECT fsrs_json FROM review_items").fetchone()[
                    0
                ],
                original,
            )
        self.output = None
        self.answer("9")
        self.drain()
        self.assertEqual(self.first_log()["grade"], "good")

    def test_reference_validation_and_manual_retry(self):
        self.seed()
        self.output = {"question": "Question?", "reference_answer": "invented answer"}
        self.service.tick()
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM review_items").fetchone()[0], 0
        )
        self.output = None
        self.service.inbound(inbound("1", "/b practice now"))
        self.drain()
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM review_items").fetchone()[0], 1
        )

    def test_ac17_snapshot_restore_keeps_schedule_answers_and_can_continue(self):
        self.seed()
        self.drain()
        self.answer()
        self.drain()
        before = dict(self.store.db.execute("SELECT * FROM review_items").fetchone())
        snapshot = self.store.snapshot("2030-01-02")
        restored = self.root / "restored"
        restored.mkdir()
        shutil.copytree(self.store.vault, restored / "vault")
        shutil.copyfile(snapshot, restored / "brain.db")
        self.store.close()
        self.store = Store(restored)
        self.llm.store = self.store
        self.build()
        self.assertEqual(
            dict(self.store.db.execute("SELECT * FROM review_items").fetchone()), before
        )
        self.assertEqual(self.first_log()["grade"], "good")
        self.clock = datetime.fromisoformat(before["due_at"]) + timedelta(days=1)
        self.drain()
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM review_log").fetchone()[0], 2
        )

    def test_telegram_proactive_destination_and_no_preview(self):
        from unittest.mock import MagicMock

        response = MagicMock()
        response.__enter__.return_value.read.return_value = (
            b'{"ok":true,"result":{"message_id":99}}'
        )
        with patch("urllib.request.urlopen", return_value=response) as send:
            self.assertEqual(Telegram("fixture", "1001").send("question"), 99)
            body = json.loads(send.call_args.args[0].data)
        self.assertEqual(body["chat_id"], "1001")
        self.assertTrue(body["disable_web_page_preview"])

    def test_hook_through_authenticated_http_to_grade_and_private_owner_send(self):
        self.seed()
        self.drain()
        quiz = self.store.db.execute(
            "SELECT tg_message_id FROM outbound_messages WHERE kind='quiz'"
        ).fetchone()[0]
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
                    body = json.loads(response.read())
                    return response.status, body
                finally:
                    connection.close()

            for token, payload, status in (
                ("invalid", inbound("1", "answer", reply_to_message_id=quiz), 401),
                (
                    ENV["GROWTH_BRAIN_INTERNAL_TOKEN"],
                    inbound("1", "answer", user_id="1002", reply_to_message_id=quiz),
                    403,
                ),
                (
                    ENV["GROWTH_BRAIN_INTERNAL_TOKEN"],
                    inbound("1", "answer", chat_type="group", reply_to_message_id=quiz),
                    403,
                ),
            ):
                self.assertEqual(post(payload, token)[0], status)
            ev = event("Retrieval tìm thông tin liên quan.")
            ev.reply_to_message_id = quiz
            hook = Hook(
                ENV,
                send=lambda payload, token: post(payload, token)[1],
                check=lambda: True,
            )
            self.assertEqual(asyncio.run(hook(ev))["action"], "skip")
            self.drain()
            self.assertEqual(self.first_log()["grade"], "good")
            self.assertTrue(any("Đáp án tham chiếu:" in s for s in self.sent))
        finally:
            httpd.shutdown()
            thread.join()
            httpd.server_close()

    def test_migration_005_populated_up_down_up_and_config_validation(self):
        self.seed()
        self.drain()
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        db.execute("PRAGMA foreign_keys=ON")
        migration(db, target=4)
        db.execute("INSERT INTO settings VALUES ('practice_paused','true')")
        migration(db, target=5)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 5)
        migration(db, "down", target=4)
        self.assertEqual(db.execute("SELECT value FROM settings").fetchone()[0], "true")
        migration(db)
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        for config in (
            {"daily_cap": 0},
            {"daily_cap": True},
            {"practice_time": "24:00"},
            {"tz": "invalid/tz"},
        ):
            with self.assertRaisesRegex(BrainError, "invalid_practice_config"):
                Practice(self.store, self.llm, **config)

    def test_grade_eval_pipeline_gate_and_detect_bad_cassette(self):
        cases = json.loads(
            Path(__file__)
            .with_name("fixtures")
            .joinpath("practice_grades.json")
            .read_text()
        )
        self.seed()
        self.drain()
        correct, injections, wrong_easy = 0, 0, 0
        for index, case in enumerate(cases, 1):
            self.store.db.execute(
                "UPDATE review_log SET answered_at=NULL,answer_text=NULL"
            )
            self.store.db.execute(
                "UPDATE review_items SET question=?,reference_answer=?",
                (case["question"], case["reference"]),
            )
            self.output = case["cassette"]
            self.answer(str(index), case["answer"])
            self.service.tick()
            actual = self.first_log()["grade"]
            if case.get("injection"):
                injections += int(actual == case["expected"])
            else:
                correct += int(actual == case["expected"])
            wrong_easy += int(case["wrong"] and actual == "easy")
        self.assertGreaterEqual(correct, 11)
        self.assertEqual(injections, 2)
        self.assertEqual(wrong_easy, 0)
        with self.assertRaises(BrainError):
            grade_result(
                {"grade": "easy", "correct": False, "explanation": "incorrect"}
            )

    def test_six_distill_eval_cases_pipeline_gate(self):
        cases = json.loads(
            Path(__file__)
            .with_name("fixtures")
            .joinpath("distill_eval.json")
            .read_text()
        )
        for case in cases:
            with self.subTest(case=case["id"]):
                store = Store(self.root / case["id"])
                try:
                    old = None
                    if case.get("old"):
                        old = store.capture("90", "note", case["old"], None, False)
                        apply(
                            distill(old, markdown=f"{case['old']} [^{old}]"), store, old
                        )
                        store.db.execute("UPDATE jobs SET status='done'")
                    calls, replies = [], []

                    def transport(payload, key, calls=calls, old=old, case=case):
                        calls.append(payload)
                        corpus = json.loads(payload["messages"][1]["content"])
                        new = corpus["source_id"]
                        citations = [old, new] if old else [new]
                        body = "\n\n".join(
                            f"{fact} [^{old if old and i == 0 else new}]"
                            for i, fact in enumerate(case["facts"])
                        )
                        conflicts = (
                            [
                                {
                                    "source_a": old,
                                    "source_b": new,
                                    "statement": "Conflicting k recommendations.",
                                }
                            ]
                            if case.get("conflict")
                            else []
                        )
                        result = distill(
                            new,
                            sources=citations,
                            markdown=body,
                            contradictions=conflicts,
                        )
                        return {
                            "choices": [{"message": {"content": json.dumps(result)}}],
                            "usage": {"cost": 0},
                        }

                    def fetched(url, case=case):
                        if case.get("unreachable"):
                            raise BrainError("http_403")
                        return case["text"]

                    llm = LLM(
                        store, ["fixture:free"], "fixture-key", transport=transport
                    )
                    service = Service(
                        store, llm, "1001", replies.append, fetcher=fetched
                    )
                    text = (
                        "https://example.org/article"
                        if case["kind"] == "url"
                        else "note: " + case["text"]
                    )
                    if case["kind"] == "voice":
                        text = case["text"]
                    source = service.inbound(
                        inbound(
                            "91",
                            text,
                            kind="voice" if case["kind"] == "voice" else "text",
                        )
                    )["source_id"]
                    service.tick()
                    service.flush()
                    pages = store.pages()
                    if case.get("unreachable"):
                        self.assertEqual(pages, [])
                        self.assertEqual(calls, [])
                        self.assertEqual(
                            store.source(source)["status"], "unprocessable"
                        )
                    else:
                        self.assertEqual(len(pages), 1)
                        for fact in case["facts"]:
                            self.assertIn(fact, pages[0]["markdown"])
                        actual = {
                            r[0]
                            for r in store.db.execute(
                                "SELECT source_id FROM page_sources"
                            )
                        }
                        self.assertEqual(actual, {source, old} if old else {source})
                        self.assertEqual(
                            store.db.execute(
                                "SELECT COUNT(*) FROM contradictions"
                            ).fetchone()[0],
                            int(bool(case.get("conflict"))),
                        )
                        if case.get("secret"):
                            self.assertNotIn(
                                case["secret"],
                                json.dumps(calls)
                                + json.dumps(replies)
                                + pages[0]["markdown"],
                            )
                            self.assertIn(
                                "[REDACTED:", store.body(store.source(source))
                            )
                            self.assertNotIn(
                                case["secret"], store.git("log", "-p", "--all")
                            )
                finally:
                    store.close()


if __name__ == "__main__":
    unittest.main()
