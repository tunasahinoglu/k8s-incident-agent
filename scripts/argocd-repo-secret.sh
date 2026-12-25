#!/usr/bin/env bash
# Registers the read-only deploy key in ArgoCD as a repository credential.
# The key itself stays in .secrets/ (gitignored) and only lives in the cluster as a Secret.
set -euo pipefail
cd "$(dirname "$0")/.."

REPO_URL="${1:-$(scripts/repo-url.sh)}"
KEY_FILE="${ARGOCD_DEPLOY_KEY:-.secrets/argocd-deploy-key}"

if [[ ! -f "$KEY_FILE" ]]; then
  echo "deploy key not found at $KEY_FILE" >&2
  echo "create one with ssh-keygen and add the public key to GitHub Deploy keys (see README.md)" >&2
  exit 1
fi

kubectl -n argocd create secret generic repo-k8s-incident-agent \
  --from-literal=type=git \
  --from-literal=url="$REPO_URL" \
  --from-file=sshPrivateKey="$KEY_FILE" \
  --dry-run=client --output yaml \
  | kubectl label --local --filename - argocd.argoproj.io/secret-type=repository --output yaml \
  | kubectl apply --filename -
