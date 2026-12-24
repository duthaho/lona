"""Read-only cron audit, executed in pinned Hermes with a blank, ephemeral home."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import stat
from pathlib import Path

MAX_BYTES = 2_000_000


def read(path):
    # Reject links at every path component below the fixture home.
    if any(part.is_symlink() for part in [path, *path.parents]):
        raise ValueError("unsafe_input")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("unsafe_input")
        body = stream.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError("unsafe_input")
        return body.decode("utf-8-sig")


def audit(home):
    import yaml
    from cron.scheduler import _resolve_cron_enabled_toolsets
    from tools.toolsets import get_toolset, resolve_toolset

    config = yaml.safe_load(read(home / "config.yaml")) or {}
    path = home / "cron/jobs.json"
    if not path.exists() and not path.is_symlink():
        return []
    data = json.loads(read(path))
    jobs = data.get("jobs", []) if isinstance(data, dict) else data
    if isinstance(jobs, dict):
        jobs = [
            dict(job, id=job.get("id", key)) if isinstance(job, dict) else None
            for key, job in jobs.items()
        ]
    if not isinstance(jobs, list):
        raise TypeError("invalid_jobs")
    issues = []
    for job in jobs:
        job_id = job.get("id") if isinstance(job, dict) else None
        safe_id = (
            job_id
            if isinstance(job_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", job_id)
            else "invalid-id"
        )
        try:
            if safe_id == "invalid-id" or not isinstance(job, dict):
                raise ValueError("invalid_job")
            names = job.get("enabled_toolsets")
            if names is not None and (
                not isinstance(names, list)
                or any(not isinstance(n, str) for n in names)
            ):
                raise ValueError("invalid_toolsets")
            known = config.get("mcp_servers") or {}
            for name in names or []:
                if (
                    name != "no_mcp"
                    and name not in known
                    and not (name.startswith("mcp-") and name[4:] in known)
                    and get_toolset(name) is None
                ):
                    raise ValueError("unknown_toolset")
            resolved = _resolve_cron_enabled_toolsets(job, config)
            expanded = list(resolved)
            for name in resolved:
                expanded.extend(resolve_toolset(name))
            if any(
                n in {"brain", "mcp-brain"} or n.startswith(("brain_", "mcp_brain_"))
                for n in expanded
            ):
                issues.append(safe_id)
        except Exception:  # noqa: BLE001 -- privacy boundary: suppress resolver details
            issues.append(safe_id)
    return issues


def main():
    # Dependencies/resolver must never emit any job-controlled strings.
    issues = []
    with (
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        try:
            root = Path("/fixture")
            homes = [root]
            profiles = root / "profiles"
            if profiles.exists():
                if profiles.is_symlink():
                    raise ValueError("unsafe_profiles")
                homes += [p for p in sorted(profiles.iterdir()) if p.is_dir()]
            for home in homes:
                if not (home / "config.yaml").exists():
                    if home == root or (home / "cron/jobs.json").exists():
                        issues.append("unreadable")
                    continue
                try:
                    issues.extend(audit(home))
                except Exception:  # noqa: BLE001 -- privacy boundary: do not expose resolver/input errors
                    issues.append("unreadable")
        except Exception:  # noqa: BLE001 -- privacy boundary: do not expose resolver/input errors
            issues.append("unavailable")
    for job_id in sorted(set(issues)):
        print(f"BRAINCRON|{job_id}|cron")
    if not issues:
        print("OK|brain-cron|cron")


if __name__ == "__main__":
    main()
