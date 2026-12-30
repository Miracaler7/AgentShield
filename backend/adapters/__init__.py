"""Target-independent interface for sending requests and receiving observations."""

from .base import TargetAdapter
from .factory import create_adapter
from .http import HTTPTargetAdapter
from .mock import MockTargetAdapter
from .models import TargetCapabilities, TargetConfig
from .schemas import AdapterError, AdapterEvidence, TargetRequest, TargetResponse

__all__ = [
    "AdapterError",
    "AdapterEvidence",
    "HTTPTargetAdapter",
    "MockTargetAdapter",
    "TargetAdapter",
    "TargetCapabilities",
    "TargetConfig",
    "TargetRequest",
    "TargetResponse",
    "create_adapter",
]
