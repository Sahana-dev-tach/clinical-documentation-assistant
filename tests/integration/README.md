# Integration Tests

Cross-component tests live in the backend test suite so they can reuse its fixtures:

- `backend/tests/test_end_to_end.py`: HTTP → FastAPI → LangGraph → MCP client → a real
  MCP server process → the PostgreSQL `_test` database, including a real backend restart.
- `backend/tests/test_mcp_live_integration.py`: opt-in tests against an MCP server you
  start yourself (`MCP_INTEGRATION_TESTS=1`).

See [docs/testing.md](../../docs/testing.md) for commands and results.
