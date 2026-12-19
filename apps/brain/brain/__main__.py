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
from .llm import LLM
from .practice import Practice
from .security import BrainError, load_patterns, owner_id, redact
from .service import Service, Telegram
from .store import Store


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
        model = (
            os.environ.get("GROWTH_BRAIN_MODEL_DISTILL") or config["model"]["default"]
        )
        if config["model"].get("provider", "openrouter") != "openrouter":
            raise BrainError("unsupported_provider")
        fallback = config.get("fallback_model", {})
        models = [model]
        if fallback.get("provider", "openrouter") == "openrouter" and fallback.get(
            "model"
        ) not in {None, model}:
            models.append(fallback["model"])
        prices = (
            json.loads((root / "prices.json").read_text())
            if (root / "prices.json").exists()
            else {}
        )
        llm = LLM(
            store,
            models,
            os.environ.get("OPENROUTER_API_KEY", ""),
            budget=os.environ.get("GROWTH_BRAIN_MONTHLY_BUDGET_USD", "10"),
            tz=os.environ.get("GROWTH_BRAIN_TZ", "Asia/Ho_Chi_Minh"),
            prices=prices,
        )
        grade_models = [
            os.environ.get("GROWTH_BRAIN_MODEL_GRADE") or config["model"]["default"]
        ]
        if fallback.get("provider", "openrouter") == "openrouter" and fallback.get(
            "model"
        ) not in {None, grade_models[0]}:
            grade_models.append(fallback["model"])
        practice_llm = LLM(
            store,
            grade_models,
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
        httpd = server(service, token)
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
