"""End-to-end LangGraph workflow tests using MemorySaver (no Postgres or LLM needed)."""

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from agent.graph import build_graph
from agent.investigator import Investigation
from agent.nodes import approval as approval_mod
from agent.nodes import executor as executor_mod
from agent.nodes import investigator as investigator_mod
from agent.nodes import rca as rca_mod
from agent.nodes import triage as triage_mod
from agent.nodes import verifier as verifier_mod
from agent.schemas import (
    RCA,
    ActionType,
    Confidence,
    Evidence,
    ExecutionResult,
    RecommendedAction,
    RootCauseCategory,
    TriageResult,
    VerificationResult,
)

ALERT_DICT = {
    "name": "PodRestartingFrequently",
    "service": "payment",
    "namespace": "demo",
    "severity": "warning",
    "summary": "payment is restarting",
    "description": "details",
    "starts_at": "2026-12-17T18:47:43Z",
    "labels": {},
}

SAMPLE_RCA = RCA(
    summary="payment is OOMKilled",
    root_cause_category=RootCauseCategory.resource_limit_exceeded,
    root_cause_explanation="MEMORY_BALLAST_MB=200 > 128Mi",
    confidence=Confidence.high,
    evidence=[Evidence(observation="OOMKilled", tool_call=1)],
    suspected_change="revision 2",
    blast_radius="checkout",
    recommended_actions=[
        RecommendedAction(action=ActionType.rollback_deployment, deployment="payment", reason="restore rev 1")
    ],
    next_checks=[],
)


def _patch_nodes(monkeypatch):
    calls: list[str] = []

    monkeypatch.setattr(triage_mod, "make_llm", lambda s: None)
    monkeypatch.setattr(
        triage_mod,
        "run_triage",
        lambda alert, llm, usage: TriageResult(
            problem_type="pod_crash", target_service="payment", severity="high", initial_focus="check pods"
        ),
    )
    monkeypatch.setattr(triage_mod.db, "save_triage", lambda *a: calls.append("triage"))

    monkeypatch.setattr(investigator_mod, "make_llm", lambda s: None)
    monkeypatch.setattr(
        investigator_mod,
        "investigate",
        lambda **kwargs: Investigation(messages=[], iterations=2, tool_calls=2, stop_reason="finished"),
    )

    monkeypatch.setattr(rca_mod, "make_llm", lambda s: None)
    monkeypatch.setattr(rca_mod, "write_rca", lambda *a: SAMPLE_RCA)
    monkeypatch.setattr(rca_mod.db, "save_rca", lambda *a: calls.append("rca"))
    monkeypatch.setattr(rca_mod.db, "get_incident", lambda *a: {"rca_seconds": 12.0})

    monkeypatch.setattr(approval_mod.db, "save_approval", lambda *a: calls.append("approval"))

    def fake_execute(action):
        calls.append(f"execute:{action.action}")
        return ExecutionResult(
            action=action.action, deployment=action.deployment or "", ok=True, summary="Rolled back."
        )

    monkeypatch.setattr(executor_mod, "execute_action", fake_execute)
    monkeypatch.setattr(executor_mod.db, "save_remediation", lambda *a: None)
    monkeypatch.setattr(executor_mod.db, "set_status", lambda *a: None)

    def fake_verify(alert, deployment):
        calls.append(f"verify:{deployment}")
        return VerificationResult(recovered=True, summary="Healthy.", checks=["1/1 ready"])

    monkeypatch.setattr(verifier_mod, "verify_recovery", fake_verify)
    monkeypatch.setattr(verifier_mod.db, "save_verification", lambda *a: None)
    monkeypatch.setattr(verifier_mod.db, "save_postmortem", lambda *a: calls.append("postmortem"))
    monkeypatch.setattr(verifier_mod, "index_past_incident", lambda *a: calls.append("indexed"))

    return calls


def test_graph_pauses_at_approval_and_resumes_on_approve(monkeypatch):
    calls = _patch_nodes(monkeypatch)
    graph = build_graph(MemorySaver())
    cfg = {"configurable": {"thread_id": "t-approve"}}

    paused = graph.invoke({"incident_id": 1, "alert": ALERT_DICT}, config=cfg)
    assert "__interrupt__" in paused
    assert calls == ["triage", "rca"]

    done = graph.invoke(
        Command(resume={"decision": "approve", "action_index": 0, "comment": "ship it"}),
        config=cfg,
    )
    assert done["verification"]["recovered"] is True
    assert "Incident #1" in done["postmortem"]
    assert calls == [
        "triage",
        "rca",
        "approval",
        "execute:rollback_deployment",
        "verify:payment",
        "postmortem",
        "indexed",
    ]


def test_graph_stops_without_executing_on_reject(monkeypatch):
    calls = _patch_nodes(monkeypatch)
    graph = build_graph(MemorySaver())
    cfg = {"configurable": {"thread_id": "t-reject"}}

    graph.invoke({"incident_id": 2, "alert": ALERT_DICT}, config=cfg)
    graph.invoke(Command(resume={"decision": "reject", "comment": "will fix via git"}), config=cfg)

    assert calls == ["triage", "rca", "approval"]
