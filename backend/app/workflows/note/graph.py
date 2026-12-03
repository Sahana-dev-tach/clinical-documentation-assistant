"""The clinical note workflow graph.

    record_start → validate_input → get_patient → validate_context → generate_note
      → validate_note → doctor_review ⏸ ─┬─ approve → approval_gate → approve_note → save_note
                                         │      [medication changes] → approve_medications
                                         │                           → save_medications
                                         ├─ edit    → validate_note (checked again)
                                         └─ reject  → record_rejected
Any BLOCK in the note report → record_blocked → END. Any failure → END ("failed").
validate_note also checks the medication changes in a separate report; a BLOCK there
refuses approval (approval_gate) but does not end the workflow.
"""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.workflows.common.edges.routing import add_step
from app.workflows.common.nodes.audit import record_blocked, record_rejected, record_start
from app.workflows.common.nodes.get_patient import get_patient
from app.workflows.common.nodes.validate_input import validate_input
from app.workflows.common.state import WorkflowContext
from app.workflows.note.edges.routing import (
    after_approval_gate,
    after_approve_medications,
    after_doctor_review,
    after_save_note,
)
from app.workflows.note.nodes.approval_gate import approval_gate
from app.workflows.note.nodes.approve_medications import approve_medications
from app.workflows.note.nodes.approve_note import approve_note
from app.workflows.note.nodes.doctor_review import doctor_review
from app.workflows.note.nodes.generate_note import generate_note
from app.workflows.note.nodes.save_medications import save_medication_changes
from app.workflows.note.nodes.save_note import save_note
from app.workflows.note.nodes.validate_context import validate_context
from app.workflows.note.nodes.validate_note import validate_note
from app.workflows.note.state import NoteState


def build_note_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    # context_schema: helpers passed to nodes at run time (runtime.context), never checkpointed.
    graph = StateGraph(NoteState, context_schema=WorkflowContext)

    graph.add_node("record_start", record_start)
    graph.add_node("validate_input", validate_input)
    graph.add_node("get_patient", get_patient)
    graph.add_node("validate_context", validate_context)
    graph.add_node("generate_note", generate_note)
    graph.add_node("validate_note", validate_note)
    graph.add_node("doctor_review", doctor_review)
    graph.add_node("approval_gate", approval_gate)
    graph.add_node("approve_note", approve_note)
    graph.add_node("save_note", save_note)
    graph.add_node("approve_medications", approve_medications)
    graph.add_node("save_medications", save_medication_changes)
    graph.add_node("record_blocked", record_blocked)
    graph.add_node("record_rejected", record_rejected)

    graph.set_entry_point("record_start")
    add_step(graph, "record_start", "validate_input")
    add_step(graph, "validate_input", "get_patient")
    add_step(graph, "get_patient", "validate_context")
    add_step(graph, "validate_context", "generate_note")
    add_step(graph, "generate_note", "validate_note")
    add_step(graph, "validate_note", "doctor_review")
    graph.add_conditional_edges("doctor_review", after_doctor_review)
    graph.add_conditional_edges("approval_gate", after_approval_gate)
    add_step(graph, "approve_note", "save_note")
    graph.add_conditional_edges("save_note", after_save_note)
    graph.add_conditional_edges("approve_medications", after_approve_medications)
    graph.add_edge("save_medications", END)
    graph.add_edge("record_blocked", END)
    graph.add_edge("record_rejected", END)

    # The checkpointer saves the state after every node, which lets the graph pause at
    # doctor_review and resume later on the same thread_id.
    return graph.compile(checkpointer=checkpointer)
