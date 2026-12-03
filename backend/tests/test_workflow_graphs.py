"""The two workflow graphs stay separate, and routing follows the safety rules."""

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END

from app.workflows.common.edges.routing import continue_or_stop
from app.workflows.follow_up.edges import routing as follow_up_routing
from app.workflows.follow_up.graph import build_follow_up_graph
from app.workflows.follow_up.state import FollowUpState
from app.workflows.note.edges import routing as note_routing
from app.workflows.note.graph import build_note_graph
from app.workflows.note.state import NoteState

SHARED_NODES = {
    "record_start", "validate_input", "get_patient", "doctor_review", "approval_gate",
    "record_blocked", "record_rejected",
}


def _nodes(graph) -> set[str]:
    return set(graph.get_graph().nodes) - {"__start__", "__end__"}


def _edges(graph) -> set[tuple[str, str]]:
    return {(e.source, e.target) for e in graph.get_graph().edges}


# ---- graph structure -----------------------------------------------------------------

def test_note_graph_has_only_note_nodes() -> None:
    nodes = _nodes(build_note_graph(InMemorySaver()))

    assert nodes == SHARED_NODES | {
        "validate_context", "generate_note", "validate_note", "approve_note", "save_note",
        "approve_medications", "save_medications",
    }


def test_follow_up_graph_has_only_follow_up_nodes() -> None:
    nodes = _nodes(build_follow_up_graph(InMemorySaver()))

    assert nodes == SHARED_NODES | {"validate_follow_up", "approve_follow_up", "save_follow_up"}


def test_edits_loop_back_to_validation_and_saving_needs_the_gate() -> None:
    note = _edges(build_note_graph(InMemorySaver()))
    follow_up = _edges(build_follow_up_graph(InMemorySaver()))

    assert ("doctor_review", "validate_note") in note
    assert ("doctor_review", "validate_follow_up") in follow_up
    # The only way into an approval is through the approval gate.
    assert {s for s, t in note if t == "approve_note"} == {"approval_gate"}
    assert {s for s, t in follow_up if t == "approve_follow_up"} == {"approval_gate"}


def test_each_state_holds_only_its_own_fields() -> None:
    assert "follow_up" not in NoteState.__annotations__
    assert {"draft", "content", "note_id"} & set(FollowUpState.__annotations__) == set()


# ---- routing functions ---------------------------------------------------------------

def test_continue_or_stop() -> None:
    assert continue_or_stop({"status": "running"}) == "continue"
    assert continue_or_stop({"status": "awaiting_review"}) == "continue"
    assert continue_or_stop({"status": "blocked"}) == "blocked"
    for status in ("failed", "rejected", "saved", "save_unconfirmed"):
        assert continue_or_stop({"status": status}) == "stop"


def test_after_doctor_review_follows_each_workflows_paths() -> None:
    for routing, validate in ((note_routing, "validate_note"),
                              (follow_up_routing, "validate_follow_up")):
        assert routing.after_doctor_review({"review": {"action": "approve"}}) == "approval_gate"
        assert routing.after_doctor_review({"review": {"action": "edit"}}) == validate
        assert routing.after_doctor_review({"review": {"action": "reject"}}) == "record_rejected"
        assert routing.after_doctor_review({"refusal_code": "INVALID_EDIT"}) == "doctor_review"


def test_refused_approval_goes_back_to_the_doctor() -> None:
    assert note_routing.after_approval_gate({"refusal_code": "X"}) == "doctor_review"
    assert note_routing.after_approval_gate({}) == "approve_note"
    assert follow_up_routing.after_approval_gate({"refusal_code": "X"}) == "doctor_review"
    assert follow_up_routing.after_approval_gate({}) == "approve_follow_up"


def test_end_is_reachable_only_after_saving_or_stopping() -> None:
    note = _edges(build_note_graph(InMemorySaver()))
    assert ("save_note", END) in note
    assert ("doctor_review", END) not in note
    assert ("approval_gate", END) not in note
