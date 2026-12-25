#!/usr/bin/env bash
# Puts the demo app back to the state in Git by asking ArgoCD for a sync.
# Works for every kubectl-based fault, because all faulty fields are declared in the chart.
set -euo pipefail

NAMESPACE=demo

# Drop the fault's change-cause so the reset revision is not labelled with it.
for deployment in frontend orders payment; do
  kubectl -n "$NAMESPACE" annotate "deployment/$deployment" kubernetes.io/change-cause-
done

# Setting .operation on an Application is how a sync is triggered without the argocd CLI.
kubectl -n argocd patch application demo-app --type merge \
  -p '{"operation":{"initiatedBy":{"username":"reset-script"},"sync":{"prune":true}}}'

sleep 5
for deployment in frontend orders payment; do
  kubectl -n "$NAMESPACE" rollout status "deployment/$deployment" --timeout=3m
done
echo "demo app is back to the Git state. Alerts resolve after their rules stop matching."
