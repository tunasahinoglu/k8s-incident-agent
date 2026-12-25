#!/usr/bin/env bash
# Scans the repository and full git history for leaked secrets using gitleaks.
# Uses local `gitleaks` if installed, otherwise falls back to the official Docker image.
set -euo pipefail
cd "$(dirname "$0")/.."

if command -v gitleaks >/dev/null 2>&1; then
  gitleaks detect --source . --config .gitleaks.toml --verbose
elif command -v docker >/dev/null 2>&1; then
  docker run --rm -v "$PWD:/repo" zricethezav/gitleaks:latest \
    detect --source /repo --config /repo/.gitleaks.toml --verbose
else
  echo "Neither gitleaks nor docker is installed. Install gitleaks: brew install gitleaks" >&2
  exit 1
fi
