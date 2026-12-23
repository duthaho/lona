#!/usr/bin/env bash
# Offline v1.1 checks. Uses disposable, unprivileged containers and no live state.
# Usage: bash scripts/verify_hermes_baseline.sh [before-git-ref]
set -euo pipefail
cd "$(dirname "$0")/.."
verification_dir="$PWD/out/duth-305"
mkdir -p "$verification_dir/before" "$verification_dir/after"
git show "${1:-origin/main}:config/hermes/config.yaml" > "$verification_dir/before/config.yaml"
cp config/hermes/config.yaml "$verification_dir/after/config.yaml"
image=nousresearch/hermes-agent:v1.1.0
for variant in before after; do
  docker run --rm --init --network none --user "$(id -u):$(id -g)" \
    --entrypoint sh -e HERMES_HOME=/tmp/hermes-check \
    -v "$verification_dir/$variant:/fixture:ro" "$image" -ec '
      mkdir -p "$HERMES_HOME"
      cp /fixture/config.yaml "$HERMES_HOME/config.yaml"
      hermes prompt-size --platform telegram --json
    ' > "$verification_dir/prompt-$variant.json" 2> "$verification_dir/prompt-$variant.err"
done
docker run --rm --init --network none --user "$(id -u):$(id -g)" \
  --entrypoint sh -e HERMES_HOME=/tmp/hermes-check \
  -v "$verification_dir/after:/fixture:ro" "$image" -c '
    mkdir -p "$HERMES_HOME"
    cp /fixture/config.yaml "$HERMES_HOME/config.yaml"
    hermes config check || exit 1
    hermes approvals test --json -- rm -rf /
    test "$?" = 3 || exit 1
    hermes approvals test --json -- rm -rf /tmp/synthetic
    test "$?" = 3 || exit 1
    for tool in send_message mcp__gmail__send_email mcp__social__post git_push; do
      hermes approvals test --json --tool "$tool" --args "{}"
      test "$?" = 2 || exit 1
    done
  ' > "$verification_dir/approvals-config.log" 2>&1
python3 - "$verification_dir" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
before = json.loads((root / 'prompt-before.json').read_text())
after = json.loads((root / 'prompt-after.json').read_text())
assert after['tools']['json_bytes'] < before['tools']['json_bytes']
for name, data in [('before', before), ('after', after)]:
    print(f"{name}: system={data['system_prompt']['bytes']} B; "
          f"tools={data['tools']['count']}; schemas={data['tools']['json_bytes']} B")
print('Root deletion and ordinary rm denied; outbound tools ask (dry runs only).')
PY
