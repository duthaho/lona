"""Operator-only OAuth, export and service lifecycle. Never prints secrets."""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import io
import json
import os
import secrets
import sqlite3
import sys
import tarfile
import tempfile
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from .broker import Broker
from .google import GMAIL, OAUTH, SCOPES, BrokerError, Google
from .server import server


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(value)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def oauth_start(config):
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    redirect = "http://127.0.0.1:8743/"
    params = {
        "client_id": config["client_id"],
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": " ".join(sorted(SCOPES)),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()
        )
        .decode()
        .rstrip("="),
    }
    return (
        "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params),
        state,
        verifier,
        redirect,
    )


def oauth_finish(google, config, pasted, state, verifier, redirect):
    u, expected = urlsplit(pasted), urlsplit(redirect)
    args = parse_qs(u.query)
    if (
        (u.scheme, u.netloc, u.path)
        != (expected.scheme, expected.netloc, expected.path)
        or u.fragment
        or set(args) - {"state", "code", "scope", "authuser", "prompt"}
        or args.get("state") != [state]
        or len(args.get("code", [])) != 1
    ):
        raise BrokerError("oauth_state_mismatch")
    data = google.request(
        "POST",
        OAUTH + "/token",
        form={
            "client_id": config["client_id"],
            "client_secret": config["client_secret"],
            "code": args["code"][0],
            "code_verifier": verifier,
            "redirect_uri": redirect,
            "grant_type": "authorization_code",
        },
    )
    google.check_scopes(data["access_token"])
    saved = {k: config[k] for k in ("client_id", "client_secret")}
    saved["refresh_token"] = data["refresh_token"]
    return saved, data["access_token"]


def export(root):
    # Called with dc exec: only nonsecret state crosses the UID boundary.
    with tempfile.TemporaryDirectory() as scratch:
        snapshot = Path(scratch) / "state.db"
        with (
            closing(sqlite3.connect(root / "state.db")) as db,
            closing(sqlite3.connect(snapshot)) as out,
        ):
            db.backup(out)
        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as archive:
            for name, path in [
                ("state.db", snapshot),
                ("audit.log", root / "audit.log"),
            ]:
                if path.exists():
                    data = path.read_bytes()
                    info = tarfile.TarInfo("data/mailbroker/" + name)
                    info.size, info.mode = len(data), 0o600
                    archive.addfile(info, io.BytesIO(data))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=Path("/data"))
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("serve")
    sub.add_parser("export")
    sub.add_parser("revoke")
    auth = sub.add_parser("auth")
    auth.add_argument("--client-file", type=Path, required=True)
    args = parser.parse_args()
    root = args.data_dir
    google = Google(root / "secrets/google_oauth.json")
    try:
        if args.action == "export":
            export(root)
        elif args.action == "auth":
            config = json.loads(args.client_file.read_text())["installed"]
            url, state, verifier, redirect = oauth_start(config)
            print(url, flush=True)
            if not sys.stdin.isatty():
                raise BrokerError("interactive_terminal_required")
            pasted = getpass.getpass("Paste the redirect URL (hidden): ")
            saved, access = oauth_finish(
                google, config, pasted, state, verifier, redirect
            )
            identity = google.request(
                "GET", GMAIL + "/profile", headers={"Authorization": "Bearer " + access}
            )
            atomic(google.secret_file, json.dumps(saved))
            print("authorized as " + identity["emailAddress"] + ", scopes OK")
            print("Delete the downloaded OAuth client JSON from the server.")
        elif args.action == "revoke":
            try:
                config = json.loads(google.secret_file.read_text())
                google.request(
                    "POST", OAUTH + "/revoke", form={"token": config["refresh_token"]}
                )
            finally:
                # A failed remote revoke must never leave a locally usable grant.
                try:
                    google.secret_file.unlink(missing_ok=True)
                finally:
                    (root / "secrets/clients/hermes-mail.sha256").unlink(
                        missing_ok=True
                    )
            print("Google grant revoked.")
        else:
            broker = Broker(root, google)
            # Keep the service reachable but fail closed if operator setup is missing.
            try:
                google.refresh()
                google.api("GET", GMAIL + "/profile")
            except BrokerError:
                print("mail unavailable; run mail-auth", file=sys.stderr)
            with server(broker) as http:
                http.serve_forever()
    except Exception:  # noqa: BLE001 - redact all failures at the secret boundary
        if args.action == "revoke":
            print(
                "Revoke failed; local credential cleanup attempted. Remove the app manually in Google Account > Security > Third-party access, or delete the OAuth client. Verify local credentials are removed.",
                file=sys.stderr,
            )
        else:
            print(
                "mail operation failed; check setup or rerun mail-auth (no secrets logged)",
                file=sys.stderr,
            )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
