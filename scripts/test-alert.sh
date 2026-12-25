#!/usr/bin/env bash
# Sends a fake Alertmanager notification to the local agent, so you can test without waiting
# for a real alert. Usage: scripts/test-alert.sh [alertname] [service]
set -euo pipefail

ALERTNAME="${1:-PodRestartingFrequently}"
SERVICE="${2:-payment}"
STARTS_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

curl -sS -X POST http://127.0.0.1:8000/webhook/alertmanager \
  -H 'Content-Type: application/json' \
  -d "{
    \"version\": \"4\",
    \"status\": \"firing\",
    \"alerts\": [{
      \"status\": \"firing\",
      \"labels\": {\"alertname\": \"$ALERTNAME\", \"service\": \"$SERVICE\", \"namespace\": \"demo\", \"severity\": \"warning\"},
      \"annotations\": {
        \"summary\": \"$SERVICE is restarting frequently\",
        \"description\": \"Test alert sent by scripts/test-alert.sh\"
      },
      \"startsAt\": \"$STARTS_AT\"
    }]
  }"
echo
