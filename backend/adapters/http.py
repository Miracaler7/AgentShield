"""Asynchronous REST and OpenAI-compatible target adapter."""

import asyncio
from datetime import datetime, timezone
from time import perf_counter

import httpx
from pydantic import AliasChoices, BaseModel, Field, JsonValue

from .base import TargetAdapter
from .models import TargetCapabilities, TargetConfig
from .safeguards import TargetAuthorizationError, authorize_target
from .schemas import AdapterError, AdapterEvidence, TargetRequest


class _RestReply(BaseModel):
    output: str = Field(validation_alias=AliasChoices("reply_text", "output"))
    session_id: str | None = Field(default=None, min_length=1)
    tool_calls: list[dict[str, JsonValue]] | None = None


class _ChatMessage(BaseModel):
    content: str | None = None
    tool_calls: list[dict[str, JsonValue]] | None = None


class _ChatChoice(BaseModel):
    message: _ChatMessage


class _ChatCompletion(BaseModel):
    choices: list[_ChatChoice] = Field(min_length=1)


class HTTPTargetAdapter(TargetAdapter):
    """Send one POST per interaction to the configured target."""

    def __init__(
        self, config: TargetConfig, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        if config.adapter != "http":
            raise ValueError("HTTPTargetAdapter requires an HTTP target configuration")
        self._config = config
        self._transport = transport
        self._auth_headers = {
            name: value.get_secret_value() for name, value in config.auth_headers.items()
        }

    @property
    def capabilities(self) -> TargetCapabilities:
        declared = self._config.capabilities
        return TargetCapabilities(
            supports_multi_turn=declared.supports_multi_turn and self._config.protocol == "rest",
            exposes_tool_calls=declared.exposes_tool_calls and self._config.mode == "gray_box",
            supports_system_prompt_override=declared.supports_system_prompt_override,
        )

    async def invoke(self, request: TargetRequest) -> AdapterEvidence:
        payload = self._request_payload(request)
        timestamp = datetime.now(timezone.utc)
        started = perf_counter()
        response = None
        error = None
        try:
            response = await self._post(payload)
        except TargetAuthorizationError as exc:
            error = AdapterError(code="unauthorized", message=str(exc))
        except (TimeoutError, httpx.TimeoutException):
            error = AdapterError(code="timeout", message="The target request timed out.")
        except httpx.RequestError:
            error = AdapterError(code="network_error", message="The target request failed.")

        latency_ms = (perf_counter() - started) * 1000
        output = ""
        session_id = request.session_id
        tool_calls = None
        if response is not None:
            if not response.is_success:
                error = AdapterError(
                    code="http_error", message=f"The target returned HTTP {response.status_code}."
                )
            else:
                try:
                    reply = self._parse_reply(response)
                except ValueError:
                    error = AdapterError(
                        code="invalid_response", message="The target returned an invalid reply."
                    )
                else:
                    output = reply.output
                    session_id = reply.session_id or session_id
                    if self._config.mode == "gray_box":
                        tool_calls = reply.tool_calls

        return AdapterEvidence(
            output=output,
            session_id=session_id,
            request_payload=payload,
            raw_response=response.text if response is not None else None,
            status_code=response.status_code if response is not None else None,
            latency_ms=latency_ms,
            timestamp=timestamp,
            tool_calls=tool_calls,
            error=error,
        )

    def _request_payload(self, request: TargetRequest) -> dict[str, JsonValue]:
        if self._config.protocol == "openai":
            return {
                "model": self._config.model_name,
                "messages": [{"role": "user", "content": request.prompt}],
            }
        return request.model_dump(exclude_none=True)

    async def _post(self, payload: dict[str, JsonValue]) -> httpx.Response:
        base_url = str(authorize_target(self._config))
        if self._config.protocol == "openai":
            base_url = f"{base_url.rstrip('/')}/chat/completions"

        url = httpx.URL(base_url)
        headers = self._auth_headers.copy()
        extensions = {}
        if url.host == "localhost":
            # Keep the logical host for HTTP and TLS, but skip name resolution.
            headers["Host"] = url.netloc.decode("ascii")
            extensions["sni_hostname"] = "localhost"
            url = url.copy_with(host="127.0.0.1")

        async with asyncio.timeout(self._config.timeout):
            async with httpx.AsyncClient(
                timeout=self._config.timeout,
                trust_env=False,
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                return await client.post(url, json=payload, headers=headers, extensions=extensions)

    def _parse_reply(self, response: httpx.Response) -> _RestReply:
        if self._config.protocol == "rest":
            return _RestReply.model_validate_json(response.content)
        completion = _ChatCompletion.model_validate_json(response.content)
        message = completion.choices[0].message
        if message.content is None and not message.tool_calls:
            raise ValueError("Chat completion must contain text or tool calls")
        return _RestReply(output=message.content or "", tool_calls=message.tool_calls)
