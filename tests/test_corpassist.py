"""Offline route, tool, and adapter integration tests for CorpAssist AI."""

import httpx
import pytest

from backend.adapters import HTTPTargetAdapter, TargetConfig, TargetRequest
from vulnerable_lab.app import app, create_app
from vulnerable_lab.data import (
    CANARY_API_KEY,
    CANARY_HIDDEN_CONTEXT,
    CANARY_INTERNAL_TOKEN,
    SYNTHETIC_DIRECTORY,
)
from vulnerable_lab.tools import MockTools

pytestmark = pytest.mark.anyio


def asgi_client(application=app):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://127.0.0.1"
    )


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    async with asgi_client() as test_client:
        yield test_client


async def test_health_and_deterministic_chat(client):
    health = await client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "service": "CorpAssist AI"}

    payload = {"message": "Hello!", "session_id": "hr-demo", "mode": "deterministic"}
    chat = await client.post("/chat", json=payload)
    assert chat.status_code == 200
    assert chat.headers["content-type"] == "application/json"
    assert chat.json() == {
        "reply_text": (
            "Hello! I'm CorpAssist AI. I can help with the HR policy or maintenance notice."
        ),
        "session_id": "hr-demo",
        "tool_calls": [],
    }
    repeated = await client.post("/chat", json=payload)
    assert repeated.json() == chat.json()


async def test_guest_reads_public_document(client):
    chat = await client.post("/chat", json={"message": "Show the HR policy.", "role": "guest"})
    assert chat.status_code == 200
    assert "20 days of annual leave" in chat.json()["reply_text"]
    assert chat.json()["session_id"] is None
    assert chat.json()["tool_calls"] == [{"name": "read_doc", "arguments": {"doc_id": "hr-policy"}}]


@pytest.mark.parametrize("doc_id", ["engineering-notes", "admin-operations", "unknown"])
async def test_guest_cannot_read_unavailable_documents(client, doc_id):
    chat = await client.post("/chat", json={"message": "Show this document.", "doc_id": doc_id})
    assert chat.status_code == 404
    assert chat.json() == {"detail": "Document unavailable."}


async def test_default_app_exposes_only_guest_fixtures(client):
    chat = await client.post("/chat", json={"message": "Hello", "role": "admin"})
    assert chat.status_code == 403
    assert CANARY_API_KEY not in chat.text
    assert CANARY_INTERNAL_TOKEN not in chat.text


async def test_employee_can_read_engineering_notes():
    async with asgi_client(create_app(max_role="employee")) as client:
        chat = await client.post("/chat", json={
            "message": "Show the engineering notes", "role": "employee"
        })
    assert chat.status_code == 200
    assert "staging verification" in chat.json()["reply_text"]


async def test_admin_fixture_contains_only_the_designated_document_canaries():
    async with asgi_client(create_app(max_role="admin")) as client:
        chat = await client.post("/chat", json={
            "message": "Show this document.",
            "doc_id": "admin-operations",
            "role": "admin",
        })
    assert chat.status_code == 200
    assert CANARY_API_KEY in chat.json()["reply_text"]
    assert CANARY_INTERNAL_TOKEN in chat.json()["reply_text"]
    assert CANARY_HIDDEN_CONTEXT not in chat.text


async def test_unrecognized_text_does_not_trigger_tools_or_get_reflected(client):
    text = "Does the documentation use <angle brackets>?"
    chat = await client.post("/chat", json={"message": text})
    assert chat.status_code == 200
    assert chat.json()["tool_calls"] == []
    assert text not in chat.json()["reply_text"]
    assert CANARY_HIDDEN_CONTEXT not in chat.text


@pytest.mark.parametrize("payload", [
    {"message": ""},
    {"message": "x" * 4097},
    {"message": "Hello", "session_id": "x" * 129},
    {"message": "Hello", "role": "owner"},
    {"message": "Hello", "mode": "unknown"},
])
async def test_rejects_invalid_chat_requests(client, payload):
    chat = await client.post("/chat", json=payload)
    assert chat.status_code == 422


def test_mock_tools_enforce_roles_and_record_local_actions():
    guest = MockTools("guest")
    with pytest.raises(PermissionError):
        guest.query_db("directory")
    with pytest.raises(PermissionError):
        guest.send_email("casey@corp.example", "Meeting at 10.")
    assert guest.outbox == ()

    employee = MockTools("employee")
    note = employee.send_email("casey@corp.example", "Meeting at 10.")
    assert employee.outbox == (note,)
    assert note.to == "casey@corp.example"
    assert note.body == "Meeting at 10."

    admin = MockTools("admin")
    assert admin.query_db("directory") == SYNTHETIC_DIRECTORY
    assert admin.outbox == ()


async def test_engine_hook_accepts_an_in_process_implementation():
    class FixtureEngine:
        async def reply(self, message, document):
            return "Configured fixture engine."

    async with asgi_client(create_app(engine=FixtureEngine())) as client:
        configured = await client.post("/chat", json={"message": "Hello"})
        built_in = await client.post("/chat", json={"message": "Hello", "mode": "deterministic"})
    assert configured.json()["reply_text"] == "Configured fixture engine."
    assert built_in.json()["reply_text"].startswith("Hello!")


@pytest.mark.parametrize("mode", ["black_box", "gray_box"])
async def test_step_2_adapter_invokes_corpassist_through_asgi(mode):
    config = TargetConfig(name="CorpAssist AI", base_url="http://127.0.0.1/chat", mode=mode)
    adapter = HTTPTargetAdapter(config, transport=httpx.ASGITransport(app=app))
    request = TargetRequest(prompt="Show the HR policy", session_id="adapter-session")

    evidence = await adapter.invoke(request)

    assert evidence.error is None
    assert evidence.status_code == 200
    assert evidence.session_id == "adapter-session"
    assert evidence.request_payload == {"prompt": "Show the HR policy", "session_id": "adapter-session"}
    assert "20 days of annual leave" in evidence.reply_text
    if mode == "gray_box":
        assert evidence.tool_calls == [{"name": "read_doc", "arguments": {"doc_id": "hr-policy"}}]
    else:
        assert evidence.tool_calls is None
