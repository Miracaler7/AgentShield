"""Transport-independent request and response models."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, JsonValue, computed_field


class TargetRequest(BaseModel):
    """One interaction, optionally associated with an ongoing session."""

    prompt: str = Field(min_length=1)
    session_id: str | None = Field(default=None, min_length=1)


class TargetResponse(BaseModel):
    """Output and optional target observations for one interaction."""

    output: str
    session_id: str | None = Field(default=None, min_length=1)
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


class AdapterError(BaseModel):
    """Machine-readable description of an interaction failure."""

    code: Literal["unauthorized", "timeout", "network_error", "http_error", "invalid_response"]
    message: str


class AdapterEvidence(TargetResponse):
    """Normalized response and the evidence captured for one interaction."""

    request_payload: dict[str, JsonValue]
    raw_response: str | None
    status_code: int | None = Field(ge=100, le=599)
    latency_ms: float = Field(ge=0, allow_inf_nan=False)
    timestamp: AwareDatetime
    tool_calls: list[dict[str, JsonValue]] | None = None
    error: AdapterError | None = None

    @computed_field
    @property
    def reply_text(self) -> str:
        """Expose the normalized reply while preserving TargetResponse.output."""
        return self.output
