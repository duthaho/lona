"""Private, independently revocable MCP credentials; never log token material."""

from __future__ import annotations

import argparse
import hashlib
import logging
import os
import re
import secrets
import stat
from pathlib import Path

CLIENT = re.compile(r"[a-z][a-z0-9-]{0,31}\Z")
MAX_CLIENTS = 32
LOG = logging.getLogger(__name__)


def validate_client(client):
    if not CLIENT.fullmatch(client) or client == "default":
        raise ValueError("invalid_client")
    return client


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


def private_dir(directory, *, create=False):
    if create:
        directory.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    if stat.S_IMODE(os.fstat(fd).st_mode) != 0o700:
        os.close(fd)
        raise ValueError("unsafe_token_permissions")
    return fd


def atomic_write(dfd, name, content, *, uid=None, gid=None):
    try:
        info = os.stat(name, dir_fd=dfd, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("unsafe_token_path")
    except FileNotFoundError:
        pass
    temporary = ".token-" + secrets.token_hex(16)
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=dfd)
        with os.fdopen(fd, "w") as stream:
            if uid is not None:
                os.fchown(stream.fileno(), uid, gid)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, name, src_dir_fd=dfd, dst_dir_fd=dfd)
        os.fsync(dfd)
    finally:
        try:
            os.unlink(temporary, dir_fd=dfd)
        except FileNotFoundError:
            pass


def _store_digest(root, token, client=None):
    if client is not None:
        validate_client(client)  # Before building any path.
    directory = secret_directory(root)
    if client is not None:
        directory /= "mcp_tokens"
    dfd = private_dir(directory, create=True)
    try:
        name = f"{client}.sha256" if client else "mcp_token.sha256"
        if (
            client
            and name not in os.listdir(dfd)
            and len(client_files(dfd)) >= MAX_CLIENTS
        ):
            raise ValueError("too_many_clients")
        atomic_write(dfd, name, hashlib.sha256(token.encode()).hexdigest() + "\n")
    finally:
        os.close(dfd)


def generate(root, client=None):
    token = secrets.token_urlsafe(32)
    _store_digest(root, token, client)
    return token


def read_digest(dfd, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
    with os.fdopen(fd, "r", encoding="ascii") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_mode & 0o077
            or info.st_size not in {64, 65}
        ):
            raise ValueError("unsafe_token_permissions")
        digest = stream.read(66).strip()
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("invalid_mcp_token_hash")
    return bytes.fromhex(digest)


def load_digest(root):
    # Legacy API, including its error behavior, remains available to older clients.
    dfd = os.open(Path(root) / "secrets", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        return read_digest(dfd, "mcp_token.sha256")
    finally:
        os.close(dfd)


def client_files(dfd):
    names = [
        n for n in os.listdir(dfd) if re.fullmatch(r"[a-z][a-z0-9-]{0,31}\.sha256", n)
    ]
    return sorted(n for n in names if n != "default.sha256")


def load_digests(root):
    """Reload every request. Unsafe state disables only the affected credential."""
    result = {}
    legacy_error = None
    try:
        result["default"] = load_digest(root)
    except (OSError, ValueError) as exc:
        legacy_error = exc
    try:
        secrets_fd = private_dir(Path(root) / "secrets")
        try:
            dfd = os.open(
                "mcp_tokens",
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=secrets_fd,
            )
        finally:
            os.close(secrets_fd)
        try:
            if stat.S_IMODE(os.fstat(dfd).st_mode) != 0o700:
                raise ValueError("unsafe_token_permissions")
            names = client_files(dfd)
            if len(names) > MAX_CLIENTS:
                raise ValueError("too_many_clients")
            for name in names:
                try:
                    result[name[:-7]] = read_digest(dfd, name)
                except (OSError, ValueError):
                    LOG.warning("Brain MCP unsafe token file: %s", name[:-7])
        finally:
            os.close(dfd)
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        LOG.warning("Brain MCP unsafe token directory")
    if legacy_error is not None and not isinstance(legacy_error, FileNotFoundError):
        LOG.warning("Brain MCP unsafe token file: default")
    if not result:
        raise legacy_error or ValueError("missing_mcp_token_hash")
    return result


def revoke(root, client):
    validate_client(client)
    sfd = private_dir(Path(root) / "secrets")
    try:
        dfd = os.open(
            "mcp_tokens", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=sfd
        )
    finally:
        os.close(sfd)
    try:
        if stat.S_IMODE(os.fstat(dfd).st_mode) != 0o700:
            raise ValueError("unsafe_token_permissions")
        os.unlink(client + ".sha256", dir_fd=dfd)
        os.fsync(dfd)
    finally:
        os.close(dfd)


def write_hermes_secret(home, token, uid, gid):
    directory = secret_directory(home)
    dfd = private_dir(directory)
    try:
        os.fchown(dfd, uid, gid)
        atomic_write(
            dfd, "brain_mcp.env", f"BRAIN_MCP_TOKEN={token}\n", uid=uid, gid=gid
        )
    finally:
        os.close(dfd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--client")
    group.add_argument("--revoke")
    group.add_argument("--list", action="store_true")
    parser.add_argument("--hermes-home", default="data/hermes")
    parser.add_argument("--uid", type=int, default=os.getuid())
    parser.add_argument("--gid", type=int, default=os.getgid())
    args = parser.parse_args()
    if args.client is not None or args.revoke is not None:
        try:
            validate_client(args.client if args.client is not None else args.revoke)
        except ValueError:
            parser.error("invalid or reserved client name")
    try:
        if args.list:
            for name in sorted(load_digests(args.root)):
                print(name)
        elif args.revoke:
            revoke(args.root, args.revoke)
            print("MCP client revoked")
        else:
            if args.client == "hermes":
                token = secrets.token_urlsafe(32)
                write_hermes_secret(args.hermes_home, token, args.uid, args.gid)
                _store_digest(args.root, token, args.client)
                print("Hermes MCP credential provisioned")
            else:
                print(generate(args.root, args.client))
    except (OSError, ValueError):
        parser.exit(1, "Cannot manage MCP token: unavailable or unsafe storage\n")


if __name__ == "__main__":
    main()
