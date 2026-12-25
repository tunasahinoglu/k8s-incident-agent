#!/usr/bin/env bash
# Scenario: a "new version" of payment warms a cache at startup and needs more
# memory than its 128Mi limit. New pods get OOMKilled and restart in a loop.
# Expected alert: PodRestartingFrequently (service=payment).
set -euo pipefail

NAMESPACE=demo

# Annotate first so the new ReplicaSet records the change cause in rollout history.
kubectl -n "$NAMESPACE" annotate deployment/payment --overwrite \
  kubernetes.io/change-cause="payment 0.2.0: warm cache on startup"
kubectl -n "$NAMESPACE" set env deployment/payment APP_VERSION=0.2.0 MEMORY_BALLAST_MB=200

echo "payment 0.2.0 rolled out with a 200 MB cache (limit is 128Mi)."
echo "watch: kubectl -n $NAMESPACE get pods -w   then: make alerts (alert fires in ~3-4 min)"
