"""Verifier node: confirms cluster recovery, writes the postmortem draft and indexes the incident."""

import logging
from typing import Any

from agent import db, events, metrics
from agent.nodes import IncidentState
from agent.postmortem import build_postmortem, index_past_incident
from agent.schemas import RCA, Alert, ApprovalDecision, ExecutionResult
from agent.verifier import verify_recovery

logger = logging.getLogger(__name__)


def verifier_node(state: IncidentState) -> dict[str, Any]:
    incident_id = state["incident_id"]
    alert = Alert(**state["alert"])
    rca = RCA(**state["rca"])
    approval = ApprovalDecision(**state["approval"]) if state.get("approval") else None
    remediation = ExecutionResult(**state["remediation"])

    verification = verify_recovery(alert, remediation.deployment)
    db.save_verification(incident_id, verification)
    metrics.record_incident_status("resolved" if verification.recovered else "failed")

    postmortem = build_postmortem(incident_id, alert, rca, approval, remediation, verification)
    db.save_postmortem(incident_id, postmortem)

    if verification.recovered:
        index_past_incident(incident_id, alert, rca, remediation)

    events.publish(incident_id, "verified")
    logger.info("incident %d verification recovered=%s", incident_id, verification.recovered)
    return {
        "verification": verification.model_dump(mode="json"),
        "postmortem": postmortem,
    }
