"""RCA node: converts investigation messages into a validated RCA and saves it."""

import logging
from typing import Any

from langchain_core.messages import messages_from_dict

from agent import db, events, metrics
from agent.config import get_settings
from agent.guardrails import UsageTracker
from agent.llm import make_llm
from agent.nodes import IncidentState
from agent.rca import write_rca

logger = logging.getLogger(__name__)


def rca_node(state: IncidentState) -> dict[str, Any]:
    settings = get_settings()
    incident_id = state["incident_id"]
    usage = UsageTracker(
        max_tokens=settings.max_tokens_per_incident,
        prompt_tokens=state.get("prompt_tokens", 0),
        completion_tokens=state.get("completion_tokens", 0),
    )
    messages = messages_from_dict(state["messages"])
    rca = write_rca(make_llm(settings), messages, usage, state.get("tool_calls_count", 0))
    cost = usage.cost_usd(settings.llm_price_input_per_mtok, settings.llm_price_output_per_mtok)
    db.save_rca(incident_id, rca, usage, cost, state.get("iterations", 0))
    saved = db.get_incident(incident_id)
    duration = saved["rca_seconds"] if saved else None
    metrics.record_rca_metrics(
        model=settings.llm_model,
        duration_seconds=float(duration) if duration is not None else None,
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        cost_usd=cost,
    )
    metrics.record_incident_status("awaiting_approval")
    events.publish(incident_id, "awaiting_approval")
    logger.info("incident %d RCA saved (%s)", incident_id, rca.root_cause_category)
    return {
        "rca": rca.model_dump(mode="json"),
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
    }
