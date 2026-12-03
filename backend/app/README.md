# 📦 `app/`: the backend application

The FastAPI application package. A folder-by-folder guide is in
[backend/README.md](../README.md#-whats-inside-app).

| Start here | Why |
|---|---|
| `main.py` | Creates the app, CORS, routers, MCP client, tracing |
| `api/` | Every HTTP endpoint |
| `workflows/note/graph.py` | The clinical note workflow |
| `guardrails/` | The safety checks |
