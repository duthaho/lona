#!/usr/bin/env python3
"""Local, content-free Hermes usage snapshots and weekly cron output (stdlib only)."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

MAX_ROWS = 100_000
MAX_FILE = 32_000_000
# Pinned v1.1.0 turn_failure_copy._EXIT_REASON_FAILURES, fails_turn=True.
# Only fixed labels are counted; details after these prefixes are never emitted.
FAILURE_REASONS = (
    "all_retries_exhausted_no_response",
    "pending_tool_result",
    "interpreter_shutdown",
    "repeated_outer_errors",
    "error_near_max_iterations",
    "context_compression_timeout",
    "context_compression_exhausted",
    "ollama_runtime_context_too_small",
)


def safe_path(path):
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("symlink")
    return path


def read_text(path):
    safe_path(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE:
            raise ValueError("unsafe input")
        body = stream.read(MAX_FILE + 1)
        if len(body) > MAX_FILE:
            raise ValueError("large input")
    return body.decode("utf-8")


def number(value):
    if value is None:
        return 0
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or not 0 <= value <= 10**15
    ):
        raise ValueError("invalid counter")
    return value


def fingerprint(value):
    if not isinstance(value, str):
        raise TypeError("invalid id")
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def counters(home):
    """Read only explicit numerical columns; never load prompts/messages/config/auth."""
    path = safe_path(home / "state.db")
    if not path.is_file():
        raise ValueError("missing database")
    for suffix in ("-wal", "-shm"):
        safe_path(Path(str(path) + suffix))
    with contextlib.closing(
        sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=5)
    ) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        # Keep a malicious or unexpectedly huge database from monopolizing cron.
        steps = 0

        def budget():
            nonlocal steps
            steps += 1
            return int(steps > 10_000)

        db.set_progress_handler(budget, 1000)
        rows = db.execute(
            "SELECT id, started_at, input_tokens, output_tokens, cache_read_tokens, "
            "cache_write_tokens, estimated_cost_usd, cost_status FROM sessions LIMIT ?",
            (MAX_ROWS + 1,),
        ).fetchall()
    if len(rows) > MAX_ROWS:
        raise ValueError("too many sessions")
    result = {}
    for sid, started, *values in rows:
        token_values, cost, status = values[:4], values[4], values[5]
        # Cache counters are disjoint in Hermes CanonicalUsage; reasoning is a
        # subset of output, so never add reasoning_tokens a second time.
        result[fingerprint(sid)] = {
            "started": number(started),
            "tokens": sum(int(number(v)) for v in token_values),
            "estimated_usd": number(cost)
            if status == "estimated" and cost is not None
            else None,
        }
    return result


def snapshot(home, now, timezone):
    zone = ZoneInfo(timezone)
    day = now.astimezone(zone).date().isoformat()
    root = safe_path(home / "usage-digest")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = safe_path(root / f"{day}.json")
    # A retry must not move a day's boundary or double count its usage.
    if target.exists():
        return
    payload = {
        "version": 1,
        "at": now.timestamp(),
        "timezone": timezone,
        "sessions": counters(home),
    }
    fd, temporary = tempfile.mkstemp(prefix=".snapshot-", dir=root)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(payload, stream, allow_nan=False)
        # Exclusive publication: concurrent retries leave the first snapshot intact.
        os.link(temporary, target)
    except FileExistsError:
        pass
    finally:
        os.unlink(temporary)
    for path in root.glob("????-??-??.json"):
        if (
            path.name
            < (now.astimezone(zone).date() - timedelta(days=35)).isoformat() + ".json"
        ):
            safe_path(path).unlink()


def alerts(home, start, end):
    """Count native hard-stop diagnostics; job failures are retained latest stamps."""
    lines = []
    try:
        data = json.loads(read_text(home / "cron/jobs.json"))
        jobs = data.get("jobs", []) if isinstance(data, dict) else data
        if isinstance(jobs, dict):
            jobs = list(jobs.values())
        failures = delivery = 0
        for job in jobs:
            failure = job.get("last_failure") or {}
            at = (
                datetime.fromisoformat(failure.get("at", "")).timestamp()
                if failure.get("at")
                else 0
            )
            failures += int(start <= at < end)
            run = job.get("last_run_at")
            if run and start <= datetime.fromisoformat(run).timestamp() < end:
                delivery += int(job.get("last_status") == "delivery_failed")
        lines.append(
            f"Cron: {failures} jobs có last_failure trong kỳ; {delivery} last-run delivery failures."
        )
    except (OSError, ValueError, TypeError, AttributeError):
        lines.append("Cron: không có dữ liệu đọc được (không đồng nghĩa 0 lỗi).")
    # Hermes file logs use naive local process time. astimezone() deliberately
    # applies that same process timezone, not the report's display timezone.
    pattern = re.compile(
        r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d{3} "
        r"(?:INFO|WARNING)(?: \[[^\]\n]{0,128}\])? [A-Za-z0-9_.]+: "
        r"(?:Turn ended with pending tool result \(agent may appear stuck\)\. )?"
        r"Turn ended: reason=(guardrail_halt|"
        + "|".join(FAILURE_REASONS)
        + r")(?=[ (])"
    )
    count = failed_turns = 0
    paths = [
        home / "logs" / f"agent.log{suffix}"
        for suffix in ("", ".1", ".2", ".3", ".4", ".5")
    ]
    readable = 0
    incomplete = False
    for path in paths:
        if not path.exists() and not path.is_symlink():
            continue
        try:
            for line in read_text(path).splitlines():
                match = pattern.match(line)
                if match:
                    at = (
                        datetime.strptime(match[1], "%Y-%m-%d %H:%M:%S")
                        .astimezone()
                        .timestamp()
                    )
                    if start <= at < end:
                        count += int(match[2] == "guardrail_halt")
                        failed_turns += int(match[2] != "guardrail_halt")
            readable += 1
        except (OSError, ValueError):
            incomplete = True
    lines.append(
        f"Tool-loop hard stops: ≥{count} (log giữ lại, có thể thiếu do rotation"
        + ("/lỗi đọc" if incomplete else "")
        + ")."
        if readable
        else "Tool-loop hard stops: không có dữ liệu log đọc được."
    )
    lines.append(
        f"Failed turns đã nhận diện: ≥{failed_turns} (native failure prefixes, log giữ lại)."
        if readable
        else "Failed turns: không có dữ liệu log đọc được."
    )
    return lines


def report(home, now, timezone):
    zone = ZoneInfo(timezone)
    today = now.astimezone(zone).date()
    samples = {}
    for ago in range(8):
        day = (today - timedelta(days=ago)).isoformat()
        try:
            item = json.loads(read_text(home / "usage-digest" / f"{day}.json"))
            if item["version"] != 1 or item["timezone"] != timezone:
                raise ValueError("snapshot mismatch")
            at = number(item["at"])
            if (
                datetime.fromtimestamp(at, zone).date().isoformat() != day
                or at > now.timestamp()
            ):
                raise ValueError("invalid snapshot time")
            if not isinstance(item["sessions"], dict):
                raise TypeError("invalid sessions")
            for key, row in item["sessions"].items():
                if not re.fullmatch(r"[0-9a-f]{16}", key):
                    raise ValueError("invalid fingerprint")
                number(row["tokens"])
                number(row["started"])
                if row["estimated_usd"] is not None:
                    number(row["estimated_usd"])
            samples[day] = item
        except (OSError, ValueError, KeyError, TypeError):
            continue
    lines = [
        "Hermes — usage 7 ngày",
        f"Múi giờ: {timezone}",
        "Token theo khoảng giữa hai snapshot hằng ngày (không phải thời điểm từng call):",
    ]
    top = {}
    for ago in range(7, 0, -1):
        day = today - timedelta(days=ago)
        before = samples.get(day.isoformat())
        after = samples.get((day + timedelta(days=1)).isoformat())
        if before is None or after is None:
            lines.append(f"{day}: không có dữ liệu đủ hai mốc.")
            continue
        reset = missing = 0
        tokens = 0
        for sid, current in after["sessions"].items():
            previous = before["sessions"].get(sid)
            if previous is None and current["started"] < before["at"]:
                missing += 1
                continue
            delta = current["tokens"] - (previous["tokens"] if previous else 0)
            if delta < 0:
                reset += 1
                continue
            tokens += delta
            entry = top.setdefault(sid, {"tokens": 0, "estimate": 0.0, "known": True})
            entry["tokens"] += delta
            a, b = (
                current["estimated_usd"],
                previous["estimated_usd"] if previous else 0,
            )
            if a is None or b is None or a < b:
                entry["known"] = False
            else:
                entry["estimate"] += a - b
        deleted = len(before["sessions"].keys() - after["sessions"].keys())
        start_label = datetime.fromtimestamp(before["at"], zone).strftime("%H:%M")
        end_label = datetime.fromtimestamp(after["at"], zone).strftime("%H:%M")
        lines.append(
            f"{day} {start_label} → +1d {end_label}: {tokens:,} tokens; thiếu/reset/xóa: {missing}/{reset}/{deleted}."
        )
    lines += [
        "Quota subscription/ngày còn lại: không có dữ liệu; token không quy đổi thành quota hay hóa đơn.",
        "Top 3 theo token trong các khoảng đủ dữ liệu (ref nội bộ đã băm):",
    ]
    ranked = sorted(top.items(), key=lambda pair: (-pair[1]["tokens"], pair[0]))[:3]
    for sid, row in ranked:
        cost = (
            f"ước tính API ${row['estimate']:.4f}"
            if row["known"]
            else "chi phí: không có dữ liệu/included"
        )
        lines.append(f"{sid}: {row['tokens']:,} tokens; {cost}.")
    if not ranked:
        lines.append(
            "Không có dữ liệu so sánh; cần baseline và snapshot ngày tiếp theo."
        )
    paid = sorted(
        (
            (sid, row)
            for sid, row in top.items()
            if row["known"] and row["estimate"] > 0
        ),
        key=lambda pair: (-pair[1]["estimate"], pair[0]),
    )[:3]
    lines.append(
        "Top chi phí API ước tính đã biết: "
        + (
            "; ".join(f"{sid} ${row['estimate']:.4f}" for sid, row in paid)
            or "không có dữ liệu"
        )
    )
    start = datetime.combine(
        today - timedelta(days=7), datetime.min.time(), zone
    ).timestamp()
    end = datetime.combine(today, datetime.min.time(), zone).timestamp()
    lines.extend(alerts(home, start, end))
    lines.append(
        "Phạm vi: profile hiện tại; snapshot thiếu không tính là 0; cron là latest stamps, không phải toàn bộ lịch sử runs."
    )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("snapshot", "report"))
    parser.add_argument(
        "--home", type=Path, default=Path(os.environ.get("HERMES_HOME", "/opt/data"))
    )
    parser.add_argument("--timezone", default="Asia/Ho_Chi_Minh")
    args = parser.parse_args()
    try:
        ZoneInfo(args.timezone)
        now = datetime.now(UTC)
        if args.mode == "snapshot":
            snapshot(args.home, now, args.timezone)
            print("[SILENT]")
        else:
            print(report(args.home, now, args.timezone))
    except Exception:  # noqa: BLE001 -- privacy boundary: suppress input/error details
        parser.exit(
            1, "Usage digest unavailable; inspect local state (details withheld).\n"
        )


if __name__ == "__main__":
    main()
