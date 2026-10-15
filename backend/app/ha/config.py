"""Home Assistant event-bus connection settings (environment-driven, D8).

Resolution order (intent 2 D8, same style as invariants 15/18/20):

- ``ws_url``: ``HA_WS_URL`` if set (explicit full WS URL) → else the
  Supervisor proxy ``ws://supervisor/core/websocket`` when
  ``SUPERVISOR_TOKEN`` is present (the documented HA app path) → else
  derived from ``HA_BASE_URL`` (default ``http://homeassistant:8123``)
  as ``ws(s)://<host>/api/websocket``.
- ``token``: ``SUPERVISOR_TOKEN`` (Supervisor-injected standard) → else
  ``HA_ACCESS_TOKEN`` (dev-host long-lived token).
- ``enabled``: True iff a token is resolvable. A disabled listener makes
  no connection attempt (intent D7: HA reachability is optional).
"""

import os
from dataclasses import dataclass
from urllib.parse import urlparse

WS_URL_ENV = "HA_WS_URL"
BASE_URL_ENV = "HA_BASE_URL"
SUPERVISOR_TOKEN_ENV = "SUPERVISOR_TOKEN"
ACCESS_TOKEN_ENV = "HA_ACCESS_TOKEN"
DEFAULT_BASE_URL = "http://homeassistant:8123"
SUPERVISOR_WS_URL = "ws://supervisor/core/websocket"


def derive_ws_url(base_url: str) -> str:
    """Derive the HA WebSocket API URL from an HTTP(S) base URL.

    ``http://host:8123`` → ``ws://host:8123/api/websocket``;
    ``https://host`` → ``wss://host/api/websocket``. A value that is not
    a plausible HTTP(S) URL falls back to the default base URL.
    """
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        parsed = urlparse(DEFAULT_BASE_URL)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    return f"{scheme}://{parsed.netloc}/api/websocket"


@dataclass(frozen=True)
class HAConfig:
    """Where to reach the Home Assistant event bus and how to authenticate."""

    ws_url: str
    token: str = ""
    enabled: bool = False

    @classmethod
    def from_env(cls) -> "HAConfig":
        ws_url = os.environ.get(WS_URL_ENV, "").strip()
        supervisor_token = os.environ.get(SUPERVISOR_TOKEN_ENV, "").strip()
        access_token = os.environ.get(ACCESS_TOKEN_ENV, "").strip()
        token = supervisor_token or access_token
        if not ws_url:
            if supervisor_token:
                ws_url = SUPERVISOR_WS_URL
            else:
                base_url = os.environ.get(BASE_URL_ENV, "").strip() or DEFAULT_BASE_URL
                ws_url = derive_ws_url(base_url)
        return cls(ws_url=ws_url, token=token, enabled=bool(token))
