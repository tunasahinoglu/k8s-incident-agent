#!/usr/bin/env bash
# Scenario: a config change sets a wrong PAYMENT_URL on orders (typo in the host).
# Orders starts fine but every payment call fails, so orders and frontend return 5xx.
# Expected alert: HighErrorRate (service=orders and frontend as a downstream symptom).
set -euo pipefail

NAMESPACE=demo

kubectl -n "$NAMESPACE" annotate deployment/orders --overwrite \
  kubernetes.io/change-cause="orders: move payment endpoint to new service name"
kubectl -n "$NAMESPACE" set env deployment/orders PAYMENT_URL=http://payment-svc:8000

echo "orders now calls http://payment-svc:8000, which does not resolve."
echo "watch: make alerts (alert fires in ~3 min)"
