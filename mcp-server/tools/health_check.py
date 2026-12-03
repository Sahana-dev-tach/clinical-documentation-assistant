"""Technical-only MCP server health check."""

from mcp.server import MCPServer

from config.settings import SERVER_NAME


def register_health_check(server: MCPServer) -> None:
    """Register the health-check tool on an MCP server."""

    @server.tool()
    def health_check() -> dict[str, str]:
        """Verify that the MCP server is running; does not access patient data."""
        return {
            "status": "ok",
            "server_name": SERVER_NAME,
            "message": "Clinical Documentation MCP Server is running.",
        }
