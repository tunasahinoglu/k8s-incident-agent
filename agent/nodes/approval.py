"""Approval node: pauses the graph with LangGraph interrupt until a human responds in the UI."""

import logging
from typing import Any

from langgraph.types import interrupt

from agent import db, events, metrics
from agent.nodes import IncidentState
from agent.schemas import ApprovalDecision

logger = logging.getLogger(__name__)


def approval_node(state: IncidentState) -> dict[str, Any]:
    incident_id = state["incident_id"]
    rca = state.get("rca") or {}
    payload = interrupt(
        {
            "incident_id": incident_id,
            "recommended_actions": rca.get("recommended_actions", []),
        }
    )
    decision = ApprovalDecision.model_validate(payload)
    db.save_approval(incident_id, decision)
    metrics.record_incident_status("remediating" if decision.decision == "approve" else "rejected")
    events.publish(incident_id, f"approval:{decision.decision}")
    logger.info("incident %d human decision: %s", incident_id, decision.decision)
    return {"approval": decision.model_dump(mode="json")}
