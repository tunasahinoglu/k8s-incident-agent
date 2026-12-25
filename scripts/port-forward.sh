#!/usr/bin/env bash
# Opens the lab UIs on localhost. Stop with Ctrl-C.
set -euo pipefail

kubectl -n argocd port-forward svc/argocd-server 8080:80 >/dev/null &
kubectl -n monitoring port-forward svc/kps-prometheus 9090:9090 >/dev/null &
kubectl -n monitoring port-forward svc/kps-alertmanager 9093:9093 >/dev/null &
if kubectl -n monitoring get svc kps-grafana >/dev/null 2>&1; then
  kubectl -n monitoring port-forward svc/kps-grafana 3000:80 >/dev/null &
fi
trap 'kill $(jobs -p) 2>/dev/null' EXIT

password="$(kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 --decode)"
echo "ArgoCD:       http://localhost:8080  (user: admin, password: $password)"
echo "Prometheus:   http://localhost:9090"
echo "Alertmanager: http://localhost:9093"
if kubectl -n monitoring get svc kps-grafana >/dev/null 2>&1; then
  echo "Grafana:      http://localhost:3000  (user: admin, password: admin-lab-only)"
fi
echo "press Ctrl-C to stop"
wait
