CLUSTER_NAME ?= incident-lab
SCENARIO ?=
MODEL ?=
MODE ?= offline
RUNS ?= 1
SCENARIOS ?=

.PHONY: help cluster-up deploy rbac fault reset down alerts ram port-forward status lint \
	db-up db-down db-reset seed-runbooks api test test-alert llm-check \
	eval eval-offline eval-live eval-compare secret-scan

help:
	@echo "make cluster-up            create kind cluster, install monitoring and ArgoCD"
	@echo "make deploy                build demo image, register repo in ArgoCD, deploy apps"
	@echo "make fault SCENARIO=oom    inject a fault (oom, bad-image, bad-config)"
	@echo "make reset                 sync the demo app back to Git"
	@echo "make alerts                list active alerts in Alertmanager"
	@echo "make ram                   show RAM used by the lab"
	@echo "make port-forward          open ArgoCD, Prometheus and Alertmanager on localhost"
	@echo "make status                show pods in the lab namespaces"
	@echo "make down                  delete the kind cluster"
	@echo ""
	@echo "Agent:"
	@echo "make rbac                  apply separate reader and executor RBAC in the cluster"
	@echo "make db-up                 start Postgres for the agent (docker compose)"
	@echo "make db-down               stop Postgres, keep the data"
	@echo "make db-reset              stop Postgres and delete its data"
	@echo "make seed-runbooks         embed runbooks/*.md into pgvector"
	@echo "make llm-check             check tool calling and RCA output of the configured model"
	@echo "make api                   run the agent API and UI on http://localhost:8000"
	@echo "make test-alert            send a fake alert to the agent webhook"
	@echo "make test                  run the unit tests"
	@echo ""
	@echo "Evaluation:"
	@echo "make eval MODEL=...        run eval (MODE=offline|live, RUNS=1, SCENARIOS=a,b)"
	@echo "make eval-offline          run offline replay eval across all 10 scenarios"
	@echo "make eval-live             run live cluster eval (reset -> inject -> RCA -> reset)"
	@echo "make eval-compare          build model comparison table in eval/reports/comparison.md"
	@echo "make secret-scan           scan repo and git history for secrets with gitleaks"

cluster-up:
	CLUSTER_NAME=$(CLUSTER_NAME) scripts/cluster-up.sh

deploy:
	CLUSTER_NAME=$(CLUSTER_NAME) scripts/deploy.sh

rbac:
	kubectl apply -f deploy/rbac/agent-rbac.yaml

fault:
	@test -n "$(SCENARIO)" || (echo "usage: make fault SCENARIO=oom" && exit 1)
	@test -x "faults/$(SCENARIO).sh" || (echo "unknown scenario: $(SCENARIO)" && ls faults && exit 1)
	faults/$(SCENARIO).sh

reset:
	faults/reset.sh

alerts:
	@scripts/alerts.sh

ram:
	@CLUSTER_NAME=$(CLUSTER_NAME) scripts/ram-usage.sh

port-forward:
	scripts/port-forward.sh

status:
	kubectl get pods -n demo
	kubectl get pods -n monitoring
	kubectl get pods -n argocd
	kubectl get applications -n argocd

lint:
	helm lint deploy/helm/demo-app
	bash -n scripts/*.sh faults/*.sh
	@if command -v shellcheck >/dev/null 2>&1; then shellcheck scripts/*.sh faults/*.sh; else echo "shellcheck not installed, skipping"; fi
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy agent api eval

db-up:
	docker compose up -d --wait db

db-down:
	docker compose stop db

db-reset:
	docker compose down --volumes

seed-runbooks:
	scripts/seed-runbooks.sh

llm-check:
	uv run --env-file .env python -m agent.check_llm

api:
	# Bind 0.0.0.0 so Alertmanager inside kind can reach host.docker.internal:8000.
	uv run --env-file .env uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload

test:
	uv run pytest -q

test-alert:
	scripts/test-alert.sh

eval:
	uv run --env-file .env python -m eval.runner --mode $(MODE) --runs $(RUNS) \
		$(if $(MODEL),--model $(MODEL),) $(if $(SCENARIOS),--scenarios $(SCENARIOS),)

eval-offline:
	$(MAKE) eval MODE=offline

eval-live:
	$(MAKE) eval MODE=live

eval-compare:
	uv run python -m eval.compare

secret-scan:
	scripts/secret-scan.sh

down:
	CLUSTER_NAME=$(CLUSTER_NAME) scripts/cluster-down.sh
