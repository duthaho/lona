"""Offline subscription invariants; never read or print credential contents."""

import stat
import sys
from pathlib import Path

import yaml

# From DEFAULT_CONFIG['auxiliary'] in the pinned Hermes v1.1.0 image.
AUX_TASKS = [
    "vision",
    "compression",
    "approval",
    "review",
    "mcp",
    "title_generation",
    "memory_query_rewrite",
    "tts_audio_tags",
    "voice_chat",
    "triage_specifier",
    "kanban_decomposer",
    "profile_describer",
    "goal_judge",
    "group_router",
    "curator",
    "monitor",
    "background_review",
    "moa_reference",
    "moa_aggregator",
]


def audit(config, auth_path, expected_uid):
    if (config.get("model") or {}).get("provider") != "openai-codex":
        return []
    results = []
    auxiliary = config.get("auxiliary") or {}
    tasks = set(AUX_TASKS) | {
        name for name, value in auxiliary.items() if isinstance(value, dict)
    }
    for task in sorted(tasks):
        settings = auxiliary.get(task) or {}
        if settings.get("provider") != "openrouter" or not str(
            settings.get("model", "")
        ).endswith(":free"):
            results.append(
                f"AUXLEAK|auxiliary.{task}|pin provider=openrouter and model=:free"
            )
    if auxiliary.get("free_only") is not True:
        results.append("AUXLEAK|auxiliary.free_only|must be true")
    try:
        info = auth_path.lstat()
    except FileNotFoundError:
        return results  # OAuth probe reports NOLOGIN separately.
    if (
        not stat.S_ISREG(info.st_mode)
        or stat.S_IMODE(info.st_mode) != 0o600
        or info.st_uid != expected_uid
    ):
        results.append(
            "AUTHMODE|auth.json|require regular file mode 0600 and Hermes UID"
        )
    return results


if __name__ == "__main__":
    try:
        with open(sys.argv[1]) as stream:
            config = yaml.safe_load(stream) or {}
        results = audit(config, Path("data/hermes/auth.json"), int(sys.argv[2]))
    except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError):
        # Config/exception text could contain inline credentials. Emit no values.
        results = [
            "ERROR|subscription config|cannot validate config or credential metadata"
        ]
    for line in results:
        print(line)
