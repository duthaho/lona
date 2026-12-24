from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sqlite3
import threading
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import yaml

from .api import server
from .github import GitHub, GitHubPoller
from .llm import LLM
from .mcp import server as mcp_server
from .mcp import validate_internal_host
from .mcp_token import load_digests
from .practice import Practice
from .reflect import Reflect
from .security import BrainError, load_patterns, owner_id, redact
from .service import Service, Telegram
from .store import Store


def models_for(config, env, kind):
    primary = config.get("model") or {}
    override = env.get(f"GROWTH_BRAIN_MODEL_{kind.upper()}")
    models = [override] if override else []
    if (
        not override
        and primary.get("provider", "openrouter") == "openrouter"
        and primary.get("default")
    ):
        models.append(primary["default"])
    # Hermes v1.1 uses a provider chain; retain compatibility with old homes.
    fallbacks = config.get("fallback_providers", config.get("fallback_model", [])) or []
    if isinstance(fallbacks, dict):
        fallbacks = [fallbacks]
    for fallback in fallbacks:
        model = fallback.get("model")
        if (
            fallback.get("provider", "openrouter") == "openrouter"
            and model
            and model not in models
        ):
            models.append(model)
    if not models:
        raise BrainError("missing_openrouter_models")
    return models


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["serve", "snapshot", "rebuild-index"])
    parser.add_argument("--data-dir", default="/data")
    args = parser.parse_args()
    os.umask(0o077)
    if (
        args.action == "serve"
        and os.environ.get("GROWTH_BRAIN_ENABLED", "").lower() != "true"
    ):
        return
    store = None
    try:
        # Validate before opening any brain state when serving.
        owner = owner_id(os.environ) if args.action == "serve" else None
        token = os.environ.get("GROWTH_BRAIN_INTERNAL_TOKEN", "")
        if args.action == "serve" and len(token) < 32:
            raise BrainError("missing_internal_token")
        root = Path(args.data_dir)
        if args.action == "serve":
            validate_internal_host(os.environ.get("GROWTH_BRAIN_MCP_INTERNAL_HOST", ""))
            load_digests(root)
        patterns = (
            load_patterns(root / "redaction.yaml")
            if (root / "redaction.yaml").exists()
            else load_patterns()
        )
        store = Store(root, partial(redact, patterns=patterns))
        if args.action == "snapshot":
            store.snapshot(datetime.now(UTC).strftime("%Y-%m-%d"))
            return
        if args.action == "rebuild-index":
            store.rebuild()
            return
        config = yaml.safe_load(Path("/config/hermes.yaml").read_text())
        prices = (
            json.loads((root / "prices.json").read_text())
            if (root / "prices.json").exists()
            else {}
        )
        llm = LLM(
            store,
            models_for(config, os.environ, "distill"),
            os.environ.get("OPENROUTER_API_KEY", ""),
            budget=os.environ.get("GROWTH_BRAIN_MONTHLY_BUDGET_USD", "10"),
            tz=os.environ.get("GROWTH_BRAIN_TZ", "Asia/Ho_Chi_Minh"),
            prices=prices,
            models_by_kind={
                "ask": models_for(config, os.environ, "ask"),
                "review": models_for(config, os.environ, "review"),
            },
        )
        practice_llm = LLM(
            store,
            models_for(config, os.environ, "grade"),
            os.environ.get("OPENROUTER_API_KEY", ""),
            budget=os.environ.get("GROWTH_BRAIN_MONTHLY_BUDGET_USD", "10"),
            tz=os.environ.get("GROWTH_BRAIN_TZ", "Asia/Ho_Chi_Minh"),
            prices=prices,
        )
        practice = Practice(
            store,
            practice_llm,
            tz=os.environ.get("GROWTH_BRAIN_TZ", "Asia/Ho_Chi_Minh"),
            daily_cap=int(os.environ.get("GROWTH_BRAIN_PRACTICE_DAILY_CAP", "5")),
            practice_time=os.environ.get("GROWTH_BRAIN_PRACTICE_TIME", "08:00"),
            reminder_time=os.environ.get("GROWTH_BRAIN_REMINDER_TIME", "19:00"),
        )
        service = Service(
            store,
            llm,
            owner,
            Telegram(os.environ.get("TELEGRAM_BOT_TOKEN", ""), owner).send,
            practice=practice,
            per_minute=int(os.environ.get("GROWTH_BRAIN_INBOUND_PER_MINUTE", "20")),
            per_day=int(os.environ.get("GROWTH_BRAIN_INBOUND_PER_DAY", "300")),
        )
        service.reflect = Reflect(
            store,
            llm,
            service.skills,
            tz=os.environ.get("GROWTH_BRAIN_TZ", "Asia/Ho_Chi_Minh"),
            weekly_time=os.environ.get("GROWTH_BRAIN_WEEKLY_REVIEW_TIME", "19:00"),
            monthly_time=os.environ.get("GROWTH_BRAIN_MONTHLY_REVIEW_TIME", "19:00"),
        )
        github_user = os.environ.get("GROWTH_BRAIN_GITHUB_USER", "")
        github_repos = os.environ.get("GROWTH_BRAIN_GITHUB_REPOS", "")
        if bool(github_user) != bool(github_repos):
            raise BrainError("invalid_github_configuration")
        if github_user and github_repos:
            github_token = os.environ.get("GROWTH_BRAIN_GITHUB_TOKEN", "")
            if github_token and github_token == os.environ.get("GITHUB_TOKEN"):
                raise BrainError("dedicated_github_token_required")
            service.github = GitHubPoller(
                service.skills,
                GitHub(
                    github_user,
                    [r.strip() for r in github_repos.split(",") if r.strip()],
                    github_token,
                ),
            )
        mcp_httpd = mcp_server(
            root,
            host="0.0.0.0",
            port=8771,
            public_port=int(os.environ.get("GROWTH_BRAIN_MCP_PORT", "8771")),
            public_host=os.environ.get("GROWTH_BRAIN_MCP_BIND", "127.0.0.1"),
            internal_host=os.environ.get("GROWTH_BRAIN_MCP_INTERNAL_HOST", ""),
            cleaner=partial(redact, patterns=patterns),
        )
        try:
            httpd = server(service, token)
        except BaseException:
            mcp_httpd.server_close()
            raise
        mcp_thread = threading.Thread(target=mcp_httpd.serve_forever, name="brain-mcp")
        mcp_thread.start()
        stopped = threading.Event()

        def worker():
            while not stopped.is_set():
                try:
                    service.tick()
                    service.maintain()
                except Exception:  # noqa: BLE001 -- privacy boundary: contain SDK/body-bearing failures
                    logging.getLogger(__name__).warning("Brain worker operation failed")
                stopped.wait(0.2)

        thread = threading.Thread(target=worker, name="brain-worker")
        thread.start()

        def stop(*_):
            stopped.set()
            threading.Thread(target=httpd.shutdown).start()

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        try:
            httpd.serve_forever(poll_interval=0.2)
        finally:
            stopped.set()
            mcp_httpd.shutdown()
            mcp_thread.join()
            mcp_httpd.server_close()
            thread.join()
            httpd.server_close()
    except BrainError as exc:
        raise SystemExit("Brain refused to start: " + str(exc)) from None
    except (ValueError, KeyError, OSError, yaml.YAMLError, sqlite3.DatabaseError):
        raise SystemExit(
            "Brain refused to start: invalid configuration or unavailable storage"
        ) from None
    finally:
        if store:
            store.close()


if __name__ == "__main__":
    main()
