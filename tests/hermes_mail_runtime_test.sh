#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
# Runtime evidence is opt-in locally; the operator's update gate always runs it.
[ "${MAIL_RUNTIME_TEST:-0}" = 1 ] || { echo 'mail runtime: set MAIL_RUNTIME_TEST=1 (Docker required)'; exit 0; }
docker build -q -t lona/hermes-mail:duth303-test config/hermes-mail
docker run --rm --init --network none --user "$(id -u):$(id -g)" \
  --entrypoint python -v "$PWD:/fixture:ro" lona/hermes-mail:duth303-test \
  /fixture/tests/hermes_mail_probe.py
