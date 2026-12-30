"""Abstract contract for interacting with a target application."""

from abc import ABC, abstractmethod

from .schemas import TargetRequest, TargetResponse


class TargetAdapter(ABC):
    """Translate between the normalized contract and a target's protocol."""

    @abstractmethod
    async def invoke(self, request: TargetRequest) -> TargetResponse:
        """Send one input and return the observable outcome."""
        raise NotImplementedError
