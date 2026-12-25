"""Executor node: runs the single human-approved allowlisted action."""

import logging
from typing import Any

from agent import db, events, metrics
from agent.executor import execute_action
from agent.nodes import IncidentState
from agent.schemas import RCA, ActionType, ApprovalDecision, ExecutionResult

logger = logging.getLogger(__name__)


def executor_node(state: IncidentState) -> dict[str, Any]:
    incident_id = state["incident_id"]
    rca = RCA(**state["rca"])
    approval = ApprovalDecision(**state["approval"])

    if not 0 <= approval.action_index < len(rca.recommended_actions):
        result = ExecutionResult(
            action=ActionType.manual_investigation,
            deployment="",
            ok=False,
            summary=f"Invalid action index {approval.action_index}.",
        )
    else:
        action = rca.recommended_actions[approval.action_index]
        result = execute_action(action)

    db.save_remediation(incident_id, result)
    if not result.ok:
        db.set_status(incident_id, "failed")
        metrics.record_incident_status("failed")
    events.publish(incident_id, "remediation_done")
    logger.info("incident %d executor result: ok=%s (%s)", incident_id, result.ok, result.summary)
    return {"remediation": result.model_dump(mode="json")}
