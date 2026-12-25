#!/usr/bin/env bash
# Chunks runbooks/*.md, embeds them with LM Studio and stores them in Postgres (pgvector).
set -euo pipefail
cd "$(dirname "$0")/.."

uv run --env-file .env python -m agent.tools.rag
