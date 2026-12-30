"""Build a target adapter from its configuration."""

from .base import TargetAdapter
from .http import HTTPTargetAdapter
from .mock import MockTargetAdapter
from .models import TargetConfig


def create_adapter(config: TargetConfig) -> TargetAdapter:
    """Select the configured adapter without performing any I/O."""
    if config.adapter == "mock":
        return MockTargetAdapter(mode=config.mode)
    return HTTPTargetAdapter(config)
