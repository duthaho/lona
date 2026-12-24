"""Pinned-runtime usage, config, cron and delivery-target contracts; no network."""

import os
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, "/repo/scripts")
import hermes_usage as usage
import hermes_usage_setup as setup
import yaml
from hermes_state import SessionDB

home = Path(os.environ["HERMES_HOME"])
home.mkdir(parents=True, exist_ok=True)
config = setup.configure(
    yaml.safe_load(Path("/repo/config/hermes/config.yaml").read_text())
)
setup.install(home, "UTC", config)
subprocess.run(
    ["hermes", "config", "check"], capture_output=True, check=True, timeout=60
)
print("hermes config check: passed")

db = SessionDB(home / "state.db")
db.create_session("fixture-session", "cli")
db.close()
now = datetime.now(UTC)
with sqlite3.connect(home / "state.db") as conn:
    conn.execute(
        "UPDATE sessions SET input_tokens=100, output_tokens=20, cache_read_tokens=3, cache_write_tokens=4, title='PRIVATE PROMPT'"
    )
usage.snapshot(home, now - timedelta(days=1), "UTC")
with sqlite3.connect(home / "state.db") as conn:
    conn.execute("UPDATE sessions SET input_tokens=150")
usage.snapshot(home, now, "UTC")
payload = usage.report(home, now, "UTC")
assert "50 tokens" in payload, payload
assert "PRIVATE PROMPT" not in payload and "fixture-session" not in payload
print("native state.db schema: read-only counter deltas and content exclusion passed")

from cron.jobs import create_job
from cron.scheduler import _is_cron_silence_response, _run_no_agent_job
from cron.scheduler_delivery import _resolve_single_delivery_target

for command in setup.cron_commands("123", 14, "UTC"):

    def option(flag, args=command):
        return args[args.index(flag) + 1]

    job = create_job(
        schedule=command[5],
        prompt="",
        name=option("--name"),
        deliver=option("--deliver"),
        timezone="UTC",
        script=option("--script"),
        no_agent=True,
        paused=True,
    )
    assert not job["enabled"] and job["state"] == "paused" and job["no_agent"], job
    target = _resolve_single_delivery_target(job, job["deliver"])
    assert (
        target["platform"] == "telegram"
        and str(target["chat_id"]) == "123"
        and str(target["thread_id"]) == "14"
    ), target

    def execute(*args, current_job=job, **kwargs):
        result = subprocess.run(
            [sys.executable, str(home / "scripts" / current_job["script"])],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return True, result.stdout

    with (
        patch("cron.scheduler.prepare_no_agent_delivery"),
        patch(
            "cron.scheduler._run_job_script_with_claim_heartbeat", side_effect=execute
        ),
    ):
        ok, _, output, error = _run_no_agent_job(job, job["id"], job["name"], None)
    assert ok and error is None, error
    if job["name"] == "usage-snapshot":
        assert _is_cron_silence_response(output), output
    else:
        assert "50 tokens" in output and "PRIVATE PROMPT" not in output
    print(
        f"{job['name']}: native no-agent runner, wrapper output and Telegram:123:14 resolver passed"
    )

from tools.builtin.files.tool import _write_precheck_error

for name in ("usage-digest.py", "usage-snapshot.py", "usage-report.py"):
    path = str(home / "scripts" / name)
    error = _write_precheck_error([path], [path], "default", False)
    assert error and "BLOCKED" in error, error
print("native file guard: all usage scripts protected")
print("Offline only: no production state, model calls, secrets or real Telegram sends.")
