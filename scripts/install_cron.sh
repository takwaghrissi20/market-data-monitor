#!/usr/bin/env bash
# Install (or update) the cron job. Safe to run several times.
#
# Default schedule, Monday-Friday, in the machine's local time zone:
#   07:30  before Euronext Paris opens (09:00 Paris time)
#   14:00  before NYSE opens (09:30 New York time)
# Check your time zone with `date` and change SCHEDULE if needed.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCHEDULE="${SCHEDULE:-30 7,14 * * 1-5}"
TAG="# market-data-monitor"
JOB="$SCHEDULE $PROJECT_DIR/scripts/run_daily.sh $TAG"

( crontab -l 2>/dev/null | grep -v -F "$TAG" || true; echo "$JOB" ) | crontab -

echo "Installed cron job:"
crontab -l | grep -F "$TAG"
