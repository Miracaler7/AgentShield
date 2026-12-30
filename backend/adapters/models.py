"""Validated target settings and declared capabilities."""

import re
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, SecretStr, field_validator, model_validator

TargetMode = Literal["black_box", "gray_box"]
LOCAL_TARGET_HOSTS = frozenset({"localhost", "127.0.0.1"})
_HEADER_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
_HEADER_VALUE = re.compile(r"[\x21-\x7e](?:[\x20-\x7e]*[\x21-\x7e])?")
_RESERVED_HEADERS = frozenset({
    "connection", "content-length", "content-type", "host", "proxy-authorization",
    "proxy-connection", "te", "trailer", "transfer-encoding", "upgrade",
})


class TargetCapabilities(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    supports_multi_turn: bool = False
    exposes_tool_calls: bool = False
    supports_system_prompt_override: bool = False


class TargetConfig(BaseModel):
    """Settings for a single target and its authorization decision."""

    model_config = ConfigDict(
        frozen=True, extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True
    )

    name: str = Field(min_length=1)
    adapter: Literal["http", "mock"] = "http"
    base_url: HttpUrl | None = None
    auth_headers: dict[str, SecretStr] = Field(default_factory=dict, repr=False)
    timeout: float = Field(default=10.0, gt=0, allow_inf_nan=False, strict=True)
    mode: TargetMode = "black_box"
    authorized: bool = Field(default=False, strict=True)
    protocol: Literal["rest", "openai"] = "rest"
    model_name: str | None = Field(default=None, min_length=1)
    capabilities: TargetCapabilities = Field(default_factory=TargetCapabilities)

    @field_validator("base_url", mode="before")
    @classmethod
    def validate_base_url(cls, value: str | HttpUrl | None) -> HttpUrl | None:
        if value is None:
            return None
        url = HttpUrl(value)
        source = urlsplit(str(value))
        if source.username is not None or source.password is not None:
            raise ValueError("base_url must not contain credentials")
        if url.username is not None or url.password is not None:
            raise ValueError("base_url must not contain credentials")
        if url.fragment is not None or url.query is not None:
            raise ValueError("base_url must not contain a query or fragment")
        if url.host in LOCAL_TARGET_HOSTS and source.hostname not in LOCAL_TARGET_HOSTS:
            raise ValueError("use localhost or 127.0.0.1 explicitly for local targets")
        return url

    @field_validator("auth_headers")
    @classmethod
    def validate_headers(cls, headers: dict[str, SecretStr]) -> dict[str, SecretStr]:
        seen = set()
        for name, value in headers.items():
            normalized = name.lower()
            if normalized in seen or normalized in _RESERVED_HEADERS:
                raise ValueError("auth_headers contains a reserved or duplicate header name")
            if not _HEADER_NAME.fullmatch(name):
                raise ValueError("auth_headers contains an invalid header name")
            if not _HEADER_VALUE.fullmatch(value.get_secret_value()):
                raise ValueError("auth_headers contains an invalid header value")
            seen.add(normalized)
        return headers

    @model_validator(mode="after")
    def validate_adapter_settings(self) -> Self:
        if self.adapter == "http" and self.base_url is None:
            raise ValueError("HTTP targets require base_url")
        if self.adapter == "http" and self.protocol == "openai" and self.model_name is None:
            raise ValueError("OpenAI-compatible targets require model_name")
        return self
