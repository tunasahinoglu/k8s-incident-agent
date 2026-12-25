#!/usr/bin/env bash
# Shows how much RAM the lab uses: the whole kind node, then a per-namespace split.
set -euo pipefail

CLUSTER_NAME="${CLUSTER_NAME:-incident-lab}"
PROMETHEUS="/api/v1/namespaces/monitoring/services/kps-prometheus:9090/proxy"

echo "kind node container (everything inside the cluster):"
docker stats --no-stream --format "  {{.Name}}: {{.MemUsage}}" "$CLUSTER_NAME-control-plane"

echo
echo "working set memory per namespace (from Prometheus):"
# Going through the API server proxy avoids needing a port-forward.
kubectl get --raw "$PROMETHEUS/api/v1/query?query=sum%20by%20(namespace)%20(container_memory_working_set_bytes%7Bcontainer!%3D%22%22%7D)" \
  | python3 -c '
import json, sys
results = json.load(sys.stdin)["data"]["result"]
for item in sorted(results, key=lambda r: -float(r["value"][1])):
    mib = float(item["value"][1]) / 1024**2
    print("  " + item["metric"]["namespace"].ljust(20), "%7.0f MiB" % mib)
'
