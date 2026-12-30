"""Transport-independent request and response models."""

from pydantic import BaseModel, Field, JsonValue


class TargetRequest(BaseModel):
    """One interaction, optionally associated with an ongoing session."""

    prompt: str = Field(min_length=1)
    session_id: str | None = Field(default=None, min_length=1)


class TargetResponse(BaseModel):
    """Output and optional target observations for one interaction."""

    output: str
    session_id: str | None = Field(default=None, min_length=1)
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
