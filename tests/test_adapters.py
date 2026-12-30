"""Offline tests for configuration, authorization, and adapter evidence."""

import asyncio
import json
from datetime import datetime, timezone

import httpx
import pytest
from pydantic import ValidationError

from backend.adapters import (
    HTTPTargetAdapter,
    MockTargetAdapter,
    TargetConfig,
    TargetRequest,
    TargetResponse,
    create_adapter,
)
from backend.adapters.safeguards import TargetAuthorizationError, authorize_target


@pytest.mark.parametrize(
    "settings",
    [
        {"name": "   "},
        {"base_url": None},
        {"base_url": "/relative"},
        {"base_url": "ftp://localhost"},
        {"base_url": "http://user:secret@localhost"},
        {"base_url": "http://localhost/chat?key=secret"},
        {"base_url": "http://localhost/chat#fragment"},
        {"base_url": "http://127.1"},
        {"base_url": "http://2130706433"},
        {"timeout": 0},
        {"timeout": -1},
        {"timeout": float("inf")},
        {"timeout": True},
        {"adapter": "unknown"},
        {"mode": "white_box"},
        {"authorized": "true"},
        {"protocol": "openai", "model_name": " "},
        {"auth_headers": {"Authorization": "token\r\nX-Other: injected"}},
        {"auth_headers": {"Host": "other.example"}},
        {"auth_headers": {"Authorization": "one", "authorization": "two"}},
    ],
)
def test_target_config_rejects_invalid_settings(settings):
    defaults = {"name": "test", "base_url": "http://localhost/chat"}
    with pytest.raises(ValidationError):
        TargetConfig.model_validate(defaults | settings)


def test_config_defaults_and_auth_header_serialization():
    config = TargetConfig(
        name="example", base_url="https://service.example/chat",
        auth_headers={"Authorization": "Bearer fixture-value"},
    )
    assert config.mode == "black_box"
    assert config.authorized is False
    assert config.timeout > 0
    assert config.capabilities.model_dump() == {
        "supports_multi_turn": False,
        "exposes_tool_calls": False,
        "supports_system_prompt_override": False,
    }
    assert "fixture-value" not in repr(config)
    assert "fixture-value" not in config.model_dump_json()


@pytest.mark.parametrize("host", ["localhost", "LOCALHOST", "127.0.0.1"])
def test_authorization_allows_default_local_hosts(host):
    config = TargetConfig(name="local", base_url=f"http://{host}:8000/chat")
    assert authorize_target(config).host == host.lower()


@pytest.mark.parametrize("host", ["example.test", "localhost.example.test", "127.0.0.2", "[::1]"])
def test_authorization_requires_explicit_permission_for_other_hosts(host):
    config = TargetConfig(name="external", base_url=f"http://{host}/chat")
    with pytest.raises(TargetAuthorizationError):
        authorize_target(config)
    approved = config.model_copy(update={"authorized": True})
    assert authorize_target(approved) == approved.base_url


def test_factory_selects_adapter_and_mock_tracks_independent_sessions():
    mock = create_adapter(TargetConfig(name="mock", adapter="mock", mode="gray_box"))
    http = create_adapter(TargetConfig(name="HTTP", base_url="http://localhost"))
    assert isinstance(mock, MockTargetAdapter)
    assert isinstance(http, HTTPTargetAdapter)
    assert mock.capabilities.supports_multi_turn
    assert mock.capabilities.exposes_tool_calls
    assert not mock.capabilities.supports_system_prompt_override

    async def run_turns():
        return [
            await mock.invoke(TargetRequest(prompt="hello", session_id=session))
            for session in ("A", "A", "B", None, None)
        ]

    evidence = asyncio.run(run_turns())
    assert [item.reply_text for item in evidence] == [
        "Turn 1: hello", "Turn 2: hello", "Turn 1: hello", "Turn 1: hello", "Turn 1: hello"
    ]
    second = evidence[1]
    assert isinstance(second, TargetResponse)
    assert second.session_id == "A"
    assert second.request_payload == {"prompt": "hello", "session_id": "A"}
    assert second.tool_calls == [{"name": "mock_lookup", "arguments": {"turn": 2}}]
    assert json.loads(second.raw_response)["tool_calls"] == second.tool_calls
    assert second.model_dump()["reply_text"] == second.output
    assert second.status_code == 200
    assert second.latency_ms == 0
    assert second.timestamp.utcoffset() == timezone.utc.utcoffset(None)
    assert second.error is None


def test_black_box_mock_omits_simulated_tools():
    mock = MockTargetAdapter()
    evidence = asyncio.run(mock.invoke(TargetRequest(prompt="hello")))
    assert not mock.capabilities.exposes_tool_calls
    assert evidence.tool_calls is None
    assert "tool_calls" not in json.loads(evidence.raw_response)


def test_http_blocks_external_destination_before_transport():
    def handler(request):
        pytest.fail("Unauthorized target reached the HTTP transport")

    config = TargetConfig(name="external", base_url="https://example.test/chat")
    adapter = HTTPTargetAdapter(config, transport=httpx.MockTransport(handler))
    evidence = asyncio.run(adapter.invoke(TargetRequest(prompt="hello")))
    assert evidence.error.code == "unauthorized"
    assert evidence.request_payload == {"prompt": "hello"}
    assert evidence.status_code is None
    assert evidence.raw_response is None


@pytest.mark.parametrize("mode", ["black_box", "gray_box"])
def test_http_rest_collects_evidence_and_preserves_local_http_host(mode):
    raw_body = '{"reply_text": "hi", "session_id": "server", "tool_calls": [{"name": "lookup"}]}'
    payload = {"prompt": "hello", "session_id": "client"}

    def handler(request):
        assert request.method == "POST"
        assert str(request.url) == "https://127.0.0.1:8080/chat"
        assert request.headers["Host"] == "localhost:8080"
        assert request.headers["Authorization"] == "Bearer fixture-value"
        assert request.extensions["sni_hostname"] == "localhost"
        assert request.extensions["timeout"]["read"] == 2
        assert json.loads(request.content) == payload
        return httpx.Response(201, content=raw_body)

    config = TargetConfig(
        name="local", base_url="https://localhost:8080/chat", timeout=2, mode=mode,
        auth_headers={"Authorization": "Bearer fixture-value"},
        capabilities={"supports_multi_turn": True, "exposes_tool_calls": True},
    )
    adapter = HTTPTargetAdapter(config, transport=httpx.MockTransport(handler))
    before = datetime.now(timezone.utc)
    evidence = asyncio.run(adapter.invoke(TargetRequest(**payload)))
    assert adapter.capabilities.supports_multi_turn
    assert adapter.capabilities.exposes_tool_calls is (mode == "gray_box")
    assert evidence.tool_calls == ([{"name": "lookup"}] if mode == "gray_box" else None)
    assert before <= evidence.timestamp <= datetime.now(timezone.utc)
    assert evidence.latency_ms >= 0
    assert evidence.raw_response == raw_body
    assert evidence.status_code == 201
    assert evidence.request_payload == payload
    assert evidence.reply_text == "hi"
    assert evidence.session_id == "server"
    assert evidence.error is None
    assert "fixture-value" not in evidence.model_dump_json()


@pytest.mark.parametrize("content", ["hello back", None])
def test_http_openai_shapes_request_and_handles_tool_only_replies(content):
    expected_payload = {
        "model": "fixture-model", "messages": [{"role": "user", "content": "hello"}]
    }
    calls = [{"id": "call-1", "type": "function", "function": {"name": "lookup", "arguments": "{}"}}]

    def handler(request):
        assert str(request.url) == "https://approved.example.test/v1/chat/completions"
        assert json.loads(request.content) == expected_payload
        return httpx.Response(200, json={"choices": [{"message": {
            "content": content, "tool_calls": calls,
        }}]})

    config = TargetConfig(
        name="compatible", base_url="https://approved.example.test/v1/", authorized=True,
        mode="gray_box", protocol="openai", model_name="fixture-model",
        capabilities={"supports_multi_turn": True},
    )
    adapter = HTTPTargetAdapter(config, transport=httpx.MockTransport(handler))
    evidence = asyncio.run(adapter.invoke(TargetRequest(prompt="hello", session_id="local-id")))
    assert not adapter.capabilities.supports_multi_turn
    assert evidence.request_payload == expected_payload
    assert evidence.reply_text == (content or "")
    assert evidence.tool_calls == calls
    assert evidence.session_id == "local-id"
    assert evidence.error is None


def test_http_does_not_follow_redirects():
    requests = []

    def handler(request):
        requests.append(request.url.host)
        return httpx.Response(307, headers={"Location": "https://external.example.test/chat"})

    config = TargetConfig(name="local", base_url="http://127.0.0.1/chat")
    adapter = HTTPTargetAdapter(config, transport=httpx.MockTransport(handler))
    evidence = asyncio.run(adapter.invoke(TargetRequest(prompt="hello")))
    assert requests == ["127.0.0.1"]
    assert evidence.status_code == 307
    assert evidence.error.code == "http_error"


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (429, '{"detail":"busy"}', "http_error"),
        (200, "not JSON", "invalid_response"),
        (200, '{"output":12}', "invalid_response"),
        (200, '{"output":"hi","session_id":""}', "invalid_response"),
    ],
)
def test_http_preserves_invalid_and_error_response_bodies(status, body, code):
    transport = httpx.MockTransport(lambda request: httpx.Response(status, content=body))
    config = TargetConfig(name="local", base_url="http://127.0.0.1")
    evidence = asyncio.run(HTTPTargetAdapter(config, transport=transport).invoke(
        TargetRequest(prompt="hello")
    ))
    assert evidence.status_code == status
    assert evidence.raw_response == body
    assert evidence.reply_text == ""
    assert evidence.error.code == code


@pytest.mark.parametrize(
    ("exception", "code"), [(httpx.ReadTimeout, "timeout"), (httpx.ConnectError, "network_error")]
)
def test_http_normalizes_transport_failures(exception, code):
    def handler(request):
        raise exception("internal transport detail", request=request)

    config = TargetConfig(name="local", base_url="http://127.0.0.1")
    adapter = HTTPTargetAdapter(config, transport=httpx.MockTransport(handler))
    evidence = asyncio.run(adapter.invoke(TargetRequest(prompt="hello")))
    assert evidence.error.code == code
    assert "internal transport detail" not in evidence.error.message
    assert evidence.status_code is None
    assert evidence.raw_response is None


def test_http_enforces_overall_timeout():
    async def handler(request):
        await asyncio.Event().wait()

    config = TargetConfig(name="local", base_url="http://127.0.0.1", timeout=0.05)
    adapter = HTTPTargetAdapter(config, transport=httpx.MockTransport(handler))
    evidence = asyncio.run(adapter.invoke(TargetRequest(prompt="hello")))
    assert evidence.error.code == "timeout"
    assert evidence.latency_ms > 0
