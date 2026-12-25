#!/usr/bin/env bash
# Scenario: orders is updated to an image tag that was never built.
# The new pod cannot pull its image; the old pod keeps serving.
# Expected alert: PodContainerWaiting with reason ImagePullBackOff (service=orders).
set -euo pipefail

NAMESPACE=demo

kubectl -n "$NAMESPACE" annotate deployment/orders --overwrite \
  kubernetes.io/change-cause="orders 0.2.1: bump image"
kubectl -n "$NAMESPACE" set image deployment/orders orders=demo-app:0.2.1

echo "orders now points to demo-app:0.2.1, which does not exist."
echo "watch: kubectl -n $NAMESPACE get pods -w   then: make alerts (alert fires in ~2-3 min)"
