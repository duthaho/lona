"""Run inside the pinned image against disposable state; no network or model calls."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, "/repo/scripts")
sys.path.insert(0, "/repo/tests")
import hermes_chief as setup
import test_hermes_chief as tests
import yaml

root = Path(os.environ["HERMES_HOME"])
root.mkdir(parents=True, exist_ok=True)
threads = tests.THREADS
config = setup.configure(
    yaml.safe_load(Path("/repo/config/hermes/config.yaml").read_text()), "123", threads
)
(root / "config.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
shutil.copytree("/repo/config/hermes/bundled-skills", root / "skills")
(root / "scripts").mkdir()
for mode in ("dev", "releases"):
    # Harmless fixture pre-run script; real GitHub collection has separate unit tests.
    (root / "scripts" / f"chief-{mode}.py").write_text("print('fixture input')\n")

subprocess.run(
    ["hermes", "config", "check"], check=True, capture_output=True, timeout=90
)
print("hermes config check: passed")
from cron.jobs import create_job, load_jobs

for command in setup.cron_commands(
    "123", threads, "Asia/Ho_Chi_Minh", "https://brain.example/reviews/"
):

    def option(flag, args=command):
        return args[args.index(flag) + 1] if flag in args else None

    create_job(
        prompt=command[6],
        schedule=command[5],
        name=option("--name"),
        deliver=option("--deliver"),
        skill=option("--skill"),
        timezone=option("--timezone"),
        script=option("--script"),
        no_agent="--no-agent" in command,
        paused=True,
    )

from approval.tool_policy import evaluate_tool_policy, tool_policy_block
from cron.scheduler import _is_cron_silence_response
from cron.scheduler_delivery import _resolve_single_delivery_target

jobs = load_jobs()
assert len(jobs) == 5, jobs
for job, (mode, _, topic, _) in zip(jobs, setup.JOBS):
    assert job["name"] == f"chief-{mode}", job
    target = _resolve_single_delivery_target(job, job["deliver"])
    assert target is not None, job
    assert target["platform"] == "telegram", target
    assert str(target["chat_id"]) == "123", target
    assert str(target["thread_id"]) == str(threads[topic]), target
    assert job["skills"] == ["chief-of-staff"], job
    print(
        f"{job['name']}: native job and delivery resolver -> {topic}/{threads[topic]}"
    )

from plugins.platforms.telegram.adapter import TelegramAdapter

adapter = TelegramAdapter.__new__(TelegramAdapter)
adapter._dm_topics_config = config["platforms"]["telegram"]["extra"]["dm_topics"]
adapter._dm_topics = {f"123:{name}": tid for name, tid in threads.items()}
message = SimpleNamespace(chat=SimpleNamespace(id=123))
for topic, tid in threads.items():
    name, skill = adapter._resolve_topic_binding(message, "dm", str(tid))
    assert (name, skill) == (topic, setup.TOPICS[topic]), (name, skill)
print("native Telegram topic binding: all four skills passed")

with patch(
    "approval.tool_policy.approval_context._get_approval_config",
    return_value=config["approvals"],
):
    for tool in (
        "send_message",
        "mcp__gmail__send_email",
        "git_push",
        "terminal",
        "execute_code",
        "mcp__github__create_issue",
        "write_file",
        "patch",
        "skill_manage",
    ):
        verb, _, _ = evaluate_tool_policy(tool, {})
        assert verb == "ask", (tool, verb)
        print(f"{tool}: native policy -> ask")
        if tool in {"write_file", "patch", "skill_manage"}:
            error = tool_policy_block(tool, {})
            assert error and "BLOCKED" in error, error
            print(f"{tool}: native gate blocks mutation without human approval")

    # Blog's read access stays usable without a mutation approval.
    assert evaluate_tool_policy("read_file", {})[0] is None

from tools.builtin.files.tool import _write_precheck_error

for relative in (
    "skills/chief-of-staff/scripts/chief.py",
    "scripts/chief-dev.py",
    "scripts/chief-releases.py",
):
    path = root / relative
    before = path.read_bytes()
    error = _write_precheck_error([str(path)], [str(path)], "default", False)
    assert error and "BLOCKED" in error and "protected agent-instruction" in error, (
        error
    )
    assert path.read_bytes() == before
    print(f"{relative}: native file guard blocks unapproved modification")

ideas = str(root / "chief-of-staff/ideas.jsonl")
error = _write_precheck_error([ideas], [ideas], "default", False)
assert error is None, error
print(
    "ideas.jsonl: ordinary data path, write_file still requires approval; read_file remains usable"
)

state = root / "chief-of-staff" / "releases.json"
release = [
    {"id": 1, "tag_name": "v1", "html_url": "https://github.com/example/releases/1"}
]
tests.chief.release_report(state, lambda _: release)
unchanged = tests.chief.release_report(state, lambda _: release)
assert _is_cron_silence_response(unchanged)
assert not _is_cron_silence_response("New release: v2")
print("unchanged release: native cron silence filter suppresses delivery")
print(
    "Offline contracts passed; live model, Telegram delivery and audio transcription NOT exercised."
)
