"""The only outbound transport in the broker, including OAuth lifecycle calls."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

SCOPES = frozenset(
    "https://www.googleapis.com/auth/" + name
    for name in ("gmail.readonly", "gmail.compose", "calendar.events.readonly")
)
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CALENDAR = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
OAUTH = "https://oauth2.googleapis.com"
ID = r"[A-Za-z0-9_-]{1,256}"
# Keys are host, case-sensitive method, canonical path regex, query names.
RULES = (
    (
        "gmail.googleapis.com",
        "GET",
        r"/gmail/v1/users/me/messages",
        {"q", "maxResults"},
    ),
    ("gmail.googleapis.com", "GET", rf"/gmail/v1/users/me/messages/{ID}", {"format"}),
    ("gmail.googleapis.com", "GET", rf"/gmail/v1/users/me/threads/{ID}", {"format"}),
    ("gmail.googleapis.com", "POST", r"/gmail/v1/users/me/drafts", set()),
    ("gmail.googleapis.com", "GET", r"/gmail/v1/users/me/profile", set()),
    (
        "www.googleapis.com",
        "GET",
        r"/calendar/v3/calendars/primary/events",
        {"timeMin", "timeMax", "singleEvents", "maxResults", "orderBy"},
    ),
    (
        "www.googleapis.com",
        "GET",
        rf"/calendar/v3/calendars/primary/events/{ID}",
        set(),
    ),
    ("oauth2.googleapis.com", "POST", r"/token", set()),
    ("oauth2.googleapis.com", "POST", r"/tokeninfo", set()),
    ("oauth2.googleapis.com", "POST", r"/revoke", set()),
)


class BrokerError(Exception):
    """Only fixed error codes may cross the MCP/log boundary."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_request(method: str, url: str, headers: dict) -> None:
    """Reject noncanonical encodings as well as paths outside the exact allowlist.

    Rejecting all path escapes, dot segments and doubled slashes is stricter than
    normalizing them, and leaves no alternate spelling that a proxy can reinterpret.
    """
    u = urlsplit(url)
    if (
        u.scheme != "https"
        or u.username
        or u.password
        or u.port is not None
        or u.fragment
        or u.netloc != u.hostname
        or "%" in u.path
        or "//" in u.path
        or any(p in {".", ".."} for p in u.path.split("/"))
    ):
        raise BrokerError("request_denied")
    if set(headers) - {"Authorization", "Content-Type", "Accept"}:
        raise BrokerError("request_denied")
    query = parse_qsl(u.query, keep_blank_values=True, strict_parsing=True)
    if len(dict(query)) != len(query):
        raise BrokerError("request_denied")
    for host, verb, pattern, keys in RULES:
        if host == u.hostname and verb == method and re.fullmatch(pattern, u.path):
            if not {key for key, _ in query} <= keys:
                break
            values = dict(query)
            if "format" in values and values["format"] not in {"full", "metadata"}:
                break
            return
    raise BrokerError("request_denied")


def transport(method: str, url: str, headers: dict, body: bytes | None) -> dict:
    # No environment proxy or redirects can move an authenticated call to a new host.
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(
            Request(url, data=body, headers=headers, method=method), timeout=15
        ) as r:
            raw = r.read(4_000_001)
            if len(raw) > 4_000_000:
                raise BrokerError("google_response_too_large")
            result = json.loads(raw or b"{}")
            if not isinstance(result, dict):
                raise BrokerError("google_unavailable")
            return result
    except HTTPError as error:
        # Only the fixed OAuth error enum crosses this boundary, never its body.
        try:
            if url == OAUTH + "/token" and error.code == 400:
                try:
                    detail = json.loads(error.read(16_384))
                except (ValueError, OSError):
                    detail = None
                if isinstance(detail, dict) and detail.get("error") == "invalid_grant":
                    raise BrokerError("rerun_mail_auth") from None
        finally:
            error.close()
        raise BrokerError("google_unavailable") from None
    except (URLError, ValueError, TimeoutError, OSError):
        # Never propagate Google bodies, URLs, headers or exception reprs.
        raise BrokerError("google_unavailable") from None


class Google:
    def __init__(self, secret_file: Path, sender=transport, clock=time.time):
        self.secret_file, self.sender, self.clock = secret_file, sender, clock
        self.access_token = ""
        self.expires = 0
        self.ready = False

    def request(self, method, url, *, headers=None, form=None, payload=None):
        headers = dict(headers or {})
        validate_request(method, url, headers)
        body = None
        if form is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            body = urlencode(form).encode()
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode()
        try:
            return self.sender(method, url, headers, body)
        except BrokerError:
            raise
        except Exception:  # noqa: BLE001 - redact all failures at the secret boundary
            raise BrokerError("google_unavailable") from None

    def check_scopes(self, access_token):
        self.ready = False
        info = self.request(
            "POST", OAUTH + "/tokeninfo", form={"access_token": access_token}
        )
        if (
            not isinstance(info.get("scope"), str)
            or set(info["scope"].split()) != SCOPES
        ):
            raise BrokerError("broker_misconfigured")
        self.ready = True

    def refresh(self):
        self.ready = False
        try:
            # Removal/revoke takes effect even while an old access token is cached.
            config = json.loads(self.secret_file.read_text())
            if self.access_token and self.expires > self.clock() + 60:
                self.ready = True
                return
            data = self.request(
                "POST",
                OAUTH + "/token",
                form={
                    "client_id": config["client_id"],
                    "client_secret": config["client_secret"],
                    "refresh_token": config["refresh_token"],
                    "grant_type": "refresh_token",
                },
            )
            if data.get("error") == "invalid_grant":
                raise BrokerError("rerun_mail_auth")
            token = data["access_token"]
            self.check_scopes(token)
            self.access_token = token
            self.expires = self.clock() + min(int(data.get("expires_in", 300)), 3600)
        except BrokerError:
            raise
        except Exception:  # noqa: BLE001 - redact all failures at the secret boundary
            raise BrokerError("broker_misconfigured") from None

    def api(self, method, url, *, params=None, payload=None):
        if params:
            url += "?" + urlencode(params)
        # Validate before refresh: a forbidden call cannot even hit OAuth.
        validate_request(method, url, {})
        self.refresh()
        return self.request(
            method,
            url,
            headers={"Authorization": "Bearer " + self.access_token},
            payload=payload,
        )
