"""One-shot operator provisioning; never run by the gateway or model."""

import argparse
import hashlib
import os
import secrets
from pathlib import Path

from .__main__ import atomic


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["init", "token"])
    parser.add_argument("--broker-uid", type=int, required=True)
    parser.add_argument("--hermes-uid", type=int, required=True)
    parser.add_argument("--hermes-gid", type=int, required=True)
    args = parser.parse_args()
    if args.broker_uid <= 0 or args.broker_uid == args.hermes_uid:
        raise SystemExit("mailbroker UID must be non-root and different from Hermes")
    for path in (Path("/data"), Path("/data/secrets"), Path("/data/secrets/clients")):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.is_symlink():
            raise SystemExit("unsafe secret path")
        path.chmod(0o700)
        os.chown(path, args.broker_uid, args.broker_uid)
    if args.action == "token":
        home = Path("/mail-home")
        (home / "secrets").mkdir(mode=0o700, parents=True, exist_ok=True)
        if (home / "secrets").is_symlink():
            raise SystemExit("unsafe secret path")
        (home / "secrets").chmod(0o700)
        token = secrets.token_urlsafe(48)
        digest = Path("/data/secrets/clients/hermes-mail.sha256")
        plain = home / "secrets/mailbroker.env"
        # Store both sides without ever printing plaintext to a pipe or log.
        atomic(digest, hashlib.sha256(token.encode()).hexdigest() + "\n")
        atomic(plain, "MAILBROKER_TOKEN=" + token + "\n")
        os.chown(digest, args.broker_uid, args.broker_uid)
        for path in (home / "secrets", plain):
            os.chown(path, args.hermes_uid, args.hermes_gid)
        print("Broker client token rotated.")


if __name__ == "__main__":
    main()
