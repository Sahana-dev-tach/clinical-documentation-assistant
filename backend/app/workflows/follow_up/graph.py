"""The follow-up request workflow graph.

The clinician supplies the follow-up draft, so there is no generation step.

    record_start → validate_input → get_patient → validate_follow_up
      → doctor_review ⏸ ─┬─ approve → approval_gate → approve_follow_up → save_follow_up
                         ├─ edit    → validate_follow_up (checked again)
                         └─ reject  → record_rejected
Any BLOCK → record_blocked → END. Any failure → END with status "failed".
"""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.workflows.common.edges.routing import add_step
from app.workflows.common.nodes.audit import record_blocked, record_rejected, record_start
from app.workflows.common.nodes.get_patient import get_patient
from app.workflows.common.nodes.review import approval_gate
from app.workflows.common.nodes.validate_input import validate_input
from app.workflows.common.state import WorkflowContext
from app.workflows.follow_up.edges.routing import after_approval_gate, after_doctor_review
from app.workflows.follow_up.nodes.approve_follow_up import approve_follow_up
from app.workflows.follow_up.nodes.doctor_review import doctor_review
from app.workflows.follow_up.nodes.save_follow_up import save_follow_up
from app.workflows.follow_up.nodes.validate_follow_up import validate_follow_up
from app.workflows.follow_up.state import FollowUpState


def build_follow_up_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    graph = StateGraph(FollowUpState, context_schema=WorkflowContext)

    graph.add_node("record_start", record_start)
    graph.add_node("validate_input", validate_input)
    graph.add_node("get_patient", get_patient)
    graph.add_node("validate_follow_up", validate_follow_up)
    graph.add_node("doctor_review", doctor_review)
    graph.add_node("approval_gate", approval_gate)
    graph.add_node("approve_follow_up", approve_follow_up)
    graph.add_node("save_follow_up", save_follow_up)
    graph.add_node("record_blocked", record_blocked)
    graph.add_node("record_rejected", record_rejected)

    graph.set_entry_point("record_start")
    add_step(graph, "record_start", "validate_input")
    add_step(graph, "validate_input", "get_patient")
    add_step(graph, "get_patient", "validate_follow_up")
    add_step(graph, "validate_follow_up", "doctor_review")
    graph.add_conditional_edges("doctor_review", after_doctor_review)
    graph.add_conditional_edges("approval_gate", after_approval_gate)
    add_step(graph, "approve_follow_up", "save_follow_up")
    graph.add_edge("save_follow_up", END)
    graph.add_edge("record_blocked", END)
    graph.add_edge("record_rejected", END)

    return graph.compile(checkpointer=checkpointer)
