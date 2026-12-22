"""Explicit one-time token output; only a private SHA-256 digest is persisted."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import stat
import sys
from pathlib import Path


def secret_directory(root):
    root = Path(root)
    if root.is_symlink():
        raise ValueError("unsafe_token_path")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    directory = root / "secrets"
    if directory.is_symlink():
        raise ValueError("unsafe_token_path")
    directory.mkdir(exist_ok=True, mode=0o700)
    directory.chmod(0o700)
    return directory


def generate(root):
    directory = secret_directory(root)
    target = directory / "mcp_token.sha256"
    if target.is_symlink():
        raise ValueError("unsafe_token_path")
    token = secrets.token_urlsafe(32)
    temporary = directory / (".token-" + secrets.token_hex(16))
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as stream:
            stream.write(hashlib.sha256(token.encode()).hexdigest() + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return token


def load_digest(root):
    # Do not create directories on the serving path. Missing/malformed state fails closed.
    directory = Path(root) / "secrets"
    dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(
            "mcp_token.sha256", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd
        )
        with os.fdopen(fd, "r") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_mode & 0o077
                or info.st_size not in {64, 65}
            ):
                raise ValueError("unsafe_token_permissions")
            digest = stream.read(66).strip()
    finally:
        os.close(dfd)
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("invalid_mcp_token_hash")
    return bytes.fromhex(digest)


if __name__ == "__main__":
    try:
        print(generate(sys.argv[1]))
    except (OSError, ValueError):
        raise SystemExit(
            "Cannot create MCP token: unavailable or unsafe storage"
        ) from None
