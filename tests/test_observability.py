import json
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from agent import metrics
from api import main

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_metrics_endpoint_exposes_agent_metrics():
    metrics.record_incident_status("investigating")
    metrics.record_tool_call("list_pods")
    metrics.record_rca_metrics(
        model="test-model",
        duration_seconds=18.5,
        prompt_tokens=1200,
        completion_tokens=300,
        cost_usd=0.0005,
    )
    response = TestClient(main.app).get("/metrics")
    assert response.status_code == 200
    body = response.text
    for metric_name in (
        "incidents_total",
        "rca_duration_seconds",
        "llm_tokens_total",
        "llm_cost_usd_total",
        "tool_calls_total",
    ):
        assert metric_name in body


def test_grafana_dashboard_json_and_configmap_are_valid():
    raw_path = REPO_ROOT / "deploy/monitoring/dashboards/incident-agent-dashboard.json"
    cm_path = REPO_ROOT / "deploy/monitoring/rules/agent-dashboard-configmap.yaml"

    dashboard = json.loads(raw_path.read_text())
    cm = yaml.safe_load(cm_path.read_text())
    cm_dashboard = json.loads(cm["data"]["incident-agent-dashboard.json"])

    assert dashboard == cm_dashboard
    assert cm["metadata"]["labels"]["grafana_dashboard"] == "1"
    raw_text = raw_path.read_text()
    for metric_name in (
        "incidents_total",
        "rca_duration_seconds",
        "llm_tokens_total",
        "llm_cost_usd_total",
        "tool_calls_total",
    ):
        assert metric_name in raw_text


def test_ci_workflow_yaml_is_valid():
    workflow = yaml.safe_load((REPO_ROOT / ".github/workflows/ci.yml").read_text())
    assert {"lint-and-test", "secret-scan", "eval-openai", "build-images"} <= set(workflow["jobs"].keys())
    assert (REPO_ROOT / ".gitleaks.toml").exists()
