"""Shared state shape for the LangGraph incident workflow.

Every field is plain JSON-serializable data so PostgresSaver checkpoints stay simple.
"""

from typing import Any, TypedDict


class IncidentState(TypedDict, total=False):
    incident_id: int
    alert: dict[str, Any]
    triage: dict[str, Any]
    messages: list[dict[str, Any]]
    iterations: int
    tool_calls_count: int
    prompt_tokens: int
    completion_tokens: int
    rca: dict[str, Any]
    approval: dict[str, Any]
    remediation: dict[str, Any]
    verification: dict[str, Any]
    postmortem: str
