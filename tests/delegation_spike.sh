#!/usr/bin/env bash
# Explicit Docker integration spike; intentionally outside the fast *_test suite.
set -euo pipefail
cd "$(dirname "$0")/.."
image=nousresearch/hermes-agent:v1.1.0
mkdir -p output
scratch="$(mktemp -d "$PWD/output/delegation-spike.XXXXXX")"
trap 'rm -rf "$scratch"' EXIT
docker image inspect "$image" --format 'Image: {{.Id}}'
docker run --rm --user "$(id -u):$(id -g)" \
  --network none --cap-drop ALL --security-opt no-new-privileges:true \
  --env HOME=/spike --env HERMES_HOME=/spike/hermes \
  --env SPIKE_FAKE_SECRET=synthetic-value \
  --mount "type=bind,src=$scratch,dst=/spike" \
  --mount "type=bind,src=$PWD/scripts/spike_hermes_delegation.py,dst=/spike.py,readonly" \
  --entrypoint /opt/hermes/.venv/bin/python "$image" /spike.py
