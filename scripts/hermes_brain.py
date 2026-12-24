#!/usr/bin/env python3
"""Reconcile the private Brain recall boundary; never print credential material."""

from __future__ import annotations

import argparse
import copy
import fnmatch
import http.client
import ipaddress
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

import yaml

SERVER = {
    "url": "http://brain:8771/mcp",
    "headers": {"Authorization": "Bearer ${BRAIN_MCP_TOKEN}"},
    "enabled": False,
    "trust": "full",
    "lazy": True,
    "connect_timeout": 5,
    "timeout": 15,
    "tools": {"include": ["brain_search", "brain_read_page", "brain_list_skills"]},
}
COMMAND = {
    "enabled": True,
    "command": "cat /opt/data/secrets/brain_mcp.env 2>/dev/null || true",
    "helper_timeout_seconds": 3,
}
ENV_KEYS = {
    "GROWTH_BRAIN_ENABLED",
    "GROWTH_BRAIN_OWNER_ID",
    "TELEGRAM_ALLOWED_USERS",
    "TELEGRAM_GROUP_ALLOWED_USERS",
    "TELEGRAM_GROUP_ALLOWED_CHATS",
    "GROWTH_BRAIN_MCP_BIND",
    "GROWTH_BRAIN_MCP_PORT",
    "HERMES_DASHBOARD_BIND",
}


MAX_ACCESS_BYTES = 1_000_000
PAIRING_PATHS = (
    "platforms/pairing/telegram-approved.json",
    "pairing/telegram-approved.json",
)


def access_text(home, relative):
    """Read optional authorization state without following links, with bounded IO."""
    fd = None
    try:
        fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        parts = Path(relative).parts
        for part in parts[:-1]:
            child = os.open(
                part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
            )
            os.close(fd)
            fd = child
        leaf = os.open(
            parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd
        )
        with os.fdopen(leaf, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ACCESS_BYTES:
                raise ValueError("unsafe_access_state")
            content = stream.read(MAX_ACCESS_BYTES + 1)
            if len(content) > MAX_ACCESS_BYTES:
                raise ValueError("unsafe_access_state")
        return content.decode("utf-8-sig")
    except FileNotFoundError:
        return None
    finally:
        if fd is not None:
            os.close(fd)


def parse_env(text):
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, value = line.partition("=")
        if sep and key.strip() in ENV_KEYS:
            value = value.strip()
            if value.startswith(('"', "'")):
                match = re.fullmatch(r"""(["'])([^"'\\]*)\1(?:\s*#.*)?""", value)
                if match is None:
                    raise ValueError("unsupported_access_environment")
                value = match[2]
            else:
                value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
            values[key.strip()] = value
    return values


def env_values(path):
    text = access_text(path.parent, path.name)
    if text is None:
        raise FileNotFoundError("missing_environment")
    return parse_env(text)


def exposure_reason(env, home):
    owner = env.get("GROWTH_BRAIN_OWNER_ID", "")
    users = [
        s.strip() for s in env.get("TELEGRAM_ALLOWED_USERS", "").split(",") if s.strip()
    ]
    if not re.fullmatch(r"[1-9][0-9]*", owner) or users != [owner]:
        return "Brain recall disabled: Telegram must allow only the Brain owner"
    try:
        local = parse_env(access_text(home, ".env") or "")
        local_users = [
            uid.strip()
            for uid in local.get("TELEGRAM_ALLOWED_USERS", "").split(",")
            if uid.strip()
        ]
        if any(uid != owner for uid in local_users):
            return "Brain recall disabled: persisted Telegram allowlist permits another user"
        for policy in [env, local]:
            if (
                policy.get("TELEGRAM_GROUP_ALLOWED_USERS", "").strip()
                or policy.get("TELEGRAM_GROUP_ALLOWED_CHATS", "").strip()
            ):
                return "Brain recall disabled: group allowlists must be empty"
        for relative in PAIRING_PATHS:
            text = access_text(home, relative)
            if text is None:
                continue
            approved = json.loads(text)
            if not isinstance(approved, dict) or any(
                not isinstance(info, dict) for info in approved.values()
            ):
                raise ValueError("invalid_access_state")
            if any(uid != owner for uid in approved):
                return "Brain recall disabled: Telegram pairing permits another user"
    except (OSError, ValueError, RecursionError):
        return "Brain recall disabled: Telegram access state is unreadable or unsafe"
    return None


def dashboard_warning(env):
    bind = env.get("HERMES_DASHBOARD_BIND") or "127.0.0.1"
    try:
        loopback = (
            bind == "localhost" or ipaddress.ip_address(bind.strip("[]")).is_loopback
        )
    except ValueError:
        loopback = False
    if not loopback:
        print(
            "WARN HERMES_DASHBOARD_BIND is not loopback; authenticated dashboard sessions can reveal credentials",
            file=sys.stderr,
        )


def sync(home, env):
    dashboard_warning(env)
    path = home / "config.yaml"
    if home.is_symlink() or path.is_symlink():
        raise ValueError("unsafe_config")
    config = yaml.safe_load(path.read_text()) or {}
    enabled = env.get("GROWTH_BRAIN_ENABLED") == "true"
    reason = exposure_reason(env, home) if enabled else None
    server = copy.deepcopy(SERVER)
    server["enabled"] = enabled and reason is None
    if enabled:
        config.setdefault("platforms", {}).setdefault("telegram", {}).setdefault(
            "extra", {}
        )["unauthorized_dm_behavior"] = "ignore"
    config.setdefault("mcp_servers", {})["brain"] = server
    config.setdefault("secrets", {})["command"] = copy.deepcopy(COMMAND)
    passthrough = config.get("terminal", {}).get("env_passthrough", [])
    if not isinstance(passthrough, list) or any(
        fnmatch.fnmatchcase("BRAIN_MCP_TOKEN", pattern) for pattern in passthrough
    ):
        server["enabled"] = False
        reason = "Brain recall disabled: remove credential passthrough from terminal configuration"
    fd, temporary = tempfile.mkstemp(prefix=".brain-", dir=home)
    try:
        with os.fdopen(fd, "w") as stream:
            os.fchmod(stream.fileno(), stat.S_IMODE(path.stat().st_mode))
            yaml.safe_dump(config, stream, sort_keys=False, allow_unicode=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    if reason:
        print("WARN " + reason, file=sys.stderr)
    if enabled and not (home / "secrets/brain_mcp.env").is_file():
        print(
            "WARN Brain MCP credential missing; run ./deploy.sh hermes brain-token --client hermes (also required after restore)",
            file=sys.stderr,
        )


def secret(home):
    dfd = os.open(home / "secrets", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if stat.S_IMODE(os.fstat(dfd).st_mode) != 0o700:
            raise ValueError("unsafe_secret")
        fd = os.open(
            "brain_mcp.env", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd
        )
        with os.fdopen(fd, "r") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_size > 256
            ):
                raise ValueError("unsafe_secret")
            value = stream.read(257)
    finally:
        os.close(dfd)
    match = re.fullmatch(r"BRAIN_MCP_TOKEN=([A-Za-z0-9_-]{43})\n?", value)
    if not match:
        raise ValueError("invalid_secret")
    return match[1]


def doctor(home, env):
    dashboard_warning(env)
    if env.get("GROWTH_BRAIN_ENABLED") != "true":
        return
    reason = exposure_reason(env, home)
    if reason:
        print("BRAINEXPOSE|telegram|access")
        print("WARN " + reason, file=sys.stderr)
        return
    bind = env.get("GROWTH_BRAIN_MCP_BIND", "") or "127.0.0.1"
    if bind not in {"127.0.0.1", "::1", "[::1]", "localhost"}:
        print(
            "WARN Brain MCP bind is not loopback; use a trusted TLS proxy/firewall",
            file=sys.stderr,
        )
    try:
        config = yaml.safe_load((home / "config.yaml").read_text())
        if not config.get("mcp_servers", {}).get("brain", {}).get("enabled"):
            print(
                "WARN Brain MCP recall is disabled by the deploy gate", file=sys.stderr
            )
            return
        token = secret(home)
        connection = http.client.HTTPConnection(
            "127.0.0.1", int(env.get("GROWTH_BRAIN_MCP_PORT") or 8771), timeout=2
        )
        try:
            connection.request(
                "POST",
                "/mcp",
                '{"jsonrpc":"2.0","id":1,"method":"ping"}',
                {
                    "Host": "brain:8771",
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                },
            )
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError("unavailable")
        finally:
            connection.close()
    except (
        OSError,
        ValueError,
        http.client.HTTPException,
        yaml.YAMLError,
        AttributeError,
    ):
        print(
            "WARN Brain MCP unavailable; check service and re-provision the Hermes credential after restore/revoke",
            file=sys.stderr,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["sync", "doctor"])
    parser.add_argument("--home", type=Path, default=Path("data/hermes"))
    parser.add_argument("--env", type=Path, default=Path(".env"))
    args = parser.parse_args()
    try:
        env = env_values(args.env)
        if args.action == "sync":
            sync(args.home, env)
        else:
            doctor(args.home, env)
    except (OSError, ValueError, yaml.YAMLError, TypeError, AttributeError):
        print("Brain configuration unavailable or unsafe", file=sys.stderr)
        if args.action == "doctor":
            print("BRAINEXPOSE|telegram|access")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
