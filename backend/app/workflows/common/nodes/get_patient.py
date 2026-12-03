import asyncio
from typing import Any

from langgraph.runtime import Runtime

from app.mcp_client.client import MCPClientError, MCPConnectionError, MCPRequestTimeoutError
from app.services.clinical_documentation import RecordUnavailableError
from app.workflows.common.nodes.helpers import failed, get_clinician, get_ids
from app.workflows.common.state import BaseWorkflowState, WorkflowContext

MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 0.5


async def get_patient(state: BaseWorkflowState, runtime: Runtime[WorkflowContext]) -> dict[str, Any]:
    """Load the patient record for this consultation through MCP.

    It only reads data, so it is the one node that retries (on connection errors and
    timeouts only).
    """
    patient_id, consultation_id = get_ids(state)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            record = await runtime.context.service.get_record(
                get_clinician(state), patient_id, consultation_id
            )
            return {"record": record}
        except RecordUnavailableError:
            return failed("record_unavailable")
        except (MCPConnectionError, MCPRequestTimeoutError):
            if attempt == MAX_ATTEMPTS:
                return failed("mcp_unavailable")
            await asyncio.sleep(RETRY_DELAY_SECONDS * attempt)
        except MCPClientError:
            return failed("mcp_error")
    return failed("mcp_unavailable")
