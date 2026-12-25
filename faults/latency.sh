#!/usr/bin/env bash
# Scenario: payment adds 800ms artificial latency to every /pay request.
# Checkout p95 latency exceeds the 500ms alert threshold.
# Expected alert: HighLatencyP95 (service=payment, orders, frontend).
set -euo pipefail

NAMESPACE=demo

kubectl -n "$NAMESPACE" annotate deployment/payment --overwrite \
  kubernetes.io/change-cause="payment 0.2.3: enable synchronous fraud check"
kubectl -n "$NAMESPACE" set env deployment/payment APP_VERSION=0.2.3 FAULT_LATENCY_MS=800

echo "payment now injects 800ms latency per request."
echo "watch: make alerts (HighLatencyP95 fires in ~2-3 min)"
