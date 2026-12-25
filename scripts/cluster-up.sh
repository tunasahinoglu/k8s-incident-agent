#!/usr/bin/env bash
# Creates the kind cluster and installs the platform pieces: monitoring and ArgoCD.
# Safe to run again; every step is idempotent.
set -euo pipefail
cd "$(dirname "$0")/.."

CLUSTER_NAME="${CLUSTER_NAME:-incident-lab}"
KPS_CHART_VERSION="96.2.1"
ARGOCD_CHART_VERSION="10.20.12"

if kind get clusters | grep -qx "$CLUSTER_NAME"; then
  echo "kind cluster $CLUSTER_NAME already exists"
else
  kind create cluster --name "$CLUSTER_NAME" --config deploy/kind/cluster.yaml
fi
kubectl config use-context "kind-$CLUSTER_NAME"

helm repo add prometheus-community https://prometheus-community.github.io/helm-charts --force-update
helm repo add argo https://argoproj.github.io/argo-helm --force-update
helm repo update prometheus-community argo

echo "installing kube-prometheus-stack $KPS_CHART_VERSION"
helm upgrade --install kps prometheus-community/kube-prometheus-stack \
  --version "$KPS_CHART_VERSION" \
  --namespace monitoring --create-namespace \
  --values deploy/monitoring/kube-prometheus-stack-values.yaml \
  --wait --timeout 10m

echo "installing argo-cd chart $ARGOCD_CHART_VERSION"
helm upgrade --install argocd argo/argo-cd \
  --version "$ARGOCD_CHART_VERSION" \
  --namespace argocd --create-namespace \
  --values deploy/argocd/install-values.yaml \
  --wait --timeout 10m

echo "cluster is ready. next: make deploy"
