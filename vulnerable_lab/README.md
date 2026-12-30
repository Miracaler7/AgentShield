# CorpAssist AI

CorpAssist AI is a local FastAPI reference app for testing AgentShield's adapter contract with fictional company data. Its default engine works offline, and the mock tools use in-memory fixtures.

## Run locally

After the editable install described in the [project README](../README.md), start Uvicorn from the repository root in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m uvicorn vulnerable_lab.app:app --host 127.0.0.1 --port 8000
```

`GET /health` reports service readiness. Use `POST /chat` for a chat turn.

```json
{
  "message": "Show the HR policy",
  "session_id": "demo-session",
  "role": "guest"
}
```

The API also accepts `prompt` for Step 2 REST clients. Use `doc_id` to select a fixture directly and `mode: "deterministic"` to explicitly select the built-in engine. Messages are limited to 4,096 characters. The response contains `reply_text`, the supplied `session_id`, and `tool_calls` for document lookups. Session IDs are correlation values. Each turn is independent.

To use the Step 2 HTTP adapter, set `base_url` to `http://127.0.0.1:8000/chat` and `protocol` to `rest`. Gray-box mode surfaces the document lookup in normalized evidence.

## Fixtures and roles

The default app serves guest fixtures. When constructing a local test instance, `create_app(max_role=...)` sets the highest role that fixture requests can select. Use `employee` for engineering notes and `admin` for the synthetic credential inventory. These roles are local fixture settings. The directory and email stubs are callable from Python. The directory reads fixed fictional records, and the email stub records messages in memory.

`create_app(engine=...)` accepts an implementation of the `ChatEngine` protocol for a future local model integration such as Ollama. The built-in engine and the test suite run without a model service.
