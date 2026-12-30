# AgentShield

AgentShield is a Python security testing and defense framework for AI and agentic applications. It includes CorpAssist AI, a deterministic local FastAPI reference app, and an offline CLI that evaluates recorded adapter evidence.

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
- `vulnerable_lab/` contains the [CorpAssist AI reference app](vulnerable_lab/README.md), its mock tools, and synthetic fixtures.
- `test_suites/` contains the [OWASP 2026 suite and offline benchmark](test_suites/README.md), including CLI usage.
- `tests/` contains AgentShield's own tests.
- `docs/` contains the [architecture and roadmap](docs/architecture.md).

For responsible disclosure and authorized use, see the [security policy](SECURITY.md).
