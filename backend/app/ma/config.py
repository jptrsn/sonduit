"""Music Assistant connection settings (environment-driven, per AGENTS.md).

MA's base URL and access token come from the environment with sane defaults.
The access token is a long-lived token from the MA UI (Settings -> Profile);
every MA request carries it as ``Authorization: Bearer <token>``.
"""

import os
from dataclasses import dataclass
from urllib.parse import urlparse

BASE_URL_ENV = "MA_BASE_URL"
TOKEN_ENV = "MA_ACCESS_TOKEN"
STREAM_BASE_URL_ENV = "MA_STREAM_BASE_URL"
DEFAULT_BASE_URL = "http://homeassistant:2291"
# MA's stream server (unauthenticated, session-token-in-URL) listens on the
# API port + 2 by default (8095 -> 8097) when the default port is free.
STREAM_PORT_OFFSET = 2


@dataclass(frozen=True)
class MAConfig:
    """Where to reach Music Assistant and how to authenticate."""

    base_url: str
    access_token: str = ""
    stream_base_url: str | None = None
    timeout: float = 10.0

    @classmethod
    def from_env(cls) -> "MAConfig":
        base_url = os.environ.get(BASE_URL_ENV, DEFAULT_BASE_URL).strip().rstrip("/")
        if not base_url:
            base_url = DEFAULT_BASE_URL
        access_token = os.environ.get(TOKEN_ENV, "").strip()
        stream_base_url = os.environ.get(STREAM_BASE_URL_ENV, "").strip() or None
        if stream_base_url is None:
            port = urlparse(base_url).port
            if port is not None:
                stream_base_url = f"{base_url.rsplit(':', 1)[0]}:{port + STREAM_PORT_OFFSET}"
        return cls(
            base_url=base_url,
            access_token=access_token,
            stream_base_url=stream_base_url.rstrip("/") if stream_base_url else None,
        )

    @property
    def has_token(self) -> bool:
        """True when a Bearer header will be sent with every request."""
        return bool(self.access_token)

    @property
    def api_url(self) -> str:
        """The command API endpoint (MA serves all commands here)."""
        return f"{self.base_url}/api"
