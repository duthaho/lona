#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
# Runtime evidence is opt-in locally; the operator's update gate always runs it.
[ "${MAIL_RUNTIME_TEST:-0}" = 1 ] || { echo 'mail runtime: set MAIL_RUNTIME_TEST=1 (Docker required)'; exit 0; }
docker build -q -t lona/hermes-mail:duth303-test config/hermes-mail
docker run --rm --init --network none --user "$(id -u):$(id -g)" \
  --entrypoint python -v "$PWD:/fixture:ro" lona/hermes-mail:duth303-test \
  /fixture/tests/hermes_mail_probe.py
# Immutable pre-implementation main: compare native handler verdicts, not globs.
reference="$(mktemp -d ../mail-main-approvals.XXXXXX)"
trap 'rm -rf "$reference"' EXIT
python3 - "$reference/main.json" <<'PY'
import json, subprocess, sys
from pathlib import Path
paths = ['config/hermes/config.yaml', 'config/hermes/baseline.yaml', *map(str, sorted(Path('config/hermes/profiles').glob('*/config.yaml')))]
base = '1f75490'  # main containing approved DUTH-303 spec, before implementation
Path(sys.argv[1]).write_text(json.dumps({path: subprocess.check_output(['git','show',base+':'+path],text=True) for path in paths}))
PY
docker run --rm --init --network none --user "$(id -u):$(id -g)" \
  --entrypoint python -v "$PWD:/fixture:ro" -v "$PWD/$reference:/reference:ro" \
  nousresearch/hermes-agent:v1.1.0 /fixture/tests/hermes_mail_main_probe.py
