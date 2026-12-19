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
    patterns = load_patterns() if patterns is None else patterns
    secret_values = [
        value
        for name, value in (os.environ if secrets is None else secrets).items()
        if value and re.search(r"TOKEN|KEY|PASSWORD|SECRET", name, re.IGNORECASE)
    ]

    def apply_rules(value):
        first_kind = None
        for secret in secret_values:
            if secret in value:
                value = value.replace(secret, "[REDACTED:env]")
                first_kind = first_kind or "env"
        for kind, regex in patterns:
            value, count = regex.subn(f"[REDACTED:{kind}]", value)
            if count:
                first_kind = first_kind or kind
        return value, first_kind

    def inspect_url(match):
        original = match[0]
        decoded = unquote(unquote(original))
        if decoded != original:
            _, kind = apply_rules(decoded)
            if kind:
                # Mask the sensitive URL, retaining its scheme so ingest still recognizes
                # an unprocessable URL capture. Never persist or fetch the decoded copy.
                return original.split("://", 1)[0] + f"://[REDACTED:{kind}]"
        return original

    # Percent-decoding is detection-only: benign URL bytes and query boundaries stay intact.
    text = re.sub(
        r"https?://[^\s<>]+",
        inspect_url,
        text,
        flags=re.IGNORECASE,
    )
    return apply_rules(text)[0]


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
