#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
docker run --rm --init --network none --user "$(id -u):$(id -g)" \
  --entrypoint python -e HERMES_HOME=/tmp/usage-check \
  -e HERMES_WRITE_SAFE_ROOT=/tmp/usage-check \
  -e PYTHONDONTWRITEBYTECODE=1 -e TZ=UTC -v "$PWD:/repo:ro" \
  nousresearch/hermes-agent:v1.1.0 /repo/tests/hermes_usage_image.py
