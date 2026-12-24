#!/usr/bin/env bash
# Offline, disposable Hermes v1.1.0 evidence; requires the already-pinned image.
set -euo pipefail
cd "$(dirname "$0")/.."
image=nousresearch/hermes-agent:v1.1.0
docker image inspect "$image" --format '{{.Id}}'
docker run --rm --init --network none --user "$(id -u):$(id -g)" \
  --entrypoint python -v "$PWD:/fixture:ro" "$image" \
  /fixture/tests/hermes_brain_runtime_probe.py
