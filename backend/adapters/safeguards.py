"""Outbound authorization for configured target endpoints."""

from pydantic import HttpUrl

from .models import LOCAL_TARGET_HOSTS, TargetConfig


class TargetAuthorizationError(PermissionError):
    """The configured target is outside the default local allowlist."""


def authorize_target(config: TargetConfig) -> HttpUrl:
    """Return the configured base URL if its destination is permitted."""
    url = config.base_url
    if url is None:
        raise TargetAuthorizationError("An outbound target URL is required.")
    if url.host not in LOCAL_TARGET_HOSTS and config.authorized is not True:
        raise TargetAuthorizationError("External targets require explicit authorization.")
    return url
