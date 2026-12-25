#!/usr/bin/env bash
# Scenario: payment-secrets is deleted, then payment restarts.
# New pods stay stuck in CreateContainerConfigError because the Secret is missing.
# Expected alert: PodContainerWaiting with reason CreateContainerConfigError (service=payment).
set -euo pipefail

NAMESPACE=demo

kubectl -n "$NAMESPACE" delete secret payment-secrets --ignore-not-found
kubectl -n "$NAMESPACE" rollout restart deployment/payment

echo "payment-secrets deleted and payment restarted."
echo "watch: kubectl -n $NAMESPACE get pods -w   then: make alerts (alert fires in ~2-3 min)"
