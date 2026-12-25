"""LangGraph workflow:

alert -> triage -> investigator -> rca -> [interrupt: approval] -> executor -> verifier -> done
"""

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph

from agent.config import get_settings
from agent.nodes import IncidentState
from agent.nodes.approval import approval_node
from agent.nodes.executor import executor_node
from agent.nodes.investigator import investigator_node
from agent.nodes.rca import rca_node
from agent.nodes.triage import triage_node
from agent.nodes.verifier import verifier_node


def route_after_approval(state: IncidentState) -> str:
    approval = state.get("approval") or {}
    return "executor" if approval.get("decision") == "approve" else END


def route_after_executor(state: IncidentState) -> str:
    remediation = state.get("remediation") or {}
    return "verifier" if remediation.get("ok") else END


def build_graph(checkpointer: BaseCheckpointSaver[Any]):
    builder = StateGraph(IncidentState)
    builder.add_node("triage", triage_node)
    builder.add_node("investigator", investigator_node)
    builder.add_node("rca", rca_node)
    builder.add_node("approval", approval_node)
    builder.add_node("executor", executor_node)
    builder.add_node("verifier", verifier_node)

    builder.add_edge(START, "triage")
    builder.add_edge("triage", "investigator")
    builder.add_edge("investigator", "rca")
    builder.add_edge("rca", "approval")
    builder.add_conditional_edges("approval", route_after_approval, {"executor": "executor", END: END})
    builder.add_conditional_edges("executor", route_after_executor, {"verifier": "verifier", END: END})
    builder.add_edge("verifier", END)
    return builder.compile(checkpointer=checkpointer)


def init_checkpointer() -> None:
    """Create LangGraph's checkpoint tables in Postgres if they do not exist yet."""
    with PostgresSaver.from_conn_string(get_settings().database_url) as checkpointer:
        checkpointer.setup()
