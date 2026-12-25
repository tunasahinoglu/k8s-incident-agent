"""The investigator: a plain tool-calling loop with hard limits.

Why a hand-written loop and not a prebuilt agent: the limits (iterations, tokens) and the
per-call recording are the interesting parts and they are easy to read here.
In Phase 3 this function becomes the body of one LangGraph node.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from pydantic import ValidationError

from agent.config import get_settings
from agent.guardrails import UsageTracker
from agent.prompts import INVESTIGATOR_SYSTEM, alert_prompt
from agent.schemas import Alert, TriageResult

logger = logging.getLogger(__name__)

# Called after every tool call: (step, tool name, arguments, output, duration in ms)
ToolCallCallback = Callable[[int, str, dict, str, int], None]


@dataclass
class Investigation:
    messages: list[BaseMessage]
    iterations: int
    tool_calls: int
    stop_reason: str  # finished, max_iterations or token_budget


def run_tool(tools_by_name: dict[str, BaseTool], name: str, args: dict) -> str:
    tool = tools_by_name.get(name)
    if tool is None:
        return f"Unknown tool '{name}'. Available tools: {', '.join(tools_by_name)}"
    try:
        return str(tool.invoke(args))
    except ValidationError as exc:
        # Small models often pass wrong arguments. Telling them what is wrong usually fixes it.
        return f"Invalid arguments for {name}: {exc.errors(include_url=False)}"


def investigate(
    alert: Alert,
    llm: BaseChatModel,
    tools: list[BaseTool],
    usage: UsageTracker,
    on_tool_call: ToolCallCallback,
    max_iterations: int,
    triage: TriageResult | None = None,
) -> Investigation:
    tools_by_name = {tool.name: tool for tool in tools}
    llm_with_tools = llm.bind_tools(tools)
    messages: list[BaseMessage] = [
        SystemMessage(INVESTIGATOR_SYSTEM.format(namespace=get_settings().target_namespace)),
        HumanMessage(alert_prompt(alert, triage)),
    ]
    step = 0
    for iteration in range(1, max_iterations + 1):
        if usage.exhausted:
            return Investigation(messages, iteration - 1, step, "token_budget")
        reply = llm_with_tools.invoke(messages)
        usage.add(reply)
        messages.append(reply)
        if not reply.tool_calls:
            return Investigation(messages, iteration, step, "finished")
        for call in reply.tool_calls:
            step += 1
            started = time.monotonic()
            output = run_tool(tools_by_name, call["name"], call["args"])
            duration_ms = int((time.monotonic() - started) * 1000)
            logger.info("tool call %d: %s", step, call["name"])
            on_tool_call(step, call["name"], call["args"], output, duration_ms)
            messages.append(ToolMessage(content=f"[call {step}]\n{output}", tool_call_id=call["id"]))
    return Investigation(messages, max_iterations, step, "max_iterations")
