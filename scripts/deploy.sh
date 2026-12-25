#!/usr/bin/env bash
# Builds the demo image, loads it into kind and lets ArgoCD deploy the apps from Git.
set -euo pipefail
cd "$(dirname "$0")/.."

CLUSTER_NAME="${CLUSTER_NAME:-incident-lab}"
IMAGE="demo-app:0.1.0"
REPO_URL="${REPO_URL:-$(scripts/repo-url.sh)}"

echo "building $IMAGE"
docker build --tag "$IMAGE" demo-app
kind load docker-image "$IMAGE" --name "$CLUSTER_NAME"

scripts/argocd-repo-secret.sh "$REPO_URL"

echo "applying ArgoCD applications for $REPO_URL"
sed "s|__REPO_URL__|$REPO_URL|g" deploy/argocd/apps/*.yaml | kubectl apply -f -

echo "waiting for ArgoCD to create the demo deployments"
for _ in $(seq 1 60); do
  if kubectl -n demo get deployment frontend >/dev/null 2>&1; then
    break
  fi
  sleep 5
done
kubectl -n demo wait deployment --all --for=condition=Available --timeout=5m
echo "applying least-privilege agent RBAC"
kubectl apply -f deploy/rbac/agent-rbac.yaml
kubectl -n demo get pods
