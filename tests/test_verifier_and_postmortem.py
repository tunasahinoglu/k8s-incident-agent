from datetime import UTC, datetime

import httpx
from kubernetes import client

from agent import postmortem, verifier
from agent.schemas import (
    RCA,
    ActionType,
    Alert,
    ApprovalDecision,
    Confidence,
    Evidence,
    ExecutionResult,
    RecommendedAction,
    RootCauseCategory,
    VerificationResult,
)


def _alert(name: str = "PodRestartingFrequently") -> Alert:
    return Alert(
        name=name,
        service="payment",
        namespace="demo",
        severity="warning",
        summary="payment is restarting",
        description="details",
        starts_at="2026-12-17T18:47:43Z",
        labels={},
    )


def test_deployment_is_healthy():
    healthy = client.V1Deployment(
        metadata=client.V1ObjectMeta(name="payment", generation=3),
        spec=client.V1DeploymentSpec(
            replicas=1,
            selector=client.V1LabelSelector(),
            template=client.V1PodTemplateSpec(),
        ),
        status=client.V1DeploymentStatus(
            observed_generation=3, updated_replicas=1, ready_replicas=1, unavailable_replicas=0
        ),
    )
    assert verifier.deployment_is_healthy(healthy)

    healthy.status.unavailable_replicas = 1
    assert not verifier.deployment_is_healthy(healthy)


def test_pods_are_healthy():
    ready_pod = client.V1Pod(
        metadata=client.V1ObjectMeta(name="payment-ok"),
        status=client.V1PodStatus(
            phase="Running",
            container_statuses=[
                client.V1ContainerStatus(name="payment", image="i", image_id="", ready=True, restart_count=0)
            ],
        ),
    )
    ok, _ = verifier.pods_are_healthy([ready_pod])
    assert ok

    crashing = client.V1Pod(
        metadata=client.V1ObjectMeta(name="payment-bad"),
        status=client.V1PodStatus(
            phase="Running",
            container_statuses=[
                client.V1ContainerStatus(
                    name="payment",
                    image="i",
                    image_id="",
                    ready=False,
                    restart_count=3,
                    state=client.V1ContainerState(
                        waiting=client.V1ContainerStateWaiting(reason="CrashLoopBackOff")
                    ),
                )
            ],
        ),
    )
    ok, msg = verifier.pods_are_healthy([ready_pod, crashing])
    assert not ok
    assert "CrashLoopBackOff" in msg

    terminating = client.V1Pod(
        metadata=client.V1ObjectMeta(name="payment-old", deletion_timestamp=datetime.now(UTC)),
        status=client.V1PodStatus(phase="Running"),
    )
    ok, _ = verifier.pods_are_healthy([ready_pod, terminating])
    assert ok


def test_check_alert_metric(monkeypatch):
    class FakeResp:
        def __init__(self, value):
            self._value = value

        def json(self):
            return {"status": "success", "data": {"result": [{"value": [1, str(self._value)]}]}}

    monkeypatch.setattr(verifier.httpx, "get", lambda *a, **k: FakeResp(0.01))
    ok, msg = verifier.check_alert_metric(_alert("HighErrorRate"), "orders")
    assert ok and "0.010" in msg

    monkeypatch.setattr(verifier.httpx, "get", lambda *a, **k: FakeResp(0.45))
    ok, _ = verifier.check_alert_metric(_alert("HighErrorRate"), "orders")
    assert not ok

    def fail(*a, **k):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(verifier.httpx, "get", fail)
    ok, msg = verifier.check_alert_metric(_alert("HighErrorRate"), "orders")
    assert ok and "unreachable" in msg


def test_build_postmortem_includes_key_sections():
    rca = RCA(
        summary="payment hit OOMKilled after revision 2.",
        root_cause_category=RootCauseCategory.resource_limit_exceeded,
        root_cause_explanation="MEMORY_BALLAST_MB=200 exceeded 128Mi limit.",
        confidence=Confidence.high,
        evidence=[Evidence(observation="Exit code 137", tool_call=2)],
        suspected_change="revision 2",
        blast_radius="checkout requests",
        recommended_actions=[
            RecommendedAction(
                action=ActionType.rollback_deployment, deployment="payment", reason="restore rev 1"
            )
        ],
        next_checks=[],
    )
    md = postmortem.build_postmortem(
        incident_id=5,
        alert=_alert(),
        rca=rca,
        approval=ApprovalDecision(decision="approve", action_index=0, comment="looks safe"),
        remediation=ExecutionResult(
            action=ActionType.rollback_deployment, deployment="payment", ok=True, summary="Rolled back."
        ),
        verification=VerificationResult(recovered=True, summary="Healthy.", checks=["1/1 ready"]),
    )
    assert "Incident #5" in md
    assert "resource_limit_exceeded" in md
    assert "looks safe" in md
    assert "1/1 ready" in md
