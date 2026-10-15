"""HAConfig.from_env() resolution order (intent 2 D8, unit 01 criterion 1).

Guards: ``HA_WS_URL`` override > supervisor proxy (when SUPERVISOR_TOKEN
present) > HA_BASE_URL-derived; token SUPERVISOR_TOKEN > HA_ACCESS_TOKEN;
no token → enabled=False.
"""

import pytest

from app.ha.config import HAConfig, derive_ws_url

HA_ENV_VARS = ("HA_WS_URL", "HA_BASE_URL", "SUPERVISOR_TOKEN", "HA_ACCESS_TOKEN")


def _clear_ha_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in HA_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def test_ws_url_explicit_override_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ha_env(monkeypatch)
    monkeypatch.setenv("HA_WS_URL", "ws://custom:9999/api/websocket")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sup")
    config = HAConfig.from_env()
    assert config.ws_url == "ws://custom:9999/api/websocket"
    assert config.token == "sup"
    assert config.enabled is True


def test_ws_url_supervisor_proxy_when_supervisor_token(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ha_env(monkeypatch)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sup")
    config = HAConfig.from_env()
    assert config.ws_url == "ws://supervisor/core/websocket"
    assert config.token == "sup"
    assert config.enabled is True


def test_ws_url_derived_from_ha_base_url_http(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ha_env(monkeypatch)
    monkeypatch.setenv("HA_BASE_URL", "http://ha.local:8123")
    monkeypatch.setenv("HA_ACCESS_TOKEN", "lt")
    config = HAConfig.from_env()
    assert config.ws_url == "ws://ha.local:8123/api/websocket"
    assert config.token == "lt"
    assert config.enabled is True


def test_ws_url_derived_from_ha_base_url_https(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ha_env(monkeypatch)
    monkeypatch.setenv("HA_BASE_URL", "https://ha.example.org")
    config = HAConfig.from_env()
    assert config.ws_url == "wss://ha.example.org/api/websocket"
    assert config.token == ""
    assert config.enabled is False


def test_ws_url_default_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ha_env(monkeypatch)
    config = HAConfig.from_env()
    assert config.ws_url == "ws://homeassistant:8123/api/websocket"
    assert config.enabled is False


def test_ws_url_malformed_base_url_falls_back_to_default(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ha_env(monkeypatch)
    monkeypatch.setenv("HA_BASE_URL", "not-a-url")
    config = HAConfig.from_env()
    assert config.ws_url == "ws://homeassistant:8123/api/websocket"


def test_token_supervisor_wins_over_access_token(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ha_env(monkeypatch)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sup")
    monkeypatch.setenv("HA_ACCESS_TOKEN", "lt")
    config = HAConfig.from_env()
    assert config.token == "sup"
    assert config.enabled is True


def test_token_access_token_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ha_env(monkeypatch)
    monkeypatch.setenv("HA_ACCESS_TOKEN", "lt")
    config = HAConfig.from_env()
    assert config.token == "lt"
    assert config.enabled is True


def test_no_token_means_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_ha_env(monkeypatch)
    config = HAConfig.from_env()
    assert config.token == ""
    assert config.enabled is False


def test_derive_ws_url_schemes() -> None:
    assert derive_ws_url("http://ha:8123") == "ws://ha:8123/api/websocket"
    assert derive_ws_url("https://ha:8123/") == "wss://ha:8123/api/websocket"
    assert derive_ws_url("gopher://ha") == "ws://homeassistant:8123/api/websocket"
