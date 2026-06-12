#!/bin/bash
# Run Notion → GBrain ingestion
# Keys loaded from ~/.apikeys/.env
#
# PGLite is single-writer, so the Hermes gateway (which runs `gbrain serve`)
# must be stopped while `gbrain import` holds the database lock. We stop the
# gateway for the whole run for simplicity — the bot is unreachable for ~30-90
# minutes depending on workspace size. For lower downtime, split the script so
# only the import phase runs with the gateway stopped.

set -e

if [ -f ~/.apikeys/.env ]; then
  export $(grep -v '^#' ~/.apikeys/.env | xargs)
fi

cd "$(dirname "$0")"
LOG=/tmp/notion-ingest.log

echo "=== $(date) :: ingest start ===" >> "$LOG"

GATEWAY_WAS_RUNNING=0
if hermes gateway status 2>/dev/null | grep -q "active (running)"; then
  GATEWAY_WAS_RUNNING=1
  echo "Stopping Hermes gateway to release PGLite lock..." >> "$LOG"
  hermes gateway stop >> "$LOG" 2>&1
fi

# Ensure we restart the gateway even if the ingest fails
restart_gateway() {
  if [ "$GATEWAY_WAS_RUNNING" = "1" ]; then
    echo "Restarting Hermes gateway..." >> "$LOG"
    hermes gateway start >> "$LOG" 2>&1 || true
  fi
}
trap restart_gateway EXIT

node notion-to-gbrain.mjs >> "$LOG" 2>&1

echo "=== $(date) :: ingest done ===" >> "$LOG"
