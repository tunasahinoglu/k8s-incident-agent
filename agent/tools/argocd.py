"""Read-only ArgoCD Application history tool for change correlation.

Reads the ArgoCD Application custom resource directly from Kubernetes instead of calling
the ArgoCD HTTP API, so no ArgoCD password or extra port-forward is needed.
"""

from typing import Any

from kubernetes.client.rest import ApiException
from langchain_core.tools import tool

from agent.config import get_settings
from agent.guardrails import clean_tool_output
from agent.k8s_auth import reader_clients

MAX_HISTORY = 6


def format_argocd_history(app: dict[str, Any]) -> str:
    name = app.get("metadata", {}).get("name", "unknown")
    status = app.get("status", {})
    sync = status.get("sync", {})
    health = status.get("health", {})
    lines = [
        f"ArgoCD Application {name}",
        f"Sync: {sync.get('status', 'Unknown')} (revision {str(sync.get('revision', '?'))[:10]})  "
        f"Health: {health.get('status', 'Unknown')}",
    ]
    op = status.get("operationState", {})
    if op:
        lines.append(
            f"Last operation: {op.get('phase', '?')} at {op.get('finishedAt') or op.get('startedAt', '?')} "
            f"- {op.get('message', '')}"
        )
    history = status.get("history") or []
    if not history:
        lines.append("Deploy history: none recorded")
        return "\n".join(lines)
    lines.append("Recent deploys (newest first):")
    for entry in reversed(history[-MAX_HISTORY:]):
        rev = str(entry.get("revision", "?"))[:10]
        deployed_at = entry.get("deployedAt", "?")
        source = entry.get("source", {})
        path = source.get("path", "")
        lines.append(f"  id={entry.get('id')}  deployed_at={deployed_at}  revision={rev}  path={path}")
    return "\n".join(lines)


@tool
def argocd_app_history(app_name: str = "") -> str:
    """Show ArgoCD sync status, health and recent Git deploy revisions for change correlation.
    Leave app_name empty to check the default demo-app application."""
    settings = get_settings()
    name = app_name.strip() or settings.argocd_app_name
    try:
        _, _, custom = reader_clients()
        app = custom.get_namespaced_custom_object(
            group="argoproj.io",
            version="v1alpha1",
            namespace=settings.argocd_namespace,
            plural="applications",
            name=name,
        )
    except ApiException as exc:
        return f"ArgoCD Application lookup failed (HTTP {exc.status}): {exc.reason}"
    except RuntimeError as exc:
        return f"ArgoCD lookup unavailable: {exc}"
    return clean_tool_output(format_argocd_history(app), settings.tool_output_max_chars)
