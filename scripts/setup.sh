#!/usr/bin/env bash
# One-time setup on Linux / WSL: virtualenv, dependencies, tests, demo.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

python3 -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt

[[ -f .env ]] || cp .env.example .env
chmod +x scripts/*.sh

echo "== tests =="
.venv/bin/python -m pytest -q

echo "== demo (synthetic data with injected problems) =="
.venv/bin/python -m mdm demo --no-alerts || true

echo
echo "Setup done. Next: edit .env for alerts, then ./scripts/install_cron.sh"
