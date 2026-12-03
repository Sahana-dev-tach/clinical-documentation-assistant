"""Entrypoint for the independent Clinical Documentation MCP Server."""

from mcp.server import MCPServer

from config.settings import SERVER_NAME, load_settings
from tools.approvals import register_approval_tools
from tools.audit_events import register_audit_event_tool
from tools.clinical_notes import register_clinical_note_tool
from tools.follow_up_decisions import register_follow_up_decision_tool
from tools.follow_up_requests import register_follow_up_request_tool
from tools.health_check import register_health_check
from tools.medication_changes import register_medication_changes_tool
from tools.patient_records import register_patient_record_tool

mcp = MCPServer(SERVER_NAME)
register_health_check(mcp)
register_patient_record_tool(mcp)
register_clinical_note_tool(mcp)
register_follow_up_request_tool(mcp)
register_audit_event_tool(mcp)
register_approval_tools(mcp)
register_medication_changes_tool(mcp)
register_follow_up_decision_tool(mcp)


def main() -> None:
    """Run the MCP server over Streamable HTTP."""
    settings = load_settings()
    mcp.run(
        transport="streamable-http",
        host=settings.host,
        port=settings.port,
    )


if __name__ == "__main__":
    main()
