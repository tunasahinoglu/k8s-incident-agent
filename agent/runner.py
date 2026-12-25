"""Starts and resumes the LangGraph incident workflow with Postgres checkpointing."""

import logging

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command

from agent import db, events, metrics
from agent.config import get_settings
from agent.graph import build_graph
from agent.guardrails import UsageTracker
from agent.schemas import ApprovalDecision

logger = logging.getLogger(__name__)


def format_error(exc: Exception) -> str:
    """Include the server response body when available (OpenAI SDK hides LM Studio 400 details)."""
    base = f"{type(exc).__name__}: {exc}"
    body = getattr(exc, "body", None)
    if body:
        return f"{base} - {body}"
    response = getattr(exc, "response", None)
    text = getattr(response, "text", None)
    if text:
        return f"{base} - {str(text)[:500]}"
    return base


def _thread_config(incident_id: int) -> dict:
    return {"configurable": {"thread_id": f"incident-{incident_id}"}}


def run_investigation(incident_id: int) -> None:
    """Run triage -> investigator -> rca until the graph pauses at human approval."""
    settings = get_settings()
    incident = db.get_incident(incident_id)
    if incident is None:
        return
    try:
        with PostgresSaver.from_conn_string(settings.database_url) as checkpointer:
            graph = build_graph(checkpointer)
            graph.invoke(
                {"incident_id": incident_id, "alert": incident["alert"]},
                config=_thread_config(incident_id),  # type: ignore[arg-type]
            )
    except Exception as exc:  # noqa: BLE001
        # Runs in a background task: record any crash so the incident never stays stuck.
        logger.exception("investigation of incident %d failed", incident_id)
        db.mark_failed(
            incident_id,
            format_error(exc),
            UsageTracker(settings.max_tokens_per_incident),
            0.0,
        )
        metrics.record_incident_status("failed")
        events.publish(incident_id, "failed")


def resume_after_approval(incident_id: int, decision: ApprovalDecision) -> None:
    """Resume a paused incident graph from its Postgres checkpoint after approve/reject."""
    settings = get_settings()
    try:
        with PostgresSaver.from_conn_string(settings.database_url) as checkpointer:
            graph = build_graph(checkpointer)
            graph.invoke(
                Command(resume=decision.model_dump(mode="json")),
                config=_thread_config(incident_id),  # type: ignore[arg-type]
            )
    except Exception as exc:  # noqa: BLE001
        logger.exception("remediation of incident %d failed", incident_id)
        incident = db.get_incident(incident_id) or {}
        usage = UsageTracker(
            settings.max_tokens_per_incident,
            prompt_tokens=incident.get("prompt_tokens", 0),
            completion_tokens=incident.get("completion_tokens", 0),
        )
        cost = usage.cost_usd(settings.llm_price_input_per_mtok, settings.llm_price_output_per_mtok)
        db.mark_failed(incident_id, format_error(exc), usage, cost)
        metrics.record_incident_status("failed")
        events.publish(incident_id, "failed")
