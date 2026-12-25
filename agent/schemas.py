"""Data shapes shared by the agent, the database and the UI."""

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class RootCauseCategory(StrEnum):
    """Fixed list so the evaluation can score root causes exactly."""

    resource_limit_exceeded = "resource_limit_exceeded"
    image_pull_failure = "image_pull_failure"
    misconfiguration = "misconfiguration"
    missing_secret = "missing_secret"
    probe_failure = "probe_failure"
    dependency_unavailable = "dependency_unavailable"
    performance_degradation = "performance_degradation"
    resource_starvation = "resource_starvation"
    scheduling_failure = "scheduling_failure"
    unknown = "unknown"


class Confidence(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"


class ActionType(StrEnum):
    """The only actions the agent may ever propose. The executor accepts nothing else."""

    rollback_deployment = "rollback_deployment"
    restart_deployment = "restart_deployment"
    scale_deployment = "scale_deployment"
    patch_resource_limits = "patch_resource_limits"
    manual_investigation = "manual_investigation"


EXECUTABLE_ACTIONS = {
    ActionType.rollback_deployment,
    ActionType.restart_deployment,
    ActionType.scale_deployment,
    ActionType.patch_resource_limits,
}


class TriageResult(BaseModel):
    problem_type: str = Field(
        description="Short category like pod_crash, image_pull, http_errors, latency, scheduling."
    )
    target_service: str = Field(description="Most likely affected service or deployment name.")
    severity: Literal["low", "medium", "high", "critical"]
    initial_focus: str = Field(
        description="One or two sentences on what the investigator should check first."
    )


class Evidence(BaseModel):
    observation: str = Field(description="One fact you saw in a tool result.")
    tool_call: int | None = Field(description="Number N of the '[call N]' that showed it, or null.")


class RecommendedAction(BaseModel):
    action: ActionType
    deployment: str | None = Field(description="Deployment name the action applies to, or null.")
    reason: str
    replicas: int | None = Field(
        default=None, description="Target replica count (only for scale_deployment)."
    )
    memory_limit: str | None = Field(
        default=None, description="New memory limit like '256Mi' (only for patch_resource_limits)."
    )
    cpu_limit: str | None = Field(
        default=None, description="New CPU limit like '500m' (only for patch_resource_limits)."
    )
    revision: int | None = Field(
        default=None, description="Optional revision number (only for rollback_deployment)."
    )


class RCA(BaseModel):
    summary: str = Field(description="One or two sentences for an on-call engineer.")
    root_cause_category: RootCauseCategory
    root_cause_explanation: str = Field(description="Why it happened, in a short paragraph.")
    confidence: Confidence
    evidence: list[Evidence]
    suspected_change: str | None = Field(
        description="The deploy or config change that likely triggered it (revision, time), or null."
    )
    blast_radius: str = Field(description="Which services and users are affected.")
    recommended_actions: list[RecommendedAction]
    next_checks: list[str] = Field(
        description="What a human should check next. Required when the category is unknown."
    )


class ApprovalDecision(BaseModel):
    decision: Literal["approve", "reject"]
    action_index: int = 0
    comment: str = ""


class ExecutionResult(BaseModel):
    action: ActionType
    deployment: str
    ok: bool
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class VerificationResult(BaseModel):
    recovered: bool
    summary: str
    checks: list[str]


class Alert(BaseModel):
    name: str
    service: str
    namespace: str
    severity: str
    summary: str
    description: str
    starts_at: str
    labels: dict[str, str]

    @property
    def fingerprint(self) -> str:
        """One open incident per (alertname, service)."""
        return f"{self.name}/{self.service}"

    @classmethod
    def from_alertmanager(cls, raw: dict) -> "Alert":
        labels = raw.get("labels", {})
        annotations = raw.get("annotations", {})
        return cls(
            name=labels.get("alertname", "unknown"),
            service=labels.get("service") or labels.get("deployment") or "unknown",
            namespace=labels.get("namespace", ""),
            severity=labels.get("severity", "unknown"),
            summary=annotations.get("summary", ""),
            description=annotations.get("description", ""),
            starts_at=raw.get("startsAt", ""),
            labels=labels,
        )
