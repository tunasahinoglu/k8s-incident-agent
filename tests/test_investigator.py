from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool

from agent.guardrails import UsageTracker
from agent.investigator import investigate
from agent.schemas import Alert

ALERT = Alert(
    name="PodRestartingFrequently",
    service="payment",
    namespace="demo",
    severity="warning",
    summary="payment is restarting",
    description="",
    starts_at="2026-12-17T18:47:43Z",
    labels={},
)


@tool
def echo(text: str) -> str:
    """Return the text."""
    return f"echo: {text}"


class FakeLLM:
    """Plays back prepared replies, so the loop can be tested without a model."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen_messages = []

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        self.seen_messages.append(list(messages))
        return self.replies.pop(0)


def tool_call_reply(name="echo", args=None, call_id="1", tokens=10):
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args if args is not None else {"text": "hi"}, "id": call_id}],
        usage_metadata={"input_tokens": tokens, "output_tokens": 0, "total_tokens": tokens},
    )


def run(llm, max_iterations=5, max_tokens=1000):
    recorded = []
    result = investigate(
        ALERT,
        llm,
        [echo],
        UsageTracker(max_tokens),
        lambda *call: recorded.append(call),
        max_iterations,
    )
    return result, recorded


def test_loop_runs_tools_then_stops_when_model_is_done():
    llm = FakeLLM([tool_call_reply(), AIMessage(content="Found it.")])
    result, recorded = run(llm)
    assert result.stop_reason == "finished"
    assert result.tool_calls == 1
    assert recorded[0][:4] == (1, "echo", {"text": "hi"}, "echo: hi")
    tool_message = [m for m in result.messages if isinstance(m, ToolMessage)][0]
    assert tool_message.content.startswith("[call 1]")


def test_loop_stops_at_max_iterations():
    llm = FakeLLM([tool_call_reply(call_id=str(n)) for n in range(10)])
    result, recorded = run(llm, max_iterations=3)
    assert result.stop_reason == "max_iterations"
    assert len(recorded) == 3
    # The conversation must end with a tool result so the RCA call stays valid.
    assert isinstance(result.messages[-1], ToolMessage)


def test_loop_stops_when_token_budget_is_used_up():
    llm = FakeLLM([tool_call_reply(tokens=60, call_id=str(n)) for n in range(10)])
    result, recorded = run(llm, max_tokens=100)
    assert result.stop_reason == "token_budget"
    assert len(recorded) == 2


def test_unknown_tool_is_reported_to_the_model():
    llm = FakeLLM([tool_call_reply(name="delete_everything"), AIMessage(content="ok")])
    result, recorded = run(llm)
    assert "Unknown tool 'delete_everything'" in recorded[0][3]
    assert result.stop_reason == "finished"


def test_bad_arguments_are_reported_to_the_model():
    llm = FakeLLM([tool_call_reply(args={"wrong": 1}), AIMessage(content="ok")])
    result, recorded = run(llm)
    assert "Invalid arguments for echo" in recorded[0][3]
