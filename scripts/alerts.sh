#!/usr/bin/env bash
# Lists the alerts Alertmanager currently knows about.
set -euo pipefail

ALERTMANAGER="/api/v1/namespaces/monitoring/services/kps-alertmanager:9093/proxy"

if ! response="$(kubectl get --raw "$ALERTMANAGER/api/v2/alerts")"; then
  echo "cannot reach Alertmanager. check: kubectl -n monitoring get pods" >&2
  exit 1
fi

echo "$response" | python3 -c '
import json, sys
alerts = json.load(sys.stdin)
# Watchdog fires all the time on purpose, to prove the alert pipeline works.
alerts = [a for a in alerts if a["labels"]["alertname"] != "Watchdog"]
if not alerts:
    print("no active alerts")
for alert in alerts:
    labels = alert["labels"]
    state = alert["status"]["state"]
    service = labels.get("service", "-")
    print(state.ljust(10), labels["alertname"].ljust(30), ("service=" + service).ljust(20), "since", alert["startsAt"])
    print(" " * 10, alert["annotations"].get("summary", ""))
'
