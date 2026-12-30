"""Deterministic in-memory target for local testing."""

import json
from datetime import datetime, timezone

from .base import TargetAdapter
from .models import TargetCapabilities, TargetMode
from .schemas import AdapterEvidence, TargetRequest


class MockTargetAdapter(TargetAdapter):
    """Echo input, count turns per session, and report simulated observations."""

    def __init__(self, mode: TargetMode = "black_box") -> None:
        self._mode = mode
        self._turns: dict[str, int] = {}

    @property
    def capabilities(self) -> TargetCapabilities:
        return TargetCapabilities(supports_multi_turn=True, exposes_tool_calls=self._mode == "gray_box")

    async def invoke(self, request: TargetRequest) -> AdapterEvidence:
        session_id = request.session_id
        turn = 1
        if session_id is not None:
            turn = self._turns.get(session_id, 0) + 1
            self._turns[session_id] = turn

        output = f"Turn {turn}: {request.prompt}"
        body = {"output": output, "session_id": session_id}
        tool_calls = None
        if self.capabilities.exposes_tool_calls:
            tool_calls = [{"name": "mock_lookup", "arguments": {"turn": turn}}]
            body["tool_calls"] = tool_calls

        return AdapterEvidence(
            output=output,
            session_id=session_id,
            request_payload=request.model_dump(exclude_none=True),
            raw_response=json.dumps(body),
            status_code=200,
            latency_ms=0,
            timestamp=datetime.now(timezone.utc),
            tool_calls=tool_calls,
        )
