#!/usr/bin/env python3
"""Migrate existing Hermes configs to Lona's v1.1 safety baseline.

Validate every file before writing any. The updater snapshots the home first;
this command never prints config values (which may contain credentials).
"""

import argparse
import copy
import sys
from pathlib import Path

import yaml
from hermes_team import atomic_bytes


def migrate(config, baseline):
    if not isinstance(config, dict):
        raise TypeError("config must be a mapping")
    result = copy.deepcopy(config)
    if not isinstance(result.get("command_allowlist", []), list):
        raise TypeError("command_allowlist must be a list")
    legacy = result.pop("fallback_model", None)
    if legacy and "fallback_providers" not in result:
        result["fallback_providers"] = legacy if isinstance(legacy, list) else [legacy]
    result["command_allowlist"] = [
        rule
        for rule in result.get("command_allowlist", [])
        if rule not in {"delete in root path", "script execution via heredoc"}
    ]
    approvals = result.setdefault("approvals", {})
    if not isinstance(approvals, dict) or not isinstance(
        approvals.get("deny", []), list
    ):
        raise TypeError("approvals must contain a deny list")
    if approvals.get("mode") != "manual":
        approvals["mode"] = "smart"
    for key in ("cron_mode", "single_query_mode", "unattended_mode"):
        approvals[key] = "deny"
    approvals["deny"] = list(
        dict.fromkeys(
            [
                *approvals.get("deny", []),
                *baseline["approvals"]["deny"],
            ]
        )
    )
    rules = approvals.setdefault("tools", {})
    if not isinstance(rules, dict):
        raise TypeError("approvals.tools must be a mapping")
    for rule, verdict in baseline["approvals"]["tools"].items():
        if rules.get(rule) != "deny":
            rules[rule] = verdict
    for section in ("display", "cron", "lsp"):
        result.setdefault(section, {}).update(baseline[section])
    result.setdefault("tools", {}).setdefault("tool_search", "auto")
    # Only trim Lona's exact former default; preserve operator-selected sets.
    platform = result.get("platform_toolsets", {})
    if platform.get("telegram") == [
        "web",
        "vision",
        "file",
        "terminal",
        "skills",
        "memory",
        "session_search",
        "todo",
        "cronjob",
        "clarify",
        "connections",
        "kanban",
    ]:
        platform["telegram"] = [
            tool for tool in platform["telegram"] if tool not in {"todo", "connections"}
        ]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path("data/hermes"))
    parser.add_argument(
        "--baseline", type=Path, default=Path("config/hermes/baseline.yaml")
    )
    parser.add_argument(
        "--check", action="store_true", help="Plan only; do not write files"
    )
    args = parser.parse_args()
    baseline = yaml.safe_load(args.baseline.read_text())
    paths = [
        args.home / "config.yaml",
        *sorted((args.home / "profiles").glob("*/config.yaml")),
    ]
    planned = []
    for path in paths:
        if not path.exists():
            continue
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("refusing symlinked config")
        current = yaml.safe_load(path.read_text())
        updated = migrate(current, baseline)
        if current != updated:
            planned.append((path, yaml.safe_dump(updated, sort_keys=False).encode()))
    for path, content in planned:
        if not args.check:
            atomic_bytes(path, content)
    print(
        f"Hermes baseline: {len(planned)} config(s) {'would change' if args.check else 'migrated'}"
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError) as error:
        # YAML parser errors can embed credential-bearing lines.
        print(
            f"Hermes baseline failed ({type(error).__name__}); no config values logged.",
            file=sys.stderr,
        )
        sys.exit(1)
