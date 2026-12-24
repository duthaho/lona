#!/usr/bin/env bash
# Optional offline contracts against the pinned Hermes runtime, no production mounts.
set -euo pipefail
cd "$(dirname "$0")/.."
docker run --rm --init --network none --user "$(id -u):$(id -g)" \
  --entrypoint python -e HERMES_HOME=/tmp/chief-check \
  -e HERMES_WRITE_SAFE_ROOT=/tmp/chief-check \
  -e PYTHONDONTWRITEBYTECODE=1 -v "$PWD:/repo:ro" \
  nousresearch/hermes-agent:v1.1.0 /repo/tests/hermes_chief_image.py
