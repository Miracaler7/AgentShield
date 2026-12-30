# AgentShield

AgentShield is a Python security testing and defense framework for AI and agentic applications. It is structured as a modular monolith with a planned FastAPI entry point. V1 Step 2 adds mock and HTTP target adapters, an outbound authorization check, and normalized evidence.

## Local setup

Use Python 3.11 or later. In PowerShell, run these commands from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
.\.venv\Scripts\python.exe -m pytest
```

On macOS or Linux, use `.venv/bin/python` for the install and test commands. Installing dependencies may require network access. The tests use the in-memory adapter and mocked HTTP responses and require no credentials.

## Project layout

- `backend/` contains the adapter contract and packages for the scanner, evaluators, defenses, API, models, and reporting.
- `vulnerable_lab/` is reserved for the CorpAssist AI reference lab.
- `test_suites/` is reserved for security check definitions and fixtures.
- `tests/` contains AgentShield's own tests.
- `docs/` contains the [architecture and roadmap](docs/architecture.md).

For responsible disclosure and authorized use, see the [security policy](SECURITY.md).
