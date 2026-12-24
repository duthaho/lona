#!/usr/bin/env python3
"""Configure installed chief skills locally and print explicit cron commands."""

import argparse
import copy
import re
import shlex
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import yaml
from hermes_team import atomic_bytes

TOPICS = {
    "Work": "chief-work",
    "Learning": "chief-learning",
    "Blog": "chief-blog",
    "Ops": "chief-ops",
}
JOBS = (
    ("morning", "0 8 * * *", "Learning", None),
    ("dev", "0 9 * * 1-5", "Work", "chief-dev.py"),
    ("releases", "0 */6 * * *", "Ops", "chief-releases.py"),
    ("blog", "0 10 * * 6", "Blog", None),
    ("weekly", "0 19 * * 0", "Learning", None),
)


def configure(config, chat, threads):
    if not re.fullmatch(r"[1-9][0-9]*", chat):
        raise ValueError("A positive owner DM chat ID is required")
    if set(threads) != set(TOPICS) or any(
        type(t) is not int or t <= 0 for t in threads.values()
    ):
        raise ValueError("All four positive topic IDs are required")
    if len(set(threads.values())) != 4:
        raise ValueError("Topic IDs must be distinct")
    result = copy.deepcopy(config)
    extra = (
        result.setdefault("platforms", {})
        .setdefault("telegram", {})
        .setdefault("extra", {})
    )
    entries = extra.setdefault("dm_topics", [])
    entry = next((e for e in entries if str(e["chat_id"]) == chat), None)
    if entry is None:
        entry = {"chat_id": chat, "topics": []}
        entries.append(entry)
    topics = entry.setdefault("topics", [])
    for name, skill in TOPICS.items():
        current = next((t for t in topics if t.get("name") == name), None)
        if current is None:
            current = {"name": name}
            topics.append(current)
        current.update(thread_id=threads[name], skill=skill)
    # Explicit local transcription avoids sending voice notes to a paid provider.
    result.setdefault("stt", {}).update(enabled=True, provider="local")
    security = result.setdefault("security", {})
    patterns = security.get("protected_instruction_extra_patterns", [])
    if not isinstance(patterns, list) or any(not isinstance(p, str) for p in patterns):
        raise ValueError("Protected instruction patterns must be a list of strings")
    security["protected_instruction_files"] = True
    security["protected_instruction_extra_patterns"] = list(
        dict.fromkeys([*patterns, "chief*.py"])
    )
    approvals = result.setdefault("approvals", {})
    if approvals.get("mode") != "manual":
        approvals["mode"] = "smart"
    for key in ("cron_mode", "unattended_mode", "single_query_mode"):
        approvals[key] = "deny"
    rules = approvals.setdefault("tools", {})
    # Shell/code execution cannot silently turn a read-only skill into a write.
    for tool in (
        "*send*",
        "*post*",
        "*push*",
        "*email*",
        "*create*",
        "*update*",
        "*delete*",
        "*publish*",
        "terminal",
        "execute_code",
        "write_file",
        "patch",
        "skill_manage",
    ):
        if rules.get(tool) != "deny":
            rules[tool] = "ask"
    # Blog needs read_file for ideas.jsonl. The write and skill-mutation gates
    # above require human approval, which is denied for unattended cron runs.
    result.setdefault("platform_toolsets", {})["cron"] = ["web", "file", "skills"]
    return result


def cron_commands(chat, threads, timezone, review):
    ZoneInfo(timezone)
    url = urlsplit(review)
    if (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username
        or url.password
    ):
        raise ValueError("A Growth Brain review URL without credentials is required")
    commands = []
    for mode, schedule, topic, script in JOBS:
        prompt = f"chief-of-staff mode={mode}."
        if mode == "weekly":
            prompt += f" Link to the existing Growth Brain review: {review}"
        command = [
            "./deploy.sh",
            "hermes",
            "cli",
            "cron",
            "create",
            schedule,
            prompt,
            "--name",
            f"chief-{mode}",
            "--skill",
            "chief-of-staff",
            "--timezone",
            timezone,
            "--deliver",
            f"telegram:{chat}:{threads[topic]}",
            "--paused",
        ]
        if script:
            command += ["--script", script]
        if mode == "releases":
            # Marker/changes go straight to the native delivery filter, no LLM drift.
            command += ["--no-agent"]
        commands.append(command)
    return commands


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path("data/hermes"))
    parser.add_argument("--chat", required=True)
    for name in TOPICS:
        parser.add_argument(f"--{name.lower()}", type=int, required=True)
    parser.add_argument("--timezone", default="Asia/Ho_Chi_Minh")
    parser.add_argument("--brain-review-url", required=True)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write config and pre-run scripts; otherwise plan only",
    )
    args = parser.parse_args()
    threads = {name: getattr(args, name.lower()) for name in TOPICS}
    config_path = args.home / "config.yaml"
    try:
        current = yaml.safe_load(config_path.read_text())
        updated = configure(current, args.chat, threads)
        commands = cron_commands(
            args.chat, threads, args.timezone, args.brain_review_url
        )
        for skill in ["chief-of-staff", *TOPICS.values()]:
            if not (args.home / "skills" / skill / "SKILL.md").is_file():
                raise ValueError("Install chief-of-staff first")
        if args.apply:
            for mode in ("dev", "releases"):
                content = (
                    "import os, runpy, sys\nfrom pathlib import Path\n"
                    "root = Path(os.environ.get('HERMES_HOME', '/opt/data'))\n"
                    f"sys.argv = ['chief.py', '{mode}']\n"
                    "runpy.run_path(str(root / 'skills/chief-of-staff/scripts/chief.py'), run_name='__main__')\n"
                )
                atomic_bytes(
                    args.home / "scripts" / f"chief-{mode}.py", content.encode()
                )
            atomic_bytes(config_path, yaml.safe_dump(updated, sort_keys=False).encode())
        print(
            "Config applied."
            if args.apply
            else "Plan only; add --apply to write config."
        )
        print(
            "Create once only; jobs start paused. Run each by ID, inspect delivery, then resume:"
        )
        for command in commands:
            print(shlex.join(command))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, yaml.YAMLError):
        parser.exit(
            1, "Chief configuration failed; inspect local inputs (values withheld).\n"
        )


if __name__ == "__main__":
    main()
