#!/usr/bin/env bash
# Deletes the kind cluster. Only touches the lab cluster, nothing else.
set -euo pipefail

CLUSTER_NAME="${CLUSTER_NAME:-incident-lab}"
kind delete cluster --name "$CLUSTER_NAME"
