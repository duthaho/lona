"""One redaction implementation for every boundary; never log input bodies."""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import unquote

try:
    import yaml
except ImportError:
    # Hermes Python 3.14 images ship their safe ruamel-backed YAML facade.
    import hermes_yaml as yaml


class BrainError(Exception):
    """Only a stable, body-free error code may cross a boundary."""


def pattern_file() -> Path:
    bundled = Path(__file__).with_name("redaction.yaml")
    return (
        bundled
        if bundled.exists()
        else Path(__file__).resolve().parents[3] / "config/brain/redaction.yaml"
    )


def load_patterns(path: Path | None = None) -> list[tuple[str, re.Pattern]]:
    data = yaml.safe_load((path or pattern_file()).read_text())
    result = []
    for item in data["patterns"]:
        if not re.fullmatch(r"[a-z_]+", item["type"]):
            raise BrainError("invalid_redaction_config")
        result.append((item["type"], re.compile(item["regex"])))
    return result


def redact(text: str, patterns=None, secrets: Mapping[str, str] | None = None) -> str:
    """NFKC, encoded URL secrets, known environment secrets, then configured regexes."""
    text = unicodedata.normalize("NFKC", text)
    # Decode only URLs, so percent-encoded credentials cannot bypass URL metadata checks.
    text = re.sub(
        r"https?://[^\s<>]+",
        lambda m: unquote(unquote(m[0])),
        text,
        flags=re.IGNORECASE,
    )
    for name, value in (os.environ if secrets is None else secrets).items():
        if value and re.search(r"TOKEN|KEY|PASSWORD|SECRET", name, re.IGNORECASE):
            text = text.replace(value, "[REDACTED:env]")
    for kind, regex in load_patterns() if patterns is None else patterns:
        text = regex.sub(f"[REDACTED:{kind}]", text)
    return text


def owner_id(env: Mapping[str, str]) -> str:
    owner = env.get("GROWTH_BRAIN_OWNER_ID", "")
    if not re.fullmatch(r"[1-9][0-9]*", owner) or owner not in {
        value.strip() for value in env.get("TELEGRAM_ALLOWED_USERS", "").split(",")
    }:
        raise BrainError("owner_not_allowlisted")
    return owner


def is_owner(data: dict, owner: str) -> bool:
    return (
        data.get("user_id") == owner == data.get("chat_id")
        and data.get("chat_type") == "dm"
        and not data.get("thread_id")
        and not data.get("edited", False)
        and data.get("platform") == "telegram"
    )


def safe_slug(slug: str) -> str:
    if (
        not isinstance(slug, str)
        or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug)
        or len(slug) > 100
    ):
        raise BrainError("invalid_slug")
    return slug
