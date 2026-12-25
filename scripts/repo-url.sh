#!/usr/bin/env bash
# Prints the SSH URL of this repo's origin remote, which is what ArgoCD clones.
# https://github.com/user/repo.git -> git@github.com:user/repo.git
set -euo pipefail

origin="$(git remote get-url origin)"
echo "$origin" | sed -E 's#^https://github.com/#git@github.com:#'
