"""Deterministic Skill Map and owner-confirmed, durable evidence proposals."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import shlex
import time
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from .security import BrainError
from .store import now, uid

INPUT_ERRORS = {
    "unknown_or_ambiguous_skill": "Không tìm thấy skill duy nhất. Gửi /b skills và dùng id của skill.",
    "invalid_evidence_url": "URL evidence không hợp lệ. Dùng URL http(s) không chứa credential hoặc secret.",
    "invalid_skill_command": "Lệnh skill không hợp lệ. Dùng /b skill add|rm|rename|level; đặt tên có khoảng trắng trong dấu nháy.",
    "invalid_evidence_command": "Lệnh evidence không hợp lệ. Dùng evidence: <url> <skill> hoặc /b evidence move|rm <id>.",
    "invalid_skill_level": "Level skill phải là số nguyên từ 1 đến 5.",
    "invalid_skill_level_or_track": "Track phải là staff hoặc ai_agents; level phải từ 1 đến 5.",
    "invalid_skill_name": "Tên skill không hợp lệ. Dùng tên dài 1–100 ký tự, không chứa URL hoặc ký tự định dạng.",
    "duplicate_skill": "Tên skill đã tồn tại. Gửi /b skills để kiểm tra và chọn tên khác.",
    "unknown_evidence": "Không tìm thấy evidence đã xác nhận. Gửi /b evidence để xem id.",
    "duplicate_evidence": "Evidence này đã liên kết với skill đích. Gửi /b evidence để kiểm tra.",
}


class Skills:
    def __init__(self, store, owner, clock=time.time, template=None):
        self.store, self.owner, self.clock = store, owner, clock
        self.template = template or Path(__file__).with_name("skill-map-starter.yaml")
        if not self.template.exists():
            self.template = (
                Path(__file__).resolve().parents[3]
                / "config/brain/skill-map-starter.yaml"
            )

    def active(self):
        return self.store.db.execute(
            "SELECT * FROM skills WHERE status='active' ORDER BY id"
        ).fetchall()

    def skill(self, name):
        rows = self.store.db.execute(
            "SELECT * FROM skills WHERE status='active' AND (id=? OR name=? COLLATE NOCASE)",
            (name, name),
        ).fetchall()
        if len(rows) != 1:
            raise BrainError("unknown_or_ambiguous_skill")
        return rows[0]

    def label(self, text):
        if (
            not isinstance(text, str)
            or not 1 <= len(text) <= 100
            or any(ord(c) < 32 for c in text)
            or re.search(r"[<>\[\]|]|https?://", text)
            or self.store.clean(text) != text
        ):
            raise BrainError("invalid_skill_name")
        return text

    def url(self, value):
        try:
            parsed = urlsplit(value)
            valid = (
                parsed.scheme in {"http", "https"}
                and parsed.hostname
                and not parsed.username
                and not parsed.password
            )
        except ValueError:
            valid = False
        if (
            not valid
            or len(value) > 2000
            or any(c.isspace() or ord(c) < 32 for c in value)
            or self.store.clean(value) != value
            or "[REDACTED:" in value
        ):
            raise BrainError("invalid_evidence_url")
        return value

    def nonce(self, kind, ref_id=None, payload=None):
        code = "e" + secrets.token_hex(16)
        self.store.db.execute(
            "INSERT INTO skill_actions VALUES(?,?,?,?,?,?,NULL)",
            (
                hashlib.sha256(code.encode()).hexdigest(),
                self.owner,
                kind,
                ref_id,
                json.dumps(payload or {}, ensure_ascii=False),
                self.clock() + 7 * 86400,
            ),
        )
        return code

    def view(self):
        lines, gaps = ["Skill Map"], []
        for skill in self.active():
            count, last = self.store.db.execute(
                "SELECT COUNT(*),MAX(COALESCE(occurred_at,decided_at)) FROM evidence "
                "WHERE skill_id=? AND status='confirmed'",
                (skill["id"],),
            ).fetchone()
            lines.append(
                f"{skill['id']} — {skill['name']}: {skill['level']}/5; evidence {count}; hoạt động {last or 'n/a'}"
            )
            gaps.append(
                (max(0, (skill["target_level"] or 5) - skill["level"]), skill["name"])
            )
        lines.append(
            "Top gaps: "
            + ", ".join(
                f"{name} (+{gap})"
                for gap, name in sorted(gaps, key=lambda x: (-x[0], x[1]))[:3]
            )
        )
        return "\n".join(lines)

    def export(self):
        self.store.write("skills/skill-map.md", self.view() + "\n")
        self.store.commit("Update skill map")

    def reply(self, message_id, text):
        chunks = [""]
        for line in text.splitlines():
            if len(chunks[-1]) + len(line) + 1 > 3500:
                chunks.append("")
            chunks[-1] += line + "\n"
        for index, chunk in enumerate(chunks):
            key = f"command:{message_id}" + (f":{index}" if index else "")
            self.store.delivery(key, chunk.rstrip())

    def add(self, ident, name, track, level=1, target=5, description=""):
        self.label(name)
        if (
            track not in {"staff", "ai_agents"}
            or type(level) is not int
            or not 1 <= level <= 5
        ):
            raise BrainError("invalid_skill_level_or_track")
        if type(target) is not int or not 1 <= target <= 5:
            raise BrainError("invalid_skill_level_or_track")
        if self.store.db.execute(
            "SELECT 1 FROM skills WHERE name=? COLLATE NOCASE AND status='active'",
            (name,),
        ).fetchone():
            raise BrainError("duplicate_skill")
        self.store.db.execute(
            "INSERT INTO skills(id,name,description,track,level,target_level,status,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,'active',?,?)",
            (ident, name, description, track, level, target, now(), now()),
        )

    def confirm(self, code, accept):
        digest = hashlib.sha256(code.encode()).hexdigest()
        row = self.store.db.execute(
            "SELECT * FROM skill_actions WHERE nonce_hash=? AND owner_id=? AND used_at IS NULL AND expires_at>?",
            (digest, self.owner, self.clock()),
        ).fetchone()
        if not row:
            return "Mã không hợp lệ, đã dùng hoặc hết hạn."
        self.store.db.execute(
            "UPDATE skill_actions SET used_at=? WHERE nonce_hash=?",
            (self.clock(), digest),
        )
        if row["kind"] == "onboard":
            if accept and not self.active():
                for item in json.loads(row["payload_json"])["skills"]:
                    previous = self.store.db.execute(
                        "SELECT name FROM skills WHERE id=? AND status='removed'",
                        (item["id"],),
                    ).fetchone()
                    if previous:
                        if self.store.db.execute(
                            "SELECT 1 FROM skills WHERE name=? COLLATE NOCASE AND status='active'",
                            (previous["name"],),
                        ).fetchone():
                            raise BrainError("duplicate_skill")
                        self.store.db.execute(
                            "UPDATE skills SET status='active',updated_at=? WHERE id=?",
                            (now(), item["id"]),
                        )
                        continue
                    self.add(
                        item["id"],
                        item["name"],
                        item["track"],
                        item["level"],
                        item["target_level"],
                        item["description"],
                    )
        else:
            evidence = self.store.db.execute(
                "SELECT * FROM evidence WHERE id=?", (row["ref_id"],)
            ).fetchone()
            if evidence and evidence["status"] == "proposed":
                active = self.store.db.execute(
                    "SELECT 1 FROM skills WHERE id=? AND status='active'",
                    (evidence["skill_id"],),
                ).fetchone()
                self.store.db.execute(
                    "UPDATE evidence SET status=?,decided_at=? WHERE id=?",
                    (
                        "confirmed" if accept and active else "rejected",
                        now(),
                        row["ref_id"],
                    ),
                )
        return "Đã xác nhận." if accept else "Đã từ chối."

    def propose(
        self, skill, url, origin, external_key, *, source_id=None, occurred_at=None
    ):
        if self.store.db.execute(
            "SELECT 1 FROM evidence WHERE external_key=? AND skill_id=?",
            (external_key, skill["id"]),
        ).fetchone():
            return
        ident = uid("ev_")
        self.store.db.execute(
            "INSERT INTO evidence(id,skill_id,kind,url,source_id,external_key,origin,status,occurred_at,proposed_at) "
            "VALUES(?,?,?,?,?,?,?,'proposed',?,?)",
            (
                ident,
                skill["id"],
                "pr" if origin == "github" else "source",
                url,
                source_id,
                external_key,
                origin,
                occurred_at,
                now(),
            ),
        )
        code = self.nonce("evidence", ident)
        # No generated title/body is ever shown in a confirmation.
        self.store.delivery(
            f"proposal:{ident}",
            f"Evidence → {skill['name']} ({skill['id']})\n{url}\n✅ {code}\n❌ {code}\nMã hết hạn sau 7 ngày.",
        )

    def rank(self, text):
        words = set(re.findall(r"\w+", text.casefold()))
        scored = []
        for skill in self.active():
            keywords = set(
                re.findall(
                    r"\w+",
                    (skill["name"] + " " + (skill["description"] or "")).casefold(),
                )
            )
            score = len(words & keywords)
            if score:
                scored.append((score, skill))
        scored.sort(key=lambda item: (-item[0], item[1]["id"]))
        return [skill for _, skill in scored[:3]]

    def distilled(self, source_id, text):
        with self.store.transaction():
            if not self.active():
                return
            if self.store.db.execute(
                "SELECT 1 FROM evidence WHERE external_key=?", ("source:" + source_id,)
            ).fetchone():
                return
            source = self.store.source(source_id)
            if source["url"]:
                try:
                    url = self.url(source["url"])
                except BrainError:
                    return  # A redacted URL cannot be offered as a real evidence URL.
            else:
                url = source["content_path"]
            for skill in self.rank(text):
                self.propose(
                    skill,
                    url,
                    "distill",
                    "source:" + source_id,
                    source_id=source_id,
                    occurred_at=source["captured_at"],
                )

    def command(self, message_id, text):
        if not (
            text in {"/b onboard", "/b skills", "/b evidence"}
            or text.startswith(("/b skill ", "/b evidence ", "evidence:", "✅ ", "❌ "))
        ):
            return False
        fingerprint = hashlib.sha256(text.encode()).hexdigest()
        with self.store.transaction():
            if self.store.db.execute(
                """SELECT 1 FROM inbound_receipts WHERE message_id=:id
                UNION ALL SELECT 1 FROM ask_receipts WHERE message_id=:id""",
                {"id": message_id},
            ).fetchone():
                raise BrainError("receipt_conflict")
            receipt = self.store.db.execute(
                "SELECT fingerprint FROM skill_command_receipts WHERE message_id=?",
                (message_id,),
            ).fetchone()
            if receipt:
                if receipt[0] != fingerprint:
                    raise BrainError("receipt_conflict")
                return True
            # Roll back any partial mutation before acknowledging an input error.
            self.store.db.execute("SAVEPOINT skill_command")
            try:
                response = self._execute(text)
            except BrainError as exc:
                if str(exc) not in INPUT_ERRORS:
                    raise
                self.store.db.execute("ROLLBACK TO skill_command")
                self.store.db.execute("RELEASE skill_command")
                response = INPUT_ERRORS[str(exc)]
            else:
                self.store.db.execute("RELEASE skill_command")
                self.export()
            self.reply(message_id, response)
            self.store.db.execute(
                "INSERT INTO skill_command_receipts VALUES(?,?)",
                (message_id, fingerprint),
            )
        return True

    def _execute(self, text):
        try:
            parts = shlex.split(text)
        except ValueError:
            raise BrainError("invalid_skill_command") from None
        if text == "/b onboard":
            if self.active():
                response = self.view()
            else:
                payload = yaml.safe_load(self.template.read_text())
                # The draft must describe the retained skills that acceptance restores.
                for item in payload["skills"]:
                    previous = self.store.db.execute(
                        "SELECT * FROM skills WHERE id=? AND status='removed'",
                        (item["id"],),
                    ).fetchone()
                    if previous:
                        item.update(
                            {
                                field: previous[field]
                                for field in (
                                    "name",
                                    "description",
                                    "track",
                                    "level",
                                    "target_level",
                                )
                            }
                        )
                code = self.nonce("onboard", payload=payload)
                response = (
                    "Skill Map khởi đầu:\n"
                    + "\n".join(
                        f"{s['name']}: {s['level']}/5 → {s['target_level']}/5"
                        for s in payload["skills"]
                    )
                    + f"\n✅ {code}\n❌ {code}"
                )
        elif text == "/b skills":
            response = self.view()
        elif parts[0] in {"✅", "❌"} and len(parts) == 2:
            response = self.confirm(parts[1], parts[0] == "✅")
        elif parts[0] == "evidence:" and len(parts) >= 3:
            url, skill = self.url(parts[1]), self.skill(" ".join(parts[2:]))
            key = "manual:" + hashlib.sha256(url.encode()).hexdigest()
            previous = self.store.db.execute(
                "SELECT id,status FROM evidence WHERE external_key=? AND skill_id=?",
                (key, skill["id"]),
            ).fetchone()
            if previous and previous["status"] == "removed":
                self.store.db.execute(
                    "UPDATE evidence SET status='confirmed',decided_at=? WHERE id=?",
                    (now(), previous["id"]),
                )
            elif not previous:
                self.store.db.execute(
                    "INSERT INTO evidence(id,skill_id,kind,url,external_key,origin,status,occurred_at,proposed_at,decided_at) "
                    "VALUES(?,?,'other',?,?,'manual','confirmed',?,?,?)",
                    (uid("ev_"), skill["id"], url, key, now(), now(), now()),
                )
            response = "Đã thêm evidence."
        elif parts[:2] == ["/b", "skill"]:
            if len(parts) == 5 and parts[2] == "add":
                self.add(uid("sk_"), parts[4], parts[3])
            elif len(parts) == 4 and parts[2] == "rm":
                skill = self.skill(parts[3])
                self.store.db.execute(
                    "UPDATE skills SET status='removed',updated_at=? WHERE id=?",
                    (now(), skill["id"]),
                )
            elif len(parts) == 5 and parts[2] in {"rename", "level"}:
                skill = self.skill(parts[3])
                if parts[2] == "rename":
                    name = self.label(parts[4])
                    if self.store.db.execute(
                        "SELECT 1 FROM skills WHERE name=? COLLATE NOCASE AND id<>? AND status='active'",
                        (name, skill["id"]),
                    ).fetchone():
                        raise BrainError("duplicate_skill")
                    self.store.db.execute(
                        "UPDATE skills SET name=?,updated_at=? WHERE id=?",
                        (name, now(), skill["id"]),
                    )
                else:
                    if parts[4] not in {"1", "2", "3", "4", "5"}:
                        raise BrainError("invalid_skill_level")
                    self.store.db.execute(
                        "UPDATE skills SET level=?,updated_at=? WHERE id=?",
                        (int(parts[4]), now(), skill["id"]),
                    )
            else:
                raise BrainError("invalid_skill_command")
            response = self.view()
        elif parts[:2] == ["/b", "evidence"]:
            if len(parts) == 2:
                response = (
                    "\n".join(
                        f"{r['id']} → {r['skill_id']} {r['url']}"
                        for r in self.store.db.execute(
                            "SELECT * FROM evidence WHERE status='confirmed' ORDER BY id"
                        )
                    )
                    or "Chưa có evidence."
                )
            elif len(parts) in {4, 5} and parts[2] in {"rm", "move"}:
                row = self.store.db.execute(
                    "SELECT * FROM evidence WHERE id=? AND status='confirmed'",
                    (parts[3],),
                ).fetchone()
                if not row:
                    raise BrainError("unknown_evidence")
                if parts[2] == "rm" and len(parts) == 4:
                    self.store.db.execute(
                        "UPDATE evidence SET status='removed',decided_at=? WHERE id=?",
                        (now(), row["id"]),
                    )
                elif parts[2] == "move" and len(parts) == 5:
                    skill = self.skill(parts[4])
                    if self.store.db.execute(
                        "SELECT 1 FROM evidence WHERE external_key=? AND skill_id=? AND id<>?",
                        (row["external_key"], skill["id"], row["id"]),
                    ).fetchone():
                        raise BrainError("duplicate_evidence")
                    self.store.db.execute(
                        "UPDATE evidence SET skill_id=?,decided_at=? WHERE id=?",
                        (skill["id"], now(), row["id"]),
                    )
                else:
                    raise BrainError("invalid_evidence_command")
                response = "Đã cập nhật evidence."
            else:
                raise BrainError("invalid_evidence_command")
        else:
            raise BrainError("invalid_skill_command")
        return response
