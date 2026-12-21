"""GET-only GitHub reader with fixed host, no redirects and repo allowlisting."""

from __future__ import annotations

import json
import re
import time
import urllib.request
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from .security import BrainError


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def transport(path, params, token):
    request = urllib.request.Request(
        "https://api.github.com" + path + "?" + urlencode(params),
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "Lona-Growth-Brain",
            **({"Authorization": "Bearer " + token} if token else {}),
        },
        method="GET",
    )
    try:
        with urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect()
        ).open(request, timeout=10) as response:
            body = response.read(2_000_001)
            if len(body) > 2_000_000:
                raise BrainError("github_response_too_large")
            return json.loads(body)
    except Exception:  # noqa: BLE001 -- never expose token, URL or response body
        raise BrainError("github_unavailable") from None


class GitHub:
    def __init__(self, user, repos, token="", reader=transport):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", user):
            raise BrainError("invalid_github_user")
        if (
            not repos
            or len(repos) > 100
            or any(
                not re.fullmatch(
                    r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}", r
                )
                or r.rsplit("/", 1)[-1] in {".", ".."}
                for r in repos
            )
        ):
            raise BrainError("invalid_github_repos")
        self.user, self.repos, self.token, self.reader = (
            user,
            sorted(set(repos)),
            token,
            reader,
        )

    def get(self, path, params=None):
        params = params or {}
        pull = re.fullmatch(r"/repos/([^/]+/[^/]+)/pulls/([1-9][0-9]*)", path)
        if path == "/search/issues":
            if set(params) != {"q", "page", "per_page"}:
                raise BrainError("github_endpoint_forbidden")
        elif not pull or pull[1] not in self.repos or params:
            raise BrainError("github_endpoint_forbidden")
        return self.reader(path, params, self.token)

    def merged(self, since):
        found = []
        for repo in self.repos:
            page = 1
            while True:
                result = self.get(
                    "/search/issues",
                    {
                        "q": f"repo:{repo} is:pr is:merged author:{self.user} merged:>={since}",
                        "page": page,
                        "per_page": 100,
                    },
                )
                if (
                    not isinstance(result, dict)
                    or result.get("incomplete_results") is not False
                    or type(result.get("total_count")) is not int
                    or result["total_count"] > 1000
                    or not isinstance(result.get("items"), list)
                ):
                    raise BrainError("invalid_github_response")
                for item in result["items"]:
                    number = item.get("number") if isinstance(item, dict) else None
                    if type(number) is not int or number < 1:
                        raise BrainError("invalid_github_response")
                    pr = self.get(f"/repos/{repo}/pulls/{number}")
                    if not isinstance(pr, dict):
                        raise BrainError("invalid_github_response")
                    if (
                        pr.get("merged_at")
                        and pr.get("merged") is True
                        and pr.get("state") == "closed"
                        and pr.get("user", {}).get("login", "").casefold()
                        == self.user.casefold()
                        and pr.get("base", {})
                        .get("repo", {})
                        .get("full_name", "")
                        .casefold()
                        == repo.casefold()
                        and pr.get("html_url")
                        == f"https://github.com/{repo}/pull/{number}"
                    ):
                        try:
                            merged_at = datetime.fromisoformat(pr["merged_at"])
                            if merged_at.tzinfo is None:
                                raise ValueError
                            pr["merged_at"] = merged_at.astimezone(UTC).isoformat()
                        except (ValueError, TypeError):
                            raise BrainError("invalid_github_response") from None
                        found.append((repo, number, pr))
                if page * 100 >= result["total_count"]:
                    break
                if page >= 10 or not result["items"]:
                    raise BrainError("invalid_github_pagination")
                page += 1
        return found


class GitHubPoller:
    def __init__(self, skills, github, clock=time.time):
        self.skills, self.github, self.clock = skills, github, clock

    def tick(self):
        store, clock = self.skills.store, self.clock()
        with store.lock:
            if not self.skills.active():
                return
            last = store.db.execute(
                "SELECT value FROM settings WHERE key='github_poll_at'"
            ).fetchone()
            if last and clock - float(last[0]) < 6 * 3600:
                return
            retry = store.db.execute(
                "SELECT value FROM settings WHERE key='github_retry_at'"
            ).fetchone()
            if retry and clock < float(retry[0]):
                return
            # Rate-limit retries even when configuration or GitHub is unavailable.
            store.db.execute(
                "INSERT OR REPLACE INTO settings VALUES('github_retry_at',?)",
                (str(clock + 3600),),
            )
            since = datetime.fromtimestamp(
                float(last[0]) if last else clock - 86400, UTC
            ) - timedelta(days=1)
        proposals = self.github.merged(since.isoformat())
        with store.transaction():
            for repo, number, pr in proposals:
                if store.db.execute(
                    "SELECT 1 FROM evidence WHERE external_key=?",
                    (f"gh:{repo}#{number}",),
                ).fetchone():
                    continue
                # PR text is untrusted, redacted and used only for deterministic ranking.
                text = store.clean(
                    str(pr.get("title", ""))[:1000]
                    + " "
                    + str(pr.get("body", ""))[:24000]
                )
                for skill in self.skills.rank(text):
                    self.skills.propose(
                        skill,
                        pr["html_url"],
                        "github",
                        f"gh:{repo}#{number}",
                        occurred_at=pr["merged_at"],
                    )
            store.db.execute(
                "INSERT OR REPLACE INTO settings VALUES('github_poll_at',?)",
                (str(clock),),
            )
