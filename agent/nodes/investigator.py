"""Investigator node: runs the read-only ReAct tool loop and records every tool call live."""

import logging
from typing import Any

from langchain_core.messages import messages_to_dict

from agent import db, events, metrics
from agent.config import get_settings
from agent.guardrails import UsageTracker
from agent.investigator import investigate
from agent.llm import make_llm
from agent.nodes import IncidentState
from agent.schemas import Alert, TriageResult
from agent.tools import INVESTIGATION_TOOLS

logger = logging.getLogger(__name__)


def investigator_node(state: IncidentState) -> dict[str, Any]:
    settings = get_settings()
    incident_id = state["incident_id"]
    alert = Alert(**state["alert"])
    triage = TriageResult(**state["triage"]) if state.get("triage") else None
    usage = UsageTracker(
        max_tokens=settings.max_tokens_per_incident,
        prompt_tokens=state.get("prompt_tokens", 0),
        completion_tokens=state.get("completion_tokens", 0),
    )

    def on_tool_call(step: int, tool: str, args: dict[str, Any], output: str, duration_ms: int) -> None:
        db.add_tool_call(incident_id, step, tool, args, output, duration_ms)
        metrics.record_tool_call(tool)
        events.publish(incident_id, f"tool_call:{step}")

    result = investigate(
        alert=alert,
        llm=make_llm(settings),
        tools=INVESTIGATION_TOOLS,
        usage=usage,
        on_tool_call=on_tool_call,
        max_iterations=settings.max_iterations,
        triage=triage,
    )
    logger.info("incident %d investigation stopped: %s", incident_id, result.stop_reason)
    return {
        "messages": messages_to_dict(result.messages),
        "iterations": result.iterations,
        "tool_calls_count": result.tool_calls,
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
    }
