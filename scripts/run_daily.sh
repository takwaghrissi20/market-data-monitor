#!/usr/bin/env bash
# Daily market data check, meant to be run by cron before the market opens.
#
#   - loads secrets from .env (alert tokens), never from the repo
#   - uses flock so two runs can never overlap
#   - writes one log file per day and deletes logs older than 30 days
#   - exits with the monitor's code: 0 = OK, 1 = WARNING, 2 = CRITICAL
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

mkdir -p logs
LOG_FILE="logs/run_$(date -u +%Y%m%d).log"
PYTHON="${PYTHON:-$PROJECT_DIR/.venv/bin/python}"

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" >> "$LOG_FILE"; }

if [[ -f .env ]]; then
    set -a; source .env; set +a
fi

exec 9> "/tmp/market-data-monitor.lock"
if ! flock -n 9; then
    log "another run is still in progress, skipping"
    exit 0
fi

log "start"
set +e
"$PYTHON" -m mdm run --config config.toml -v "$@" >> "$LOG_FILE" 2>&1
status=$?
set -e
log "end exit_code=$status"

find logs -name 'run_*.log' -mtime +30 -delete
exit "$status"
