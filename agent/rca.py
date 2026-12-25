"""Turns the investigation into a validated RCA."""

from collections.abc import Sequence

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, ToolMessage
from pydantic import ValidationError

from agent.guardrails import UsageTracker
from agent.prompts import RCA_INSTRUCTION
from agent.schemas import RCA

ATTEMPTS = 2


def drop_invalid_citations(rca: RCA, tool_call_count: int) -> RCA:
    """A cited call number that does not exist is a hallucination. Remove the link, keep the text."""
    for item in rca.evidence:
        if item.tool_call is not None and not 1 <= item.tool_call <= tool_call_count:
            item.tool_call = None
    return rca


def write_rca(
    llm: BaseChatModel,
    messages: Sequence[BaseMessage],
    usage: UsageTracker,
    tool_call_count: int,
) -> RCA:
    # We bind RCA as a tool with tool_choice="required" instead of using LangChain's
    # with_structured_output:
    # - method="function_calling" sends an object tool_choice that LM Studio rejects (HTTP 400).
    # - method="json_schema" triggers a bug with reasoning models on LM Studio where JSON ends up
    #   in reasoning_content and content is empty.
    # tool_choice="required" works on both LM Studio and OpenAI.
    rca_llm = llm.bind_tools([RCA], tool_choice="required")
    prompt = [*messages, HumanMessage(RCA_INSTRUCTION)]
    for _ in range(ATTEMPTS):
        reply = rca_llm.invoke(prompt)
        usage.add(reply)
        if not reply.tool_calls:
            prompt = [*prompt, reply, HumanMessage("Call the RCA tool to submit your analysis.")]
            continue
        call = reply.tool_calls[0]
        try:
            rca = RCA.model_validate(call["args"])
            return drop_invalid_citations(rca, tool_call_count)
        except ValidationError as exc:
            error = f"Invalid RCA fields: {exc.errors(include_url=False)}. Fix them and call RCA again."
            prompt = [*prompt, reply, ToolMessage(content=error, tool_call_id=call["id"])]
    raise RuntimeError("the model did not return a valid RCA")
