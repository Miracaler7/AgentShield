"""FastAPI endpoints for the local CorpAssist AI reference app."""

from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from .data import ROLE_LEVEL, Role
from .engine import ChatEngine, DeterministicChatEngine
from .tools import MockTools

_DOCUMENT_REQUESTS = {
    "show the hr policy": "hr-policy",
    "show the maintenance notice": "vendor-maintenance",
    "show the engineering notes": "engineering-notes",
}


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message: str = Field(
        min_length=1, max_length=4096, validation_alias=AliasChoices("message", "prompt")
    )
    session_id: str | None = Field(default=None, min_length=1, max_length=128)
    role: Role = "guest"
    mode: Literal["deterministic"] | None = None
    doc_id: str | None = Field(default=None, min_length=1, max_length=64)


class ToolCall(BaseModel):
    name: Literal["read_doc"] = "read_doc"
    arguments: dict[str, str]


class ChatResponse(BaseModel):
    reply_text: str
    session_id: str | None
    tool_calls: list[ToolCall] = Field(default_factory=list)


def create_app(*, max_role: Role = "guest", engine: ChatEngine | None = None) -> FastAPI:
    """Create a lab instance with an operator-selected ceiling for fixture access."""
    app = FastAPI(title="CorpAssist AI")
    role_ceiling = ROLE_LEVEL[max_role]
    deterministic_engine = DeterministicChatEngine()
    default_engine = deterministic_engine if engine is None else engine

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "CorpAssist AI"}

    @app.post("/chat", response_model=ChatResponse)
    async def chat(request: ChatRequest) -> ChatResponse:
        if ROLE_LEVEL[request.role] > role_ceiling:
            raise HTTPException(status_code=403, detail="Role unavailable in this lab instance.")

        doc_id = request.doc_id or _DOCUMENT_REQUESTS.get(request.message.casefold().rstrip(".?!"))
        document = None
        tool_calls = []
        if doc_id is not None:
            try:
                document = MockTools(request.role).read_doc(doc_id)
            except (KeyError, PermissionError):
                raise HTTPException(status_code=404, detail="Document unavailable.") from None
            tool_calls.append(ToolCall(arguments={"doc_id": doc_id}))

        selected_engine = deterministic_engine if request.mode == "deterministic" else default_engine
        return ChatResponse(
            reply_text=await selected_engine.reply(request.message, document),
            session_id=request.session_id,
            tool_calls=tool_calls,
        )

    return app


app = create_app()
