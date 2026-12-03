"""The routing step used after every ordinary node in both workflows.

LangGraph calls a routing function after a node finishes and passes it the updated
state. Routing functions only read the state; they never change it.
"""

from langgraph.graph import END, StateGraph

from app.workflows.common.state import FINISHED_STATUSES, BaseWorkflowState


def continue_or_stop(state: BaseWorkflowState) -> str:
    """Go on, or stop if the last node blocked or ended the workflow."""
    status = state.get("status")
    if status == "blocked":
        return "blocked"
    if status in FINISHED_STATUSES:
        return "stop"
    return "continue"


def add_step(graph: StateGraph, node: str, next_node: str) -> None:
    """After ``node``, go to ``next_node`` unless the workflow was blocked or ended."""
    # A conditional edge: LangGraph calls continue_or_stop, and the dict maps the label
    # it returns to the next node.
    graph.add_conditional_edges(
        node,
        continue_or_stop,
        {"continue": next_node, "blocked": "record_blocked", "stop": END},
    )
