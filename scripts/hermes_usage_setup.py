#!/usr/bin/env python3
"""Plan/install a content-free daily sampler and weekly Hermes Telegram digest."""

import argparse
import copy
import re
import shlex
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from hermes_team import atomic_bytes
from hermes_usage import safe_path


def configure(config):
    result = copy.deepcopy(config)
    security = result.setdefault("security", {})
    patterns = security.get("protected_instruction_extra_patterns", [])
    if not isinstance(patterns, list) or any(not isinstance(p, str) for p in patterns):
        raise ValueError("invalid protected patterns")
    security["protected_instruction_files"] = True
    security["protected_instruction_extra_patterns"] = list(
        dict.fromkeys([*patterns, "usage*.py"])
    )
    approvals = result.setdefault("approvals", {})
    if approvals.get("mode") != "manual":
        approvals["mode"] = "smart"
    for mode in ("cron_mode", "unattended_mode", "single_query_mode"):
        approvals[mode] = "deny"
    tools = approvals.setdefault("tools", {})
    for tool in ("terminal", "execute_code", "write_file", "patch", "skill_manage"):
        if tools.get(tool) != "deny":
            tools[tool] = "ask"
    return result


def cron_commands(chat, ops, timezone):
    if not re.fullmatch(r"[1-9][0-9]*", chat) or type(ops) is not int or ops <= 0:
        raise ValueError("positive owner DM and Ops thread IDs required")
    ZoneInfo(timezone)
    commands = []
    for name, schedule in (("snapshot", "0 0 * * *"), ("report", "10 0 * * 0")):
        commands.append(
            [
                "./deploy.sh",
                "hermes",
                "cli",
                "cron",
                "create",
                schedule,
                "--name",
                f"usage-{name}",
                "--timezone",
                timezone,
                "--script",
                f"usage-{name}.py",
                "--no-agent",
                "--no-wrap-response",
                "--deliver",
                f"telegram:{chat}:{ops}",
                "--paused",
            ]
        )
    return commands


def install(home, timezone, config):
    source = Path(__file__).with_name("hermes_usage.py").read_bytes()
    files = {"usage-digest.py": source}
    for mode in ("snapshot", "report"):
        files[f"usage-{mode}.py"] = (
            "import os, runpy, sys\nfrom pathlib import Path\n"
            "root = Path(os.environ.get('HERMES_HOME', '/opt/data'))\n"
            f"sys.argv = ['usage-digest.py', {mode!r}, '--timezone', {timezone!r}]\n"
            "runpy.run_path(str(root / 'scripts/usage-digest.py'), run_name='__main__')\n"
        ).encode()
    # Preflight all destinations before writing. Never replace operator-edited code.
    safe_path(home / "config.yaml")
    for name, body in files.items():
        target = safe_path(home / "scripts" / name)
        if target.exists() and target.read_bytes() != body:
            raise ValueError("installed script differs; back up and remove explicitly")
    for name, body in files.items():
        atomic_bytes(home / "scripts" / name, body)
    atomic_bytes(home / "config.yaml", yaml.safe_dump(config, sort_keys=False).encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path("data/hermes"))
    parser.add_argument("--chat", required=True)
    parser.add_argument("--ops", required=True, type=int)
    parser.add_argument("--timezone", default="Asia/Ho_Chi_Minh")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        commands = cron_commands(args.chat, args.ops, args.timezone)
        config_path = safe_path(args.home / "config.yaml")
        config = configure(yaml.safe_load(config_path.read_text()))
        if args.apply:
            install(args.home, args.timezone, config)
        print(
            "Installed scripts/config."
            if args.apply
            else "Plan only; add --apply to install scripts/config."
        )
        print("Create once, paused; test delivery by job ID before resuming:")
        for command in commands:
            print(shlex.join(command))
    except Exception:  # noqa: BLE001 -- YAML errors may contain secrets
        parser.exit(
            1,
            "Usage setup failed; inspect local inputs and existing scripts (values withheld).\n",
        )


if __name__ == "__main__":
    main()
