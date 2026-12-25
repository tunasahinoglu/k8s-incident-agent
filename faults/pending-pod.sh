#!/usr/bin/env bash
# Scenario: frontend requests 64Gi of memory, far larger than the single kind node.
# The new pod stays Pending (Unschedulable) with FailedScheduling events.
# Expected alert: PodUnschedulable (service=frontend).
set -euo pipefail

NAMESPACE=demo

kubectl -n "$NAMESPACE" annotate deployment/frontend --overwrite \
  kubernetes.io/change-cause="frontend: bump memory request for static cache"
kubectl -n "$NAMESPACE" set resources deployment/frontend --requests=memory=64Gi --limits=memory=64Gi

echo "frontend now requests 64Gi memory (larger than node capacity)."
echo "watch: kubectl -n $NAMESPACE get pods -w   then: make alerts (alert fires in ~2-3 min)"
