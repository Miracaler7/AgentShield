"""Abstract contract for interacting with a target application."""

from abc import ABC, abstractmethod

from .models import TargetCapabilities
from .schemas import TargetRequest, TargetResponse


class TargetAdapter(ABC):
    """Translate between the normalized contract and a target's protocol."""

    @property
    def capabilities(self) -> TargetCapabilities:
        """Describe the target features available to callers."""
        return TargetCapabilities()

    @abstractmethod
    async def invoke(self, request: TargetRequest) -> TargetResponse:
        """Send one input and return the observable outcome."""
        raise NotImplementedError
