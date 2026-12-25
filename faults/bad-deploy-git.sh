#!/usr/bin/env bash
# Scenario: real GitOps bad deploy via ArgoCD.
# Because this repo uses your GitHub main branch as ArgoCD's source of truth,
# this script edits values.yaml only and prints the exact git commands for you to commit and push.
# After ArgoCD syncs the bad commit, argocd_app_history shows the new revision SHA.
set -euo pipefail
cd "$(dirname "$0")/.."

VALUES="deploy/helm/demo-app/values.yaml"

if [[ "${1:-}" != "--apply" ]]; then
  echo "This scenario tests real GitOps change correlation through ArgoCD."
  echo "Run with --apply to edit $VALUES, then commit and push it yourself:"
  echo "  faults/bad-deploy-git.sh --apply"
  echo "  git add $VALUES && git commit -m 'bad deploy: wrong payment url' && git push"
  echo "To reset afterwards:"
  echo "  git revert --no-edit HEAD && git push"
  exit 0
fi

sed -i '' 's|PAYMENT_URL: http://payment:8000|PAYMENT_URL: http://payment-v2:8000|' "$VALUES"
echo "Updated $VALUES with a broken PAYMENT_URL."
echo "Next, commit and push so ArgoCD records a new revision:"
echo "  git add $VALUES && git commit -m 'bad deploy: point orders to payment-v2' && git push"
