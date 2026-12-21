"""Single-writer SQLite store, versioned migrations, safe vault writes and snapshots."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import subprocess
import threading
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import yaml

from .security import BrainError, redact, safe_slug


def now() -> str:
    return datetime.now(UTC).isoformat()


def uid(prefix: str) -> str:
    return prefix + uuid.uuid4().hex


def migration(db: sqlite3.Connection, direction="up", target=None):
    """Down is for isolated migration verification; runtime only applies up."""
    version = db.execute("PRAGMA user_version").fetchone()[0]
    latest = 6
    if target is None:
        target = latest if direction == "up" else 0
    if (
        direction not in {"up", "down"}
        or not 0 <= version <= latest
        or not 0 <= target <= latest
    ):
        raise BrainError("unsupported_schema_version")
    if (direction == "up" and target < version) or (
        direction == "down" and target > version
    ):
        raise BrainError("invalid_migration_direction")
    steps = (
        range(version + 1, target + 1)
        if direction == "up"
        else range(version, target, -1)
    )
    for number in steps:
        script = (
            Path(__file__)
            .with_name("migrations")
            .joinpath(f"{number:03}_{direction}.sql")
            .read_text()
        )
        db.executescript("BEGIN IMMEDIATE;\n" + script + "\nCOMMIT;")


class Store:
    def __init__(self, root: Path, cleaner=redact):
        self.root, self.clean = Path(root).resolve(), cleaner
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.vault = self.root / "vault"
        if self.vault.is_symlink() or (self.vault / ".git").is_symlink():
            raise BrainError("unsafe_path")
        self.vault.mkdir(exist_ok=True, mode=0o700)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(
            self.root / "brain.db", check_same_thread=False, isolation_level=None
        )
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA secure_delete=ON")
        migration(self.db)
        self.db.execute("UPDATE jobs SET status='queued' WHERE status='running'")
        if not (self.vault / ".git").exists():
            self.git("init", "-q")
        self.git("config", "user.name", "Lona Brain")
        self.git("config", "user.email", "brain@localhost")

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self.db
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise

    def git(self, *args):
        result = subprocess.run(
            [
                "git",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "commit.gpgsign=false",
                "-C",
                str(self.vault),
                *args,
            ],
            check=False,
            capture_output=True,
            timeout=10,
        )
        if result.returncode:
            raise BrainError("vault_git_failed")
        return result.stdout.decode().strip()

    def path(self, relative: str) -> Path:
        path = self.vault / relative
        if path.is_symlink() or not path.resolve().is_relative_to(self.vault):
            raise BrainError("unsafe_path")
        return path

    def write(self, relative: str, text: str):
        if self.clean(text) != text:
            raise BrainError("secret_scan_failed")
        path = self.path(relative)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        staging = path.with_suffix(".pending")
        if staging.is_symlink():
            raise BrainError("unsafe_path")
        with staging.open("w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        staging.chmod(0o600)
        staging.replace(path)

    def commit(self, message: str):
        # Fail closed before anything enters git history, including manually edited files.
        for path in self.vault.rglob("*"):
            if ".git" in path.relative_to(self.vault).parts:
                continue
            if path.is_symlink():
                raise BrainError("unsafe_path")
            if path.is_file():
                text = path.read_text(encoding="utf-8")
                if self.clean(text) != text:
                    raise BrainError("secret_scan_failed")
        self.git("add", "--all")
        self.git("commit", "--allow-empty", "-q", "-m", message)

    def capture(
        self, message_id: str, kind: str, text: str, url: str | None, redacted: bool
    ) -> str:
        text, url = self.clean(text), self.clean(url) if url else None
        fingerprint = hashlib.sha256(
            json.dumps(
                {"kind": kind, "text": text, "url": url},
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        stamp = now()
        with self.transaction() as db:
            if db.execute(
                """SELECT 1 FROM skill_command_receipts WHERE message_id=:id
                UNION ALL SELECT 1 FROM ask_receipts WHERE message_id=:id""",
                {"id": message_id},
            ).fetchone():
                raise BrainError("receipt_conflict")
            receipt = db.execute(
                "SELECT source_id,content_sha256 FROM inbound_receipts WHERE message_id=?",
                (message_id,),
            ).fetchone()
            if receipt:
                if receipt["content_sha256"] != fingerprint:
                    logging.getLogger(__name__).warning("Brain receipt_conflict")
                    raise BrainError("receipt_conflict")
                return receipt[0]
            normalized = url
            if url:
                try:
                    parsed = urlsplit(url)
                    normalized = urlunsplit(
                        (
                            parsed.scheme.lower(),
                            parsed.netloc.lower(),
                            parsed.path or "/",
                            parsed.query,
                            "",
                        )
                    )
                except ValueError:
                    pass  # Redacted URL metadata remains stored but cannot be fetched.
            url_hash = hashlib.sha256(normalized.encode()).hexdigest() if url else None
            existing = (
                db.execute(
                    "SELECT id FROM sources WHERE url_sha256=?", (url_hash,)
                ).fetchone()
                if url
                else None
            )
            if existing:
                db.execute(
                    "INSERT INTO inbound_receipts (message_id,source_id,content_sha256) VALUES (?,?,?)",
                    (message_id, existing[0], fingerprint),
                )
                return existing[0]
            source_id = uid("src_")
            content_path = f"sources/{stamp[:4]}/{stamp[5:7]}/{source_id}.md"
            metadata = {
                "id": source_id,
                "url": url,
                "captured_at": stamp,
                "kind": kind,
                "origin": "hook",
            }
            self.write(
                content_path,
                "---\n" + json.dumps(metadata, ensure_ascii=False) + "\n---\n" + text,
            )
            self.commit(f"capture {source_id}")
            db.execute(
                """INSERT INTO sources
                (id,kind,url,url_sha256,content_path,content_sha256,status,redactions_json,tg_message_id,captured_at,updated_at,origin)
                VALUES (?,?,?,?,?,?,'queued',?,?,?,?,'hook')""",
                (
                    source_id,
                    kind,
                    url,
                    url_hash,
                    content_path,
                    hashlib.sha256(text.encode()).hexdigest(),
                    json.dumps([{"type": "capture", "count": 1}] if redacted else []),
                    int(message_id),
                    stamp,
                    stamp,
                ),
            )
            db.execute(
                "INSERT INTO inbound_receipts (message_id,source_id,content_sha256) VALUES (?,?,?)",
                (message_id, source_id, fingerprint),
            )
            db.execute(
                """INSERT INTO jobs (id,kind,payload_json,status,run_after,created_at,updated_at)
                VALUES (?,'distill',?,'queued',?,?,?)""",
                (
                    uid("job_"),
                    json.dumps({"source_id": source_id}),
                    stamp,
                    stamp,
                    stamp,
                ),
            )
            return source_id

    def enqueue_ask(self, message_id: str, question: str):
        """Persist only redacted questions; exact retries retain the same job."""
        question = self.clean(question)
        if not question.strip() or len(question.encode()) > 4000:
            raise BrainError("invalid_ask_question")
        with self.transaction() as db:
            if db.execute(
                """SELECT 1 FROM inbound_receipts WHERE message_id=:id
                UNION ALL SELECT 1 FROM skill_command_receipts WHERE message_id=:id""",
                {"id": message_id},
            ).fetchone():
                raise BrainError("receipt_conflict")
            previous = db.execute(
                "SELECT question,job_id FROM ask_receipts WHERE message_id=?",
                (message_id,),
            ).fetchone()
            if previous:
                if previous["question"] != question:
                    raise BrainError("receipt_conflict")
                return previous["job_id"]
            job_id, stamp = uid("job_"), now()
            db.execute(
                """INSERT INTO jobs (id,kind,payload_json,status,run_after,created_at,updated_at)
                VALUES (?,'ask',?,'queued',?,?,?)""",
                (
                    job_id,
                    json.dumps({"message_id": message_id, "question": question}),
                    stamp,
                    stamp,
                    stamp,
                ),
            )
            db.execute(
                "INSERT INTO ask_receipts VALUES (?,?,?)",
                (message_id, question, job_id),
            )
            return job_id

    def admit_inbound(self, timestamp: float, per_minute: int, per_day: int):
        """One global owner quota, atomically shared by threads/processes and retained on restart."""
        with self.transaction() as db:
            minute_count, day_count = db.execute(
                "SELECT COALESCE(SUM(occurred_at > ?),0),COUNT(*) FROM inbound_rate_events WHERE occurred_at > ?",
                (timestamp - 60, timestamp - 86_400),
            ).fetchone()
            if minute_count >= per_minute or day_count >= per_day:
                raise BrainError("rate_limited")
            db.execute(
                "DELETE FROM inbound_rate_events WHERE occurred_at <= ?",
                (timestamp - 86_400,),
            )
            db.execute("INSERT INTO inbound_rate_events VALUES (?)", (timestamp,))

    def source(self, source_id):
        return self.db.execute(
            "SELECT * FROM sources WHERE id=?", (source_id,)
        ).fetchone()

    def body(self, source):
        return self.path(source["content_path"]).read_text().split("\n---\n", 1)[1]

    def fetched(self, source, text):
        with self.transaction() as db:
            metadata = {
                "id": source["id"],
                "url": source["url"],
                "captured_at": source["captured_at"],
                "kind": source["kind"],
                "origin": source["origin"],
            }
            self.write(
                source["content_path"],
                "---\n" + json.dumps(metadata, ensure_ascii=False) + "\n---\n" + text,
            )
            self.commit(f"fetch {source['id']}")
            db.execute(
                "UPDATE sources SET status='fetched',updated_at=?,content_sha256=? WHERE id=?",
                (now(), hashlib.sha256(text.encode()).hexdigest(), source["id"]),
            )

    def delivery(self, key, text):
        self.db.execute(
            "INSERT OR IGNORE INTO deliveries VALUES (?,?,'queued',?)",
            (key, self.clean(text)[:3900], now()),
        )

    def snapshot(self, day: str):
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
            raise BrainError("invalid_snapshot_date")
        directory = self.root / "snapshots"
        if directory.is_symlink():
            raise BrainError("unsafe_path")
        directory.mkdir(exist_ok=True, mode=0o700)
        target = directory / f"brain-{day}.db"
        staging = directory / f"brain-{uuid.uuid4().hex}.db"
        with self.lock:
            self.db.execute("VACUUM INTO ?", (str(staging),))
            staging.chmod(0o600)
            staging.replace(target)
        return target

    def pages(self):
        return [
            dict(row) | {"markdown": self.path(row["path"]).read_text()}
            for row in self.db.execute("SELECT * FROM wiki_pages ORDER BY slug")
        ]

    def index_page(self, slug, metadata, body):
        page_id = metadata["id"]
        self.db.execute(
            """INSERT INTO wiki_pages (id,slug,title,path,created_at,updated_at)
            VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,updated_at=excluded.updated_at""",
            (
                page_id,
                slug,
                metadata["title"],
                f"wiki/{slug}.md",
                metadata["updated"],
                metadata["updated"],
            ),
        )
        self.db.execute("DELETE FROM page_aliases WHERE page_id=?", (page_id,))
        for alias in {value.casefold() for value in metadata["aliases"]}:
            self.db.execute("INSERT INTO page_aliases VALUES (?,?)", (alias, page_id))
        self.db.execute("DELETE FROM page_sources WHERE page_id=?", (page_id,))
        for source_id in metadata["sources"]:
            self.db.execute(
                "INSERT INTO page_sources VALUES (?,?,?)",
                (page_id, source_id, metadata["updated"]),
            )
        self.db.execute("DELETE FROM wiki_fts WHERE slug=?", (slug,))
        self.db.execute(
            "INSERT INTO wiki_fts VALUES (?,?,?,?)",
            (slug, metadata["title"], " ".join(metadata["aliases"]), body),
        )
        self.db.execute("DELETE FROM contradictions WHERE page_id=?", (page_id,))
        for item in metadata.get("contradictions", []):
            self.db.execute(
                "INSERT INTO contradictions VALUES (?,?,?,?,?,'open',?)",
                (
                    uid("ct_"),
                    page_id,
                    item["source_a"],
                    item["source_b"],
                    item["statement"],
                    metadata["updated"],
                ),
            )

    def rebuild(self):
        with self.transaction():
            self.db.execute("DELETE FROM wiki_fts")
            for path in sorted((self.vault / "wiki").glob("*.md")):
                safe_slug(path.stem)
                text = self.path(f"wiki/{path.name}").read_text()
                _, header, body = text.split("---", 2)
                metadata = yaml.safe_load(header)
                self.index_page(path.stem, metadata, body)

    def undo(self, slug):
        safe_slug(slug)
        with self.lock:
            path = f"wiki/{slug}.md"
            previous = self.git("log", "--format=%H", "--", path).splitlines()
            if len(previous) < 2:
                raise BrainError("no_previous_revision")
            text = self.git("show", f"{previous[1]}:{path}") + "\n"
            self.write(path, text)
            self.commit(f"undo {slug}")
            self.rebuild()
