#!/usr/bin/env python3
"""Read-only GitHub inputs and local blog capture. Never sends messages."""

import argparse
import json
import os
import tempfile
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPOS = ("lona", "duthaho.dev", "talentflow", "parley", "video-editor", "devenv")
RELEASES = (
    "NousResearch/hermes-agent",
    "openclaw/openclaw",
    "multica-ai/multica",
    "anthropics/claude-code",
)


def home():
    return Path(os.environ.get("HERMES_HOME", "/opt/data"))


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".chief-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False)
            stream.write("\n")
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Do not forward the dedicated GitHub credential to another origin.
        raise ValueError("GitHub redirect refused")


def github(path):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "lona-chief"}
    token = os.environ.get("CHIEF_GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        "https://api.github.com/repos/" + path, headers=headers
    )
    with urllib.request.build_opener(NoRedirect).open(request, timeout=20) as response:
        data = response.read(2_000_001)
    if len(data) > 2_000_000:
        raise ValueError("GitHub response too large")
    return json.loads(data)


def release_report(state_path, fetch=github):
    previous = json.loads(state_path.read_text()) if state_path.exists() else None
    current = {}
    # Fetch everything before committing the checkpoint; failures do not erase it.
    for repo in RELEASES:
        releases = fetch(f"{repo}/releases?per_page=1")
        current[repo] = (
            {
                "id": releases[0]["id"],
                "tag": releases[0]["tag_name"],
                "url": releases[0]["html_url"],
            }
            if releases
            else None
        )
    changed = {
        repo: release
        for repo, release in current.items()
        if previous is not None
        and release is not None
        and (previous.get(repo) or {}).get("id") != release["id"]
    }
    atomic_json(state_path, current)
    return json.dumps(changed, ensure_ascii=False) if changed else "[SILENT]"


def repo_report(repo, fetch, cutoff):
    base = f"duthaho/{repo}"
    pulls = fetch(f"{base}/pulls?state=open&per_page=100")
    issues = fetch(f"{base}/issues?state=open&sort=updated&direction=asc&per_page=100")
    runs = fetch(f"{base}/actions/runs?per_page=100")["workflow_runs"]
    # Select before filtering conclusions: success or an in-flight replacement
    # must suppress an older failure on the same workflow/branch. Sorting also
    # handles fixtures or API responses whose rows arrive out of order.
    latest = {}
    for run in sorted(
        runs,
        key=lambda r: (r["created_at"], r.get("run_attempt", 1), r["id"]),
        reverse=True,
    ):
        latest.setdefault((run["workflow_id"], run["head_branch"]), run)
    return {
        "pull_requests": [{"title": p["title"], "url": p["html_url"]} for p in pulls],
        "failing_ci": [
            {
                "name": r["name"],
                "branch": r["head_branch"],
                "url": r["html_url"],
                "conclusion": r["conclusion"],
            }
            for r in latest.values()
            if r.get("conclusion")
            in {"failure", "timed_out", "action_required", "startup_failure"}
        ],
        "stale_issues": [
            {"title": i["title"], "url": i["html_url"]}
            for i in issues
            if "pull_request" not in i
            and datetime.fromisoformat(i["updated_at"]) < cutoff
        ],
        "ci_scope": "Latest run per workflow/branch within the 100 most recent runs; not a full history audit.",
        # Repeated history rows are not actionable coverage loss. Only
        # flag a full result page after reducing CI to workflow/branch pairs.
        "truncated": any(len(items) == 100 for items in (pulls, issues, latest)),
    }


def dev_report(fetch=github, now=None):
    cutoff = (now or datetime.now(UTC)) - timedelta(days=14)
    report = {}
    for repo in REPOS:
        try:
            report[repo] = repo_report(repo, fetch, cutoff)
        except (OSError, ValueError, KeyError, TypeError) as error:
            # A private/unavailable repo must not discard healthy repositories.
            # Do not echo response bodies or exception text containing secrets.
            report[repo] = {"error": "GitHub read failed; coverage incomplete."}
            if isinstance(error, urllib.error.HTTPError):
                report[repo]["http_status"] = error.code
    return report


def capture(root, text, source):
    text = text.strip()
    if not text or len(text) > 20_000:
        raise ValueError("Idea must contain 1-20000 characters")
    if source not in {"voice", "chat"}:
        raise ValueError("Invalid source")
    path = root / "chief-of-staff" / "ideas.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "text": text,
        "source": source,
        "captured_at": datetime.now(UTC).isoformat(),
    }
    # Single O_APPEND write prevents overwriting earlier captures.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("dev")
    sub.add_parser("releases")
    cap = sub.add_parser("capture")
    cap.add_argument("--source", choices=("chat", "voice"), required=True)
    cap.add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.mode == "dev":
            print(json.dumps(dev_report(), ensure_ascii=False))
        elif args.mode == "releases":
            print(release_report(home() / "chief-of-staff" / "releases.json"))
        else:
            capture(home(), args.input.read_text(encoding="utf-8"), args.source)
            print("Blog idea captured")
    except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError):
        # Never echo response bodies, URLs containing credentials or transcripts.
        parser.exit(
            1, "Chief input failed; coverage incomplete. Check access/config locally.\n"
        )


if __name__ == "__main__":
    main()
