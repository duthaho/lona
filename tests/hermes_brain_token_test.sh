#!/usr/bin/env bash
# Named credential CLI regression (stdlib only, no live services).
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m unittest discover -s tests -p 'test_hermes_brain_token.py' -v
