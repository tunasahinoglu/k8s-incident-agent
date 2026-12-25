"""Postmortem draft generation and past-incident indexing for RAG."""

import logging

import httpx
import psycopg

from agent import db
from agent.embeddings import embed_text
from agent.schemas import RCA, Alert, ApprovalDecision, ExecutionResult, VerificationResult

logger = logging.getLogger(__name__)


def build_postmortem(
    incident_id: int,
    alert: Alert,
    rca: RCA,
    approval: ApprovalDecision | None,
    remediation: ExecutionResult | None,
    verification: VerificationResult | None,
) -> str:
    evidence_lines = "\n".join(
        f"- {item.observation}" + (f" (tool call #{item.tool_call})" if item.tool_call else "")
        for item in rca.evidence
    )
    follow_ups = rca.next_checks or [
        "Review deployment resource limits or configuration checks in CI.",
        "Add a regression test or alert threshold review if needed.",
    ]
    follow_up_lines = "\n".join(f"- {item}" for item in follow_ups)

    action_text = remediation.summary if remediation else "No automated action executed."
    comment_line = f"\n- **Reviewer comment:** {approval.comment}" if approval and approval.comment else ""
    verify_lines = (
        "\n".join(f"- {check}" for check in verification.checks) if verification else "- Not verified."
    )

    return (
        f"# Postmortem: Incident #{incident_id} - {alert.name} ({alert.service})\n\n"
        f"## Summary\n{rca.summary}\n\n"
        f"- **Alert:** `{alert.name}` (severity: `{alert.severity}`, started: `{alert.starts_at}`)\n"
        f"- **Category:** `{rca.root_cause_category}` (confidence: `{rca.confidence}`)\n"
        f"- **Blast radius:** {rca.blast_radius}\n"
        f"- **Suspected change:** {rca.suspected_change or 'None identified'}\n\n"
        f"## Root cause\n{rca.root_cause_explanation}\n\n"
        f"## Key evidence\n{evidence_lines or '- None recorded'}\n\n"
        f"## Remediation\n- **Action:** {action_text}{comment_line}\n\n"
        f"## Verification\n{verify_lines}\n\n"
        f"## Follow-up items\n{follow_up_lines}\n"
    )


def index_past_incident(
    incident_id: int, alert: Alert, rca: RCA, remediation: ExecutionResult | None
) -> None:
    """Store a resolved incident's embedding so future `search_past_incidents` calls find it."""
    action_taken = remediation.summary if remediation else "manual resolution"
    text = (
        f"{alert.name} on {alert.service} ({rca.root_cause_category}): "
        f"{rca.summary} {rca.root_cause_explanation} Fixed by: {action_taken}"
    )
    try:
        vector = embed_text(text)
        db.save_past_incident(
            incident_id=incident_id,
            service=alert.service,
            alertname=alert.name,
            category=str(rca.root_cause_category),
            summary=rca.summary,
            root_cause=rca.root_cause_explanation,
            action_taken=action_taken,
            embedding=vector,
        )
    except (httpx.HTTPError, psycopg.Error) as exc:
        # Never fail a resolved incident because indexing was temporarily unavailable.
        logger.warning("could not index past incident %d: %s", incident_id, exc)
