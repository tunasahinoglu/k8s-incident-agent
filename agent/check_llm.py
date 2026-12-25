"""Checks that the configured model can do the two things the agent needs:
call a tool and submit a valid RCA using the same code path as the agent.

Run: make llm-check (or: python -m agent.check_llm)
"""

import time

from langchain_core.messages import HumanMessage
from langchain_core.tools import tool

from agent.config import get_settings
from agent.guardrails import UsageTracker
from agent.llm import make_llm
from agent.rca import write_rca


@tool
def get_pod_status(pod_name: str) -> str:
    """Return the status of a pod."""
    return "CrashLoopBackOff, last exit OOMKilled"


def check_tool_calling(llm) -> bool:
    reply = llm.bind_tools([get_pod_status]).invoke(
        [HumanMessage("What is the status of pod payment-abc? Use the tool.")]
    )
    ok = bool(reply.tool_calls) and reply.tool_calls[0]["name"] == "get_pod_status"
    print(f"tool calling: {'ok' if ok else 'FAILED'}  calls={reply.tool_calls}")
    print(f"  tokens: {reply.usage_metadata}")
    return ok


def check_rca_output(llm) -> bool:
    usage = UsageTracker(max_tokens=100_000)
    messages = [
        HumanMessage(
            "[call 1]\nPod payment-abc is in CrashLoopBackOff and its last exit reason is OOMKilled "
            "(exit code 137, memory limit 128Mi)."
        )
    ]
    try:
        rca = write_rca(llm, messages, usage, tool_call_count=1)
    except RuntimeError as exc:
        print(f"RCA output: FAILED  error={exc}")
        return False
    print(f"RCA output: ok  category={rca.root_cause_category} confidence={rca.confidence}")
    print(f"  tokens: prompt={usage.prompt_tokens} completion={usage.completion_tokens}")
    return True


def main() -> None:
    settings = get_settings()
    print(f"model {settings.llm_model} at {settings.llm_base_url}")
    llm = make_llm(settings)
    started = time.monotonic()
    results = [check_tool_calling(llm), check_rca_output(llm)]
    print(f"done in {time.monotonic() - started:.0f}s")
    raise SystemExit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
