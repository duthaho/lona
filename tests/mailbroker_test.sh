#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHONPATH=apps/mailbroker python3 -W error::ResourceWarning -m unittest discover -s apps/mailbroker/tests -v
python3 -m unittest discover -s tests -p test_hermes_mail.py -v
