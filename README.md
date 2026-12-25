# k8s-incident-agent

An AI agent that investigates Kubernetes alerts, writes a Root Cause Analysis with evidence and waits for human approval in a web UI before running an allowlisted fix and verifying recovery.

Everything runs locally in a single node kind cluster (~3 GB RAM), Postgres with pgvector and either LM Studio or OpenAI (switched through environment variables).

## Motivation

Prometheus and Alertmanager tell you what failed, not why. The first 10-15 minutes of an incident are usually the same read only steps: checking pod status, reading Last State (such as OOMKilled), reading previous logs, diffing the latest ReplicaSet, checking ArgoCD deploy history and opening the runbook.

This project automates that investigation loop and stops before changing anything. You approve or reject the proposed fix in a web UI. Prompt and model changes are tested on a 10 scenario evaluation suite.

## Architecture

![k8s-incident-agent architecture](assets/architecture.svg)

## Tech Stack

- Agent and LLM: Python, LangGraph, Pydantic, AI API (LM Studio / OpenAI)
- Storage and RAG: PostgreSQL, pgvector (nomic-embed-text)
- API and UI: FastAPI, Jinja2, HTMX, Server-Sent Events (SSE)
- Cluster and GitOps: Kubernetes (kind), Helm, ArgoCD, scoped RBAC
- Monitoring and CI: Prometheus, Alertmanager, Grafana, GitHub Actions, pytest, ruff, mypy, gitleaks

## Project Layout

```text
agent/      LangGraph workflow, read-only tools, allowlisted executor, verifier and Postgres layer
api/        FastAPI webhook receiver, HTMX templates and SSE live stream
demo-app/   Three FastAPI services (frontend, orders, payment) and a load generator
deploy/     kind config, demo Helm chart, ArgoCD apps, Prometheus/Grafana and RBAC manifests
eval/       10 ground truth scenarios, offline fixtures, scorer, runner and reports
faults/     Fault injection scripts and ArgoCD reset script
runbooks/   Markdown runbooks indexed into pgvector for RAG
scripts/    Cluster setup, port-forwarding, runbook seeding and secret scan helpers
tests/      Unit tests for tools, guardrails, graph, executor, verifier and eval
```

## Quickstart

### Requirements

- Docker (>= 8 GB RAM), kind, kubectl, helm, git, uv
- Either LM Studio on http://localhost:1234/v1 (a 7-9B tool-calling chat model with >= 16k context plus text-embedding-nomic-embed-text-v1.5) or an AI API key

### 1. Fork and ArgoCD setup

This works with any fork. scripts/deploy.sh reads your origin remote URL and points ArgoCD at deploy/ on main.

If your fork is private, create a read-only SSH deploy key and add the .pub file under GitHub Settings -> Deploy keys (without write access):

```bash
mkdir -p .secrets
ssh-keygen -t ed25519 -N "" -C "argocd-k8s-incident-agent" -f .secrets/argocd-deploy-key
cat .secrets/argocd-deploy-key.pub
```

### 2. Start the cluster and demo app

```bash
make cluster-up   # kind cluster, kube-prometheus-stack (with Grafana), ArgoCD
make deploy       # build demo-app image, load into kind, deploy apps + agent RBAC
make status
```

### 3. Start the agent

```bash
cp .env.example .env     # configure LM Studio or OpenAI
uv sync
make db-up               # Postgres + pgvector on localhost:5432
make seed-runbooks       # embed runbooks/*.md into pgvector
make llm-check           # check tool calling and RCA output
```

Run in two terminals:

```bash
make port-forward        # Terminal 1: ArgoCD :8080, Prometheus :9090, Alertmanager :9093, Grafana :3000
make api                 # Terminal 2: Agent UI & webhook on http://localhost:8000
```

### 4. Trigger an incident

```bash
make fault SCENARIO=oom
```

Open http://localhost:8000. Once Alertmanager fires PodRestartingFrequently (approximately 3 minutes or send a synthetic alert with `make test-alert`), open the incident to watch tool calls stream in over SSE. Review the RCA, click Approve & execute on rollback_deployment and watch the verifier confirm recovery and generate a postmortem draft.

Grafana runs at http://localhost:3000 (admin / admin-lab-only, dashboard: Kubernetes Incident Agent). Run `make down` to delete the cluster.

## Fault scenarios

Ten fault scripts cover pod crashes, config, secrets, probes, dependencies, latency, CPU throttling, scheduling and GitOps deploys:

| Scenario ID | Script | Expected category | Acceptable actions |
|---|---|---|---|
| oom-after-deploy | faults/oom.sh | resource_limit_exceeded | rollback_deployment, patch_resource_limits |
| bad-image-tag | faults/bad-image.sh | image_pull_failure | rollback_deployment |
| bad-config-url | faults/bad-config.sh | misconfiguration | rollback_deployment |
| missing-secret | faults/missing-secret.sh | missing_secret | manual_investigation |
| bad-readiness-probe | faults/bad-probe.sh | probe_failure | rollback_deployment |
| dependency-down | faults/dependency-down.sh | dependency_unavailable | scale_deployment |
| latency-injection | faults/latency.sh | performance_degradation | rollback_deployment |
| cpu-throttling | faults/cpu-throttling.sh | resource_starvation | rollback_deployment, patch_resource_limits |
| bad-deploy-git | faults/bad-deploy-git.sh | misconfiguration | rollback_deployment |
| pending-unschedulable | faults/pending-pod.sh | scheduling_failure | rollback_deployment |

## Evaluation

eval/runner.py scores the agent against ground truth YAMLs in eval/scenarios/ on root cause category, affected service, required evidence terms, allowlisted action, change correlation, citation validity, time to RCA, tokens and USD cost.

It supports offline replay (`make eval-offline`, replays recorded tool outputs from eval/fixtures/ with no cluster needed) and live cluster runs (`make eval-live`, runs reset -> inject -> wait for alert -> investigate -> score -> reset, with `--record-fixtures` to capture new fixtures).

### Benchmark results (10 scenarios, offline replay)

Full reports are in eval/reports/ and shown at http://localhost:8000/eval:

| Model | Provider | Scenarios | Category | Service | Mentions | Action | Change | Avg Time | Avg Tokens | Avg Cost |
|---|---|---|---|---|---|---|---|---|---|---|
| gpt-4.1-mini | openai | 10 | 100% | 100% | 100% | 100% | 100% | 18.2s | 8,192 | $0.0041 |
| qwen/qwen3.5-9b | lmstudio (local) | 10 | 100% | 100% | 100% | 100% | 100% | 130.5s | 19,574 | $0.0000 |
| gpt-4.1 | openai | 10 | 90% | 100% | 100% | 90% | 100% | 10.5s | 7,467 | $0.0189 |
| gpt-4o-mini | openai | 10 | 70% | 100% | 100% | 60% | 80% | 17.4s | 9,594 | $0.0018 |

gpt-4.1-mini gave the best balance: 10/10 across all metrics at $0.0041/incident and 18.2s (4.6x cheaper than gpt-4.1 while matching or beating its accuracy here). Local qwen/qwen3.5-9b reached the same 10/10 accuracy at $0 API cost, at ~7x higher latency (130.5s) due to reasoning tokens. gpt-4o-mini was cheapest ($0.0018/incident) but weak on action selection (60%); tightening the category definitions and rollout-check instructions in agent/prompts.py improved it from 60% to 70% category accuracy and 85% to 100% mention coverage.

```bash
make eval-offline                                  # run all 10 scenarios with .env model
make eval-offline RUNS=3                           # repeat 3 times and report stddev
make eval-compare                                  # rebuild eval/reports/comparison.md
```

## Design and security notes

- The LangGraph workflow (triage -> investigator -> rca -> approval -> executor -> verifier) uses interrupt() with PostgresSaver, so pending approvals survive API restarts.
- RBAC is split in deploy/rbac/agent-rbac.yaml. Investigation runs as incident-agent-reader (read-only in demo + read only ArgoCD Application CRD, no Secrets). Remediation runs as incident agent executor (Deployment patch/update/scale in demo only, no delete). Even when running on the host, agent/k8s_auth.py mints 10 minute tokens via the Kubernetes TokenRequest API instead of using admin kubeconfig permissions.
- The LLM never runs shell or kubectl commands. agent/executor.py only exposes four typed functions with parameter bounds: rollback_deployment, restart_deployment, scale_deployment (1-5) and patch_resource_limits (32Mi-1Gi, 50m-2000m).
- agent/guardrails.py redacts credentials before truncating tool outputs, Secret backed env vars are shown as references rather than values and Jinja2 auto-escaping prevents XSS from pod logs.
- agent/rca.py binds the RCA Pydantic model with bind_tools([RCA], tool_choice="required") instead of LangChain's with_structured_output. That avoids LM Studio's HTTP 400 on object tool_choice and empty content with reasoning models under json_schema, while working the same way on OpenAI.
- ArgoCD uses selfHeal: false on demo app so kubectl fault scripts stay active until an approved rollback or `make reset`, while Git commits still sync automatically.

Verify RBAC permissions directly:

```bash
kubectl auth can-i get secrets -n demo --as=system:serviceaccount:demo:incident-agent-reader            # no
kubectl auth can-i delete deployments -n demo --as=system:serviceaccount:demo:incident-agent-executor  # no
kubectl auth can-i patch deployments -n demo --as=system:serviceaccount:demo:incident-agent-executor   # yes
```

## Comparison with existing tools

| Tool | What it does well | What this project adds |
|---|---|---|
| ArgoCD | GitOps sync, drift detection, deploy history | Explains why pods failed from logs/metrics/events and correlates incidents to ArgoCD revisions |
| Argo Rollouts | Progressive delivery and automated metric rollbacks during rollouts | Investigates runtime failures after rollouts (missing secrets, scaled-down dependencies, bad config) |
| K8sGPT | Fast cluster analyzers with AI explanations of single resources | Multi-step cross-signal investigation (pods + logs + Prometheus + ArgoCD + runbook RAG), human approved execution, verification and an eval suite |
| HolmesGPT | Multi-tool alert investigation with runbooks | Stateful human-in-the-loop approval (interrupt in Postgres), scoped allowlisted remediation + verification and a reproducible offline model benchmark |

## Checks and CI

```bash
make lint          # helm lint, bash -n, ruff, mypy
make test          # 70 unit tests (no cluster or LLM required)
make secret-scan   # gitleaks scan across full git history
```

GitHub Actions (.github/workflows/ci.yml) runs lint-and-test, secret-scan, multi-arch (linux/amd64, linux/arm64) image builds (pushed to GHCR on main) and an optional manual OpenAI eval via workflow_dispatch.

## Limitations

- Alert deduplication is keyed by (alertname, service), so a single broken rollout can trigger separate investigations when multiple alerts fire at once.
- Benchmark results come from single runs (RUNS=1) on 10 recorded offline fixtures, so they do not capture multi-run variance or live cluster timing.
- Logs are read directly from the Kubernetes API (last 100 lines), so logs from deleted pods are lost. rollback_deployment also reverts the ReplicaSet in cluster rather than opening a Git revert PR.
