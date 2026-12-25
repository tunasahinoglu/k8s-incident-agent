#!/usr/bin/env bash
# Scenario: payment is scaled to 0 replicas.
# Orders and frontend stay Running, but every checkout returns 502.
# Expected alert: HighErrorRate (service=orders and frontend).
set -euo pipefail

NAMESPACE=demo

kubectl -n "$NAMESPACE" scale deployment/payment --replicas=0

echo "payment scaled to 0 replicas."
echo "watch: make alerts (HighErrorRate fires in ~2-3 min)"
