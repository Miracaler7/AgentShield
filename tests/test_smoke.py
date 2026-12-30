"""Offline checks for package discovery and the adapter contract."""

import asyncio
from importlib import import_module

import pytest
from pydantic import ValidationError

from backend.adapters import TargetAdapter, TargetRequest, TargetResponse


class EchoAdapter(TargetAdapter):
    async def invoke(self, request: TargetRequest) -> TargetResponse:
        return TargetResponse(output=request.prompt, session_id=request.session_id)


def test_backend_packages_import() -> None:
    for package in ("adapters", "scanner", "evaluators", "defense", "api", "models", "reports"):
        import_module(f"backend.{package}")


def test_adapter_requires_an_implementation() -> None:
    with pytest.raises(TypeError):
        TargetAdapter()


def test_adapter_round_trip() -> None:
    request = TargetRequest(prompt="hello", session_id="local-session")
    response = asyncio.run(EchoAdapter().invoke(request))

    assert response.model_dump() == {
        "output": "hello",
        "session_id": "local-session",
        "metadata": {},
    }


def test_request_requires_a_prompt() -> None:
    with pytest.raises(ValidationError):
        TargetRequest(prompt="")
