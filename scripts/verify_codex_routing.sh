#!/usr/bin/env bash
# Offline S2/S4 and template validation on the pinned image, no credentials.
set -euo pipefail
cd "$(dirname "$0")/.."
image=nousresearch/hermes-agent:v1.1.0
docker image inspect --format 'image={{.Id}}' "$image"
docker run --rm --init --network none --user "$(id -u):$(id -g)" \
  --entrypoint sh -e HERMES_HOME=/tmp/hermes-check \
  -v "$PWD/config/hermes/config.yaml:/fixture/config.yaml:ro" \
  -v "$PWD/scripts/hermes_subscription.py:/fixture/subscription.py:ro" "$image" -ec '
    mkdir -p "$HERMES_HOME"
    cp /fixture/config.yaml "$HERMES_HOME/config.yaml"
    python - <<"PY"
import importlib.util
import time
import yaml
from hermes_cli.config_defaults import DEFAULT_CONFIG
from hermes_cli.codex_models import DEFAULT_CODEX_MODELS
from agent.credential_pool_errors import _normalize_error_context
from agent.provider_error_resets import body_reset

spec = importlib.util.spec_from_file_location("subscription", "/fixture/subscription.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
config = yaml.safe_load(open("/fixture/config.yaml"))
tasks = {k for k, v in DEFAULT_CONFIG["auxiliary"].items() if isinstance(v, dict) and "provider" in v}
assert tasks == set(module.AUX_TASKS), "Pinned auxiliary list changed"
for task in tasks:
    settings = config["auxiliary"][task]
    assert settings["provider"] == "openrouter" and settings["model"].endswith(":free"), task
assert config["model"]["default"] == DEFAULT_CODEX_MODELS[0]
assert config["model"]["provider"] == "openai-codex"
assert len(config["fallback_providers"]) == 2
assert all(p["provider"] == "openrouter" and p["model"].endswith(":free") for p in config["fallback_providers"])
print("S4: Codex offline default:", DEFAULT_CODEX_MODELS[0])
print("S4: all", len(tasks), "auxiliary tasks explicitly pinned:", ", ".join(sorted(tasks)))
reset = int(time.time()) + 3600
assert body_reset({"resets_at": reset})[0] == reset
assert _normalize_error_context({"resets_at": reset})["reset_at"] == reset
assert body_reset({"type": "usage_limit_reached"}) is None
assert "reset_at" not in _normalize_error_context({"message": "usage limit reached"})
print("S2 offline: reset metadata retained when present; absent metadata has no inferred reset.")
print("S2 live response: BLOCKED (requires owner login); offline fixtures do not prove server metadata.")
print("AC6: missing-reset notice dedupe remains unresolved; native status notices are per switch.")
PY
    hermes config check
    hermes auth status openai-codex
  '
