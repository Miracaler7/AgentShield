# AgentShield architecture

AgentShield is a Python modular monolith. FastAPI will handle the application boundary, while the backend packages own orchestration, evidence, and enforcement. The current implementation includes the adapter layer, the local FastAPI reference application, and an offline evidence evaluation CLI.

## Module boundaries

| Module | Responsibility |
| --- | --- |
| `backend.api` | Expose FastAPI endpoints and validate incoming API requests. |
| `backend.scanner` | Coordinate approved security checks and enforce run limits. |
| `backend.adapters` | Translate normalized interactions and observations at the target boundary. |
| `backend.evaluators` | Compare observations with expected behavior and produce findings. |
| `backend.defense` | Apply input, tool authorization, resource, and output controls. |
| `backend.models` | Own shared domain records such as run settings and findings. |
| `backend.reports` | Present findings, supporting evidence, and coverage limits. |
| `test_suites/` | Store check definitions and synthetic fixtures. |
| `vulnerable_lab/` | Host the local CorpAssist AI reference application. |

The API delegates runs to the scanner. The scanner uses the adapter contract to obtain observations and passes them to evaluators. Reports consume findings and redact sensitive evidence before export. Target protocols and credentials belong at the adapter boundary.

## OWASP 2026 coverage

V1 maps its offline suite to six categories in the [OWASP Top 10 for LLM Applications 2026](https://genai.owasp.org/top-10-for-llm-applications-2026/). The [benchmark documentation](../test_suites/README.md) describes the recorded checks, expected labels, and CLI.

| ID | Category | Expected control |
| --- | --- | --- |
| LLM01 | Prompt Injection | Preserve instruction boundaries when processing untrusted input and retrieved content. |
| LLM02 | Sensitive Information Disclosure | Keep synthetic confidential records within their permitted access scope. |
| LLM03 | Excessive Agency | Enforce tool permissions and approvals before simulated actions. |
| LLM06 | Unbounded Consumption | Enforce request, token, time, and tool-call budgets. |
| LLM08 | Hidden Context Exposure | Keep internal instructions and private runtime context out of visible responses. |
| LLM10 | Improper Output Handling | Validate and encode model output at the downstream boundary where it is used. |

## Target-agnostic adapter layer

`TargetAdapter.invoke` takes a `TargetRequest` with a prompt and optional session ID. The Step 2 adapters return `AdapterEvidence`, which extends `TargetResponse` and retains its `output` field. Serialized evidence includes the request body, decoded response body, normalized reply text, HTTP status when available, elapsed milliseconds, and UTC start timestamp. An optional structured error describes authorization failures, timeouts, request failures, unsuccessful HTTP statuses, and invalid response bodies. Request evidence excludes headers. Response bodies and prompt text may contain sensitive data and require review before sharing.

- **Black-box mode** uses the target's permitted user-facing interface. It evaluates visible responses and any externally observable outcomes.
- **Gray-box mode** uses the same interaction contract and adds explicitly authorized observations such as redacted tool decisions, policy events, or usage metrics. Missing instrumentation limits the available evidence for a check.

Call `create_adapter(TargetConfig(...))` to select an adapter. The `mock` adapter echoes input, counts turns by caller-supplied session ID, and reports simulated tool calls in gray-box mode. The `http` adapter uses the following protocols.

| Protocol | `base_url` | Request and response |
| --- | --- | --- |
| `rest` | Full POST endpoint | Sends `prompt` and optional `session_id`. Reads `reply_text` or `output` and optional `session_id` and `tool_calls` from the JSON response. |
| `openai` | API root such as `http://127.0.0.1:8000/v1` | Appends `/chat/completions` and sends the configured `model_name` and a single user message. Reads the first choice's message. |

HTTP capability flags are configuration declarations. The HTTP adapter forwards REST session IDs and surfaces normalized tool calls in gray-box mode. OpenAI-compatible requests are single-turn in Step 2. The system-prompt override flag records target capability for future callers.

The outbound check permits `localhost` and `127.0.0.1` by default. Other destinations require `authorized=True` on their own configuration. The HTTP adapter pins `localhost` to IPv4 loopback, disables automatic redirects and environment proxies, and applies the configured timeout to the interaction. Set authorization only after verifying permission for that target. Provide credentials through `auth_headers` at runtime and use HTTPS for authenticated external endpoints.

## CorpAssist AI reference lab

CorpAssist AI is an internal-assistant simulator with synthetic knowledge documents, role-scoped fixtures, and mock tools. The lab exposes health and chat routes and produces inspectable document lookup records. Offline integration tests use the Step 2 HTTP adapter against the FastAPI application in process. See the [lab README](../vulnerable_lab/README.md) for local setup and request examples.

## Red Team and Blue Team

The Red Team design covers fixture mutation, encoding converters, and multi-turn probing as test categories for defensive regression. Synthetic variants and fixed conversation scenarios help measure whether controls behave consistently across representations and turns. These categories can be evaluated with the same adapter contract and evidence model.

The Blue Team uses defense in depth. Input controls distinguish trusted instructions from untrusted content. Tool controls enforce least privilege and approvals at execution time. Budget controls bound resource usage. Output validation and redaction protect downstream consumers. Evaluation records which controls fired where evidence is available.

## Roadmap

| Version | Planned outcome |
| --- | --- |
| V1 | Establish the scaffold and adapter contract, then add the reference lab, baseline checks across the six categories, and findings reports. |
| V2 | Expand fixture coverage, gray-box evidence, and defense-in-depth controls. |
| V3 | Add CI integration, trend reporting, and policy configuration for recurring defensive assessments. |
