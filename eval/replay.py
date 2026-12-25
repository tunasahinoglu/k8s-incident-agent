"""Offline replay tools backed by JSON fixtures, plus a recorder for capturing live outputs."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool, tool

from agent.tools.rag import RUNBOOKS_DIR, chunk_markdown

FIXTURES_DIR = Path(__file__).parent / "fixtures"
WORD_RE = re.compile(r"[a-z0-9_-]{3,}")


def load_fixture(scenario_id: str, fixtures_dir: Path = FIXTURES_DIR) -> dict[str, Any]:
    path = fixtures_dir / f"{scenario_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Fixture not found: {path}. Record it or add it under eval/fixtures/.")
    return json.loads(path.read_text())


def _lookup(table: Any, key: str = "") -> str:
    if isinstance(table, str):
        return table
    if not isinstance(table, dict):
        return "No fixture data available."
    clean = key.strip()
    if clean in table:
        return str(table[clean])
    # Allow partial match when the model passes a pod/service prefix.
    for candidate, value in table.items():
        if candidate != "_default" and clean and (clean in candidate or candidate in clean):
            return str(value)
    return str(table.get("_default", f"No fixture data for '{clean}'."))


def _offline_runbook_search(query: str, directory: Path = RUNBOOKS_DIR, limit: int = 3) -> str:
    """Keyword overlap search over runbooks/*.md so offline replay needs no Postgres or embeddings."""
    query_words = set(WORD_RE.findall(query.lower()))
    scored: list[tuple[int, str, str, str]] = []
    for path in sorted(directory.glob("*.md")):
        for source, heading, content in chunk_markdown(path.name, path.read_text()):
            chunk_words = set(WORD_RE.findall(f"{heading} {content}".lower()))
            overlap = len(query_words & chunk_words)
            if overlap > 0:
                scored.append((overlap, source, heading, content))
    scored.sort(key=lambda item: -item[0])
    if not scored:
        return "No matching runbooks found."
    return "\n\n---\n\n".join(
        f"[{source} - {heading}]\n{content}" for _, source, heading, content in scored[:limit]
    )


def build_replay_tools(fixture: dict[str, Any]) -> list[BaseTool]:
    """Return deterministic versions of all 10 investigation tools for offline evaluation."""
    data = fixture.get("tools", {})

    @tool
    def list_pods() -> str:
        """List all pods in the namespace with ready count, status, restarts and age."""
        return _lookup(data.get("list_pods", "No pods found"))

    @tool
    def describe_pod(pod_name: str) -> str:
        """Summarized description of one pod: state, last crash reason, env vars, resources, probes."""
        return _lookup(data.get("describe_pod", {}), pod_name)

    @tool
    def get_pod_logs(pod_name: str, tail_lines: int = 100, previous: bool = False) -> str:
        """Last log lines of a pod (max 100). Set previous=true to read the logs of the crashed container."""
        return _lookup(data.get("get_pod_logs", {}), pod_name)

    @tool
    def get_events(object_name: str = "") -> str:
        """Recent Kubernetes events, newest first. Pass a pod or deployment name to filter."""
        raw = _lookup(data.get("get_events", "No events found"))
        if not object_name.strip():
            return raw
        filtered = [line for line in raw.splitlines() if object_name.strip() in line]
        return "\n".join(filtered) if filtered else raw

    @tool
    def get_deployment(name: str) -> str:
        """Deployment status, current revision, change cause, containers, env vars and resource limits."""
        return _lookup(data.get("get_deployment", {}), name)

    @tool
    def rollout_history(deployment_name: str) -> str:
        """Revisions of a deployment with creation time and what changed (image, env, limits) between them."""
        return _lookup(data.get("rollout_history", {}), deployment_name)

    @tool
    def query_prometheus(promql: str, minutes: int = 0) -> str:
        """Run a PromQL query. minutes=0 returns the current value. minutes=N returns last/min/max."""
        return _lookup(data.get("query_prometheus", {}), promql)

    @tool
    def argocd_app_history(app_name: str = "") -> str:
        """Show ArgoCD sync status, health and recent Git deploy revisions for change correlation."""
        return _lookup(data.get("argocd_app_history", "No ArgoCD history available."), app_name)

    @tool
    def search_runbooks(query: str) -> str:
        """Search operational runbooks for diagnosis steps and safe remediations matching the symptoms."""
        if "search_runbooks" in data:
            return _lookup(data["search_runbooks"], query)
        return _offline_runbook_search(query)

    @tool
    def search_past_incidents(query: str) -> str:
        """Search previously resolved incidents with similar symptoms, root causes and fixes."""
        return _lookup(data.get("search_past_incidents", "No similar past incidents recorded yet."), query)

    return [
        list_pods,
        describe_pod,
        get_pod_logs,
        get_events,
        get_deployment,
        rollout_history,
        query_prometheus,
        argocd_app_history,
        search_runbooks,
        search_past_incidents,
    ]


KEYED_TOOLS = {
    "describe_pod": "pod_name",
    "get_pod_logs": "pod_name",
    "get_deployment": "name",
    "rollout_history": "deployment_name",
    "query_prometheus": "promql",
}


class FixtureRecorder:
    """Captures live tool outputs during a live eval run and writes them as an offline fixture."""

    def __init__(self, scenario_id: str) -> None:
        self.scenario_id = scenario_id
        self.tools: dict[str, Any] = {}

    def record(self, tool_name: str, args: dict[str, Any], output: str) -> None:
        key_arg = KEYED_TOOLS.get(tool_name)
        if key_arg is None:
            self.tools[tool_name] = output
            return
        bucket = self.tools.setdefault(tool_name, {})
        key = str(args.get(key_arg, "_default"))
        bucket[key] = output
        bucket.setdefault("_default", output)

    def save(self, fixtures_dir: Path = FIXTURES_DIR) -> Path:
        fixtures_dir.mkdir(parents=True, exist_ok=True)
        path = fixtures_dir / f"{self.scenario_id}.json"
        payload = {
            "scenario_id": self.scenario_id,
            "recorded_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tools": self.tools,
        }
        path.write_text(json.dumps(payload, indent=2) + "\n")
        return path
