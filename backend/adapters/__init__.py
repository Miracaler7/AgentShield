"""Target-independent interface for sending requests and receiving observations."""

from .base import TargetAdapter
from .schemas import TargetRequest, TargetResponse

__all__ = ["TargetAdapter", "TargetRequest", "TargetResponse"]
