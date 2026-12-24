#!/usr/bin/env bash
# Brain recall boundary and bounded-memory policy (offline).
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m unittest discover -s tests -p 'test_hermes_brain_config.py' -v
