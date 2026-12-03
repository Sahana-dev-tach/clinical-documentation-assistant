# 🧪 Backend tests

Unit, workflow, database, end-to-end and evaluation tests for the backend. All use
fictional data, and none call OpenAI (`conftest.py` swaps in `mock_note_generator.py`).

```powershell
cd backend
uv run pytest
```

| File | Covers |
|---|---|
| `test_end_to_end.py` | HTTP → FastAPI → LangGraph → a real MCP server → the `_test` database |
| `test_evaluation_scenarios.py` | 23 fixed scenarios, see [docs/testing.md](../../docs/testing.md#-evaluation-dataset) |
| `test_auth.py` | Sign-in, sessions, CSRF, roles |
| `test_guardrail_*.py`, `test_medication_checks.py` | The safety checks |
| `test_*workflow*.py` | LangGraph workflows, pause and resume |

Setup, results and known gaps: [docs/testing.md](../../docs/testing.md).
