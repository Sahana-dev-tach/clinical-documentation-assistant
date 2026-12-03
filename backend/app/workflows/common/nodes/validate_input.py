from typing import Any

from app.guardrails.input_checks import check_sources
from app.workflows.common.nodes.helpers import get_segments, guardrail_error, report_update
from app.workflows.common.state import BaseWorkflowState


async def validate_input(state: BaseWorkflowState) -> dict[str, Any]:
    """Run the input guardrails on the consultation text."""
    try:
        return report_update(check_sources(get_segments(state)))
    except Exception:  # noqa: BLE001 - fail closed
        return guardrail_error("input")
