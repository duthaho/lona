#!/usr/bin/env bash
# Dry-run the actual v1.1.0 approval CLI; no command in the fixture is executed.
set -euo pipefail
cd "$(dirname "$0")/.."
docker run --rm --init --network none --user "$(id -u):$(id -g)" \
  --entrypoint python -e HERMES_HOME=/tmp/hermes-outbound \
  -v "$PWD/config/hermes:/fixture:ro" \
  -v "$PWD/tests:/probe:ro" \
  nousresearch/hermes-agent:v1.1.0 /probe/hermes_outbound_probe.py
