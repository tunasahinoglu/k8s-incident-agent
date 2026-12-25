"""Triage node: one quick LLM call to classify the alert and set the initial focus."""

import logging
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import ValidationError

from agent import db, events
from agent.config import get_settings
from agent.guardrails import UsageTracker
from agent.llm import make_llm
from agent.nodes import IncidentState
from agent.prompts import TRIAGE_SYSTEM, triage_prompt
from agent.schemas import Alert, TriageResult

logger = logging.getLogger(__name__)


def fallback_triage(alert: Alert) -> TriageResult:
    severity = alert.severity if alert.severity in {"low", "medium", "high", "critical"} else "medium"
    return TriageResult(
        problem_type=alert.name,
        target_service=alert.service,
        severity=severity,  # type: ignore[arg-type]
        initial_focus=f"Inspect pods, events, logs and rollout history for {alert.service}.",
    )


def run_triage(alert: Alert, llm: BaseChatModel, usage: UsageTracker) -> TriageResult:
    triage_llm = llm.bind_tools([TriageResult], tool_choice="required")
    reply = triage_llm.invoke([SystemMessage(TRIAGE_SYSTEM), HumanMessage(triage_prompt(alert))])
    usage.add(reply)
    if not reply.tool_calls:
        return fallback_triage(alert)
    try:
        return TriageResult.model_validate(reply.tool_calls[0]["args"])
    except ValidationError:
        return fallback_triage(alert)


def triage_node(state: IncidentState) -> dict[str, Any]:
    settings = get_settings()
    alert = Alert(**state["alert"])
    usage = UsageTracker(
        max_tokens=settings.max_tokens_per_incident,
        prompt_tokens=state.get("prompt_tokens", 0),
        completion_tokens=state.get("completion_tokens", 0),
    )
    triage = run_triage(alert, make_llm(settings), usage)
    db.save_triage(state["incident_id"], triage)
    events.publish(state["incident_id"], "triage")
    logger.info(
        "incident %d triaged as %s (%s)", state["incident_id"], triage.problem_type, triage.target_service
    )
    return {
        "triage": triage.model_dump(mode="json"),
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
    }
