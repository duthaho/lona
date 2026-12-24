#!/usr/bin/env bash
# Bounded hot memory checker and promotion policy (offline, no entry output).
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m unittest discover -s tests -p 'test_hermes_brain_memory_check.py' -v
