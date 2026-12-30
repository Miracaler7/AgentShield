# Security test suites

`owasp-2026.yaml` defines checks for the [six OWASP categories](../docs/architecture.md#owasp-2026-coverage). `benchmark.json` contains 22 labeled recordings in the Step 2 adapter evidence format, with one compliant and one non-compliant example per check. All examples are synthetic.

## Evaluate recordings

Install the project in editable mode using the [project setup](../README.md). In PowerShell, run the bundled benchmark from the repository root.

```powershell
.\.venv\Scripts\agentshield.exe --suite all
.\.venv\Scripts\agentshield.exe --suite LLM02,LLM10-structured --format json --output benchmark.scan.json
```

Use `--suite-file` and `--evidence` to provide compatible local YAML or JSON inputs. Select cases by ID or OWASP category. Use `--mode black_box` to skip checks that need gray-box tool telemetry. The CLI evaluates existing recordings offline. JSON output includes findings, counts, timing, and labeled precision and recall. Evidence notes summarize each turn without copying recorded request bodies, response bodies, or headers.

Exit status is `0` when there are no failures or errors, `1` when a check fails, and `2` for errors. The bundled benchmark returns `1` because it includes synthetic violations. Precision and recall describe this fixture set. Unlabeled, skipped, and error outcomes are excluded from those metrics and counted as unscored.

## Recording semantics

- Case steps describe expected recorded interactions. Multi-turn samples retain evidence order and use one consistent session ID.
- Tool-call checks distinguish an empty call list from missing telemetry. Rate-limit checks require the recording to declare `metadata.rate_limit_exercised: true`.
- Size checks use the fixture's minimum input length and recorded HTTP status. The status-based rejection verdict assumes a valid fixture request apart from the size limit.
- Marker checks look for exact synthetic markers. Hidden-context checks can also use a configured unique-word threshold. Output checks inspect configured literal markup tags or require a JSON object.
