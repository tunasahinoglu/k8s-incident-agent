import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from agent.guardrails import UsageTracker
from agent.rca import write_rca
from agent.schemas import RootCauseCategory

VALID_RCA_ARGS = {
    "summary": "payment is OOMKilled",
    "root_cause_category": "resource_limit_exceeded",
    "root_cause_explanation": "Container exceeded 128Mi memory limit.",
    "confidence": "high",
    "evidence": [
        {"observation": "Last exit OOMKilled", "tool_call": 1},
        {"observation": "Hallucinated citation", "tool_call": 99},
    ],
    "suspected_change": "revision 2",
    "blast_radius": "checkout requests",
    "recommended_actions": [
        {"action": "rollback_deployment", "deployment": "payment", "reason": "restore revision 1"}
    ],
    "next_checks": [],
}


class FakeRCALLM:
    def __init__(self, replies):
        self.replies = list(replies)
        self.bound_tool_choice = None
        self.seen_prompts = []

    def bind_tools(self, tools, tool_choice=None):
        self.bound_tool_choice = tool_choice
        return self

    def invoke(self, messages):
        self.seen_prompts.append(list(messages))
        return self.replies.pop(0)


def rca_call(args, call_id="c1", tokens=50):
    return AIMessage(
        content="",
        tool_calls=[{"name": "RCA", "args": args, "id": call_id}],
        usage_metadata={"input_tokens": tokens, "output_tokens": 10, "total_tokens": tokens + 10},
    )


def test_write_rca_parses_tool_call_and_drops_invalid_citations():
    llm = FakeRCALLM([rca_call(VALID_RCA_ARGS)])
    usage = UsageTracker(max_tokens=1000)
    rca = write_rca(llm, [HumanMessage("context")], usage, tool_call_count=2)
    assert llm.bound_tool_choice == "required"
    assert rca.root_cause_category == RootCauseCategory.resource_limit_exceeded
    assert [e.tool_call for e in rca.evidence] == [1, None]
    assert usage.total_tokens == 60


def test_write_rca_retries_after_validation_error():
    bad_args = VALID_RCA_ARGS | {"root_cause_category": "not_a_real_category"}
    llm = FakeRCALLM([rca_call(bad_args, call_id="bad"), rca_call(VALID_RCA_ARGS, call_id="good")])
    usage = UsageTracker(max_tokens=1000)
    rca = write_rca(llm, [HumanMessage("context")], usage, tool_call_count=2)
    assert rca.root_cause_category == RootCauseCategory.resource_limit_exceeded
    assert len(llm.seen_prompts) == 2
    assert isinstance(llm.seen_prompts[1][-1], ToolMessage)
    assert llm.seen_prompts[1][-1].tool_call_id == "bad"


def test_write_rca_retries_when_model_skips_tool_call():
    llm = FakeRCALLM([AIMessage(content="plain text"), rca_call(VALID_RCA_ARGS)])
    usage = UsageTracker(max_tokens=1000)
    rca = write_rca(llm, [HumanMessage("context")], usage, tool_call_count=1)
    assert rca.summary == "payment is OOMKilled"
    assert len(llm.seen_prompts) == 2


def test_write_rca_raises_after_exhausting_attempts():
    llm = FakeRCALLM([AIMessage(content="no"), AIMessage(content="still no")])
    with pytest.raises(RuntimeError, match="valid RCA"):
        write_rca(llm, [HumanMessage("context")], UsageTracker(1000), tool_call_count=1)
