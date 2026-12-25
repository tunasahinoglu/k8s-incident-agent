#!/usr/bin/env bash
# Scenario: orders CPU limit is tightened to 15m under steady loadgen traffic.
# Linux CFS throttles more than 25% of CPU periods.
# Expected alert: CPUThrottlingHigh (service=orders).
set -euo pipefail

NAMESPACE=demo

kubectl -n "$NAMESPACE" annotate deployment/orders --overwrite \
  kubernetes.io/change-cause="orders: tighten cpu limits for cost savings"
kubectl -n "$NAMESPACE" set resources deployment/orders --requests=cpu=10m --limits=cpu=15m

echo "orders CPU limit tightened to 15m."
echo "watch: make alerts (CPUThrottlingHigh fires in ~5 min)"
