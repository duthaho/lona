#!/usr/bin/env python3
"""Mail deployment guard and private, interactive bot setup (no secret output)."""

from __future__ import annotations

import argparse
import getpass
import grp
import os
import pwd
import re
import shutil
import stat
import sys
import tarfile
import tempfile
from pathlib import Path

import yaml
from hermes_brain import exposure_reason

KEYS = {
    "MAIL_ENABLED",
    "MAIL_TELEGRAM_OWNER_ID",
    "MAILBROKER_UID",
    "HERMES_UID",
    "HERMES_GID",
    "TELEGRAM_ALLOWED_USERS",
    "TELEGRAM_GROUP_ALLOWED_CHATS",
    "CHIEF_BRIEFING_TIME",
    "CHIEF_TIMEZONE",
}


def atomic_write(path, text):
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def env_values(path):
    values = {}
    if not path.exists():
        return values
    for line in path.read_text().splitlines():
        key, sep, val = line.partition("=")
        key = key.strip()
        if sep:
            values[key] = val.strip().strip("\"'")
    return values


def private(path, directory=False):
    if path.is_symlink() or not path.exists():
        raise ValueError(
            "missing or unsafe private mail path; rerun mail-setup/mail-token"
        )
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode != (0o700 if directory else 0o600):
        raise ValueError("incorrect private mail path permissions")


def main_boundary(root):
    paths = [
        root / "data/hermes/config.yaml",
        *root.glob("data/hermes/profiles/*/config.yaml"),
    ]
    for path in paths:
        if path.exists():
            doc = path.read_text()
            cfg = yaml.safe_load(doc) or {}
            if "mailbroker" in cfg.get("mcp_servers", {}) or "MAILBROKER_TOKEN" in doc:
                raise ValueError(
                    "mail credentials/server found in main Hermes config; remove before enabling mail"
                )


def validate_home(root, require_secrets=True):
    env = env_values(root / ".env")
    owner = env.get("MAIL_TELEGRAM_OWNER_ID", "")
    if not re.fullmatch(r"[1-9][0-9]{0,19}", owner):
        raise ValueError(
            "MAIL_TELEGRAM_OWNER_ID must be exactly one positive Telegram user id"
        )
    uid, broker_uid = (
        int(env.get("HERMES_UID") or os.getuid()),
        int(env.get("MAILBROKER_UID") or 10701),
    )
    if broker_uid <= 0 or uid == broker_uid:
        raise ValueError(
            "MAILBROKER_UID must be non-root and different from HERMES_UID"
        )
    if any(key in env for key in ("MAILBROKER_TOKEN", "MAIL_TELEGRAM_BOT_TOKEN")):
        raise ValueError("mail secrets must not be stored in root .env")
    main_boundary(root)
    home = root / "data/hermes-mail"
    config = yaml.safe_load((home / "config.yaml").read_text())
    expected = yaml.safe_load((root / "config/hermes-mail/config.yaml").read_text())
    if config != expected:
        raise ValueError(
            "mail runtime config drift; run mail-sync to restore reviewed config"
        )
    for directory in ("profiles", "skills", "plugins"):
        if (home / directory).exists() and any((home / directory).iterdir()):
            raise ValueError("mail runtime must have no profiles, skills or plugins")
    if require_secrets:
        private(home, True)
        private(home / ".env")
        private(home / "secrets", True)
        private(home / "secrets/mailbroker.env")
        local = env_values(home / ".env")
        if exposure_reason(
            {"GROWTH_BRAIN_OWNER_ID": owner, "TELEGRAM_ALLOWED_USERS": owner}, home
        ):
            raise ValueError("mail pairing/access state must authorize only the owner")
        if (
            local.get("TELEGRAM_ALLOWED_USERS") != owner
            or local.get("TELEGRAM_GROUP_ALLOWED_CHATS", "")
            or not re.fullmatch(
                r"[0-9]+:[A-Za-z0-9_-]+", local.get("TELEGRAM_BOT_TOKEN", "")
            )
            or set(local)
            - {
                "TELEGRAM_BOT_TOKEN",
                "MAIL_TELEGRAM_BOT_TOKEN",
                "TELEGRAM_ALLOWED_USERS",
                "TELEGRAM_GROUP_ALLOWED_CHATS",
            }
        ):
            raise ValueError(
                "mail bot must have exactly the owner and no group or extra environment"
            )
    return env


def sync(root):
    home = root / "data/hermes-mail"
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    home.chmod(0o700)
    for name in ("config.yaml", "SOUL.md"):
        if (home / name).is_symlink():
            raise ValueError("unsafe mail configuration path")
        shutil.copyfile(root / "config/hermes-mail" / name, home / name)
        (home / name).chmod(0o600)


def setup(root):
    if not sys.stdin.isatty():
        raise ValueError("mail-setup requires an interactive terminal")
    sync(root)
    token = getpass.getpass("Mail bot token (hidden): ").strip()
    owner = input("Your Telegram user id: ").strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not re.fullmatch(
        r"[1-9][0-9]{0,19}", owner
    ):
        raise ValueError("invalid bot token or owner id")
    home = root / "data/hermes-mail"
    atomic_write(
        home / ".env",
        "MAIL_TELEGRAM_BOT_TOKEN="
        + token
        + "\nTELEGRAM_BOT_TOKEN="
        + token
        + "\nTELEGRAM_ALLOWED_USERS="
        + owner
        + "\nTELEGRAM_GROUP_ALLOWED_CHATS=\n",
    )
    (home / ".env").chmod(0o600)
    path = root / ".env"
    lines = [
        line
        for line in path.read_text().splitlines()
        if not line.startswith("MAIL_TELEGRAM_OWNER_ID=")
    ]
    path.write_text("\n".join(lines) + "\nMAIL_TELEGRAM_OWNER_ID=" + owner + "\n")
    path.chmod(0o600)
    print("Mail bot configured. Run mail-token, then mail-cli auth login.")


def docker_members():
    try:
        group = grp.getgrnam("docker")
    except KeyError:
        return []
    return sorted(
        set(group.gr_mem)
        | {user.pw_name for user in pwd.getpwall() if user.pw_gid == group.gr_gid}
    )


def merge_backup(base, exported):
    # Replace atomically: exported entries come from the broker, never its secrets.
    with tempfile.NamedTemporaryFile(dir=base.parent, delete=False) as scratch:
        temp = Path(scratch.name)
    try:
        with tarfile.open(temp, "w:gz") as out:
            for source in (base, exported):
                with tarfile.open(source, "r:*") as archive:
                    for member in archive:
                        if source == exported and member.name not in {
                            "data/mailbroker/state.db",
                            "data/mailbroker/audit.log",
                        }:
                            raise ValueError("unexpected broker backup member")
                        stream = (
                            archive.extractfile(member) if member.isfile() else None
                        )
                        try:
                            out.addfile(member, stream)
                        finally:
                            if stream:
                                stream.close()
        temp.chmod(0o600)
        os.replace(temp, base)
    finally:
        temp.unlink(missing_ok=True)


def stage_restore(root, staging):
    live, dest = root / "data/hermes-mail", staging / "data/hermes-mail"
    for name in ("secrets", ".env", "auth.json"):
        target, current = dest / name, live / name
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink(missing_ok=True)
        if not current.exists() and not current.is_symlink():
            continue
        if current.is_symlink() or (
            current.is_dir() and any(p.is_symlink() for p in current.rglob("*"))
        ):
            raise ValueError("unsafe live mail secrets; rollback aborted")
        if current.is_dir():
            shutil.copytree(current, target, copy_function=shutil.copy2)
        else:
            shutil.copy2(current, target)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "sync",
            "setup",
            "check",
            "members",
            "merge-backup",
            "stage-restore",
            "boundary",
        ],
    )
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--staging", type=Path)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--exported", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "boundary":
            main_boundary(args.root)
        elif args.action == "members":
            print("Docker trusted members: " + ", ".join(docker_members()))
        elif args.action == "stage-restore":
            stage_restore(args.root, args.staging)
        elif args.action == "merge-backup":
            merge_backup(args.base, args.exported)
        elif args.action == "sync":
            sync(args.root)
        elif args.action == "setup":
            setup(args.root)
        else:
            validate_home(args.root)
            print("mail configuration OK")
    except (ValueError, OSError, TypeError, yaml.YAMLError):
        print(
            "mail setup/configuration invalid; check owner, UID, private files and reviewed config",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
