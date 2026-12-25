from pathlib import Path

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from agent.runner import format_error
from agent.schemas import (
    RCA,
    ActionType,
    Confidence,
    Evidence,
    RecommendedAction,
    RootCauseCategory,
)
from api import main
from eval.compare import load_reports, render_comparison
from eval.replay import FixtureRecorder, build_replay_tools, load_fixture
from eval.runner import run_eval
from eval.scenarios import load_scenarios
from eval.scorer import aggregate_scores, score_rca


class FakeOOMLLM:
    """Minimal mock LLM for testing run_eval wiring on oom-after-deploy without a server."""

    def __init__(self, mode: str = "chat") -> None:
        self.mode = mode
        self.called = False

    def bind_tools(self, tools, tool_choice=None):
        names = [getattr(t, "name", getattr(t, "__name__", "")) for t in tools]
        if names == ["TriageResult"]:
            return FakeOOMLLM("triage")
        if names == ["RCA"]:
            return FakeOOMLLM("rca")
        return FakeOOMLLM("investigate")

    def invoke(self, messages):
        usage = {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150}
        if self.mode == "triage":
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t1",
                        "name": "TriageResult",
                        "args": {
                            "problem_type": "pod_crash",
                            "target_service": "payment",
                            "severity": "high",
                            "initial_focus": "check pods",
                        },
                    }
                ],
                usage_metadata=usage,
            )
        if self.mode == "investigate":
            if not self.called:
                self.called = True
                return AIMessage(
                    content="",
                    tool_calls=[{"id": "c1", "name": "list_pods", "args": {}}],
                    usage_metadata=usage,
                )
            return AIMessage(content="Found OOMKilled.", usage_metadata=usage)
        return AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "r1",
                    "name": "RCA",
                    "args": {
                        "summary": "payment hit OOMKilled due to memory limit",
                        "root_cause_category": "resource_limit_exceeded",
                        "root_cause_explanation": "MEMORY_BALLAST_MB=200 exceeded 128Mi memory limit.",
                        "confidence": "high",
                        "evidence": [{"observation": "OOMKilled", "tool_call": 1}],
                        "suspected_change": "Revision 2",
                        "blast_radius": "checkout",
                        "recommended_actions": [
                            {
                                "action": "rollback_deployment",
                                "deployment": "payment",
                                "reason": "restore rev 1",
                            }
                        ],
                        "next_checks": [],
                    },
                }
            ],
            usage_metadata=usage,
        )


def test_all_ten_scenarios_and_fixtures_load():
    scenarios = load_scenarios()
    assert len(scenarios) == 10
    for scenario in scenarios:
        fixture = load_fixture(scenario.id)
        assert fixture["scenario_id"] == scenario.id
        tools = build_replay_tools(fixture)
        assert len(tools) == 10


def test_replay_tools_lookup_and_offline_runbook_search():
    fixture = load_fixture("oom-after-deploy")
    tools = {t.name: t for t in build_replay_tools(fixture)}
    assert "OOMKilled" in tools["list_pods"].invoke({})
    assert "MEMORY_BALLAST_MB = 200" in tools["describe_pod"].invoke({"pod_name": "payment-6497b98dcd-mslr6"})
    assert "oom-killed.md" in tools["search_runbooks"].invoke({"query": "OOMKilled memory limit 128Mi"})


def test_fixture_recorder_writes_replayable_json(tmp_path: Path):
    recorder = FixtureRecorder("demo-test")
    recorder.record("list_pods", {}, "payment-1 Running")
    recorder.record("describe_pod", {"pod_name": "payment-1"}, "Container payment Running")
    saved = recorder.save(tmp_path)
    loaded = load_fixture("demo-test", tmp_path)
    assert saved.exists()
    assert loaded["tools"]["list_pods"] == "payment-1 Running"
    assert loaded["tools"]["describe_pod"]["payment-1"] == "Container payment Running"


def test_score_rca_and_variance_aggregation():
    scenario = load_scenarios(only_ids=["oom-after-deploy"])[0]
    good = RCA(
        summary="payment hit OOMKilled due to memory limit",
        root_cause_category=RootCauseCategory.resource_limit_exceeded,
        root_cause_explanation="200MB cache exceeded 128Mi memory limit.",
        confidence=Confidence.high,
        evidence=[Evidence(observation="exit 137", tool_call=1)],
        suspected_change="Revision 2",
        blast_radius="checkout",
        recommended_actions=[
            RecommendedAction(action=ActionType.rollback_deployment, deployment="payment", reason="undo")
        ],
        next_checks=[],
    )
    bad = good.model_copy(
        update={
            "root_cause_category": RootCauseCategory.unknown,
            "suspected_change": None,
            "summary": "unclear",
            "root_cause_explanation": "unclear",
        }
    )

    s1 = score_rca(
        scenario,
        good,
        run_index=1,
        time_to_rca_seconds=10.0,
        iterations=2,
        tool_calls=3,
        prompt_tokens=500,
        completion_tokens=100,
        cost_usd=0.001,
    )
    s2 = score_rca(
        scenario,
        bad,
        run_index=2,
        time_to_rca_seconds=12.0,
        iterations=3,
        tool_calls=4,
        prompt_tokens=600,
        completion_tokens=100,
        cost_usd=0.002,
    )

    assert s1.category_correct and s1.service_correct and s1.action_appropriate
    assert s1.must_mention_coverage == 1.0 and s1.change_correlation_correct and s1.citations_valid
    assert not s2.category_correct and not s2.change_correlation_correct

    agg = aggregate_scores([s1, s2])
    assert agg["category_accuracy"] == 0.5
    assert agg["per_scenario"]["oom-after-deploy"]["category_stddev"] == 0.5


def test_offline_eval_runner_and_ui_page(monkeypatch, tmp_path: Path):
    agg, json_path, md_path = run_eval(
        mode="offline",
        runs=1,
        scenario_ids=["oom-after-deploy"],
        use_judge=False,
        record_fixtures=False,
        synthetic_alert=False,
        alertmanager_url="http://localhost:9093",
        llm_override=FakeOOMLLM(),
        reports_dir=tmp_path,
    )
    assert agg["scenarios_count"] == 1
    assert agg["category_accuracy"] == 1.0
    assert agg["action_accuracy"] == 1.0
    assert json_path.exists() and md_path.exists()

    reports = load_reports(tmp_path)
    assert len(reports) == 1
    assert "test-model" in render_comparison(reports)

    monkeypatch.setattr(main, "load_reports", lambda: reports)
    resp = TestClient(main.app).get("/eval")
    assert resp.status_code == 200
    assert "oom-after-deploy" in resp.text


def test_format_error_includes_response_body():
    class FakeAPIError(Exception):
        body = {"error": "context length exceeded"}

    text = format_error(FakeAPIError("Error code: 400"))
    assert "context length exceeded" in text
