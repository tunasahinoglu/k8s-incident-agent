#!/usr/bin/env bash
# Scenario: frontend readiness probe path is changed to /nonexistent.
# The new pod starts but never becomes Ready; Deployment reports unavailable replicas.
# Expected alert: DeploymentReplicasUnavailable (service=frontend).
set -euo pipefail

NAMESPACE=demo

kubectl -n "$NAMESPACE" annotate deployment/frontend --overwrite \
  kubernetes.io/change-cause="frontend: update health probe path"
kubectl -n "$NAMESPACE" patch deployment/frontend --type json \
  -p '[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/path","value":"/nonexistent"}]'

echo "frontend readinessProbe now points to /nonexistent."
echo "watch: kubectl -n $NAMESPACE get pods -w   then: make alerts (alert fires in ~3 min)"
