"""API-level tests for the MA surface (unit 03, criteria 1-6 over HTTP).

The app is built with a mocked MA client (httpx MockTransport, fixtures in
tests/ma_fixtures.py) — no live MA or network involved (AGENTS.md).
"""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.ma_fixtures import LOCAL, SPOTIFY, MockMA


@pytest.fixture
def ma_app(tmp_path) -> tuple[TestClient, MockMA]:
    """TestClient (lifespan-run) with a mocked MA client injected (invariant 8)."""
    mock = MockMA()
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app) as test_client:
        yield test_client, mock


def test_api_list_providers(ma_app) -> None:
    """Criterion 1 via the API: /api/providers lists music providers."""
    client, _ = ma_app
    response = client.get("/api/providers")
    assert response.status_code == 200
    providers = response.json()
    assert [p["provider_id"] for p in providers] == [LOCAL, SPOTIFY, "tidal--t"]
    local = next(p for p in providers if p["provider_id"] == LOCAL)
    # Unit 04: the response gains the install's scope flag.
    assert local == {
        "provider_id": LOCAL,
        # unit-01 (intent-8 fact 3): the fixture row now carries MA's real
        # local-disk domain; nothing in app/ branches on it (in_scope is the
        # enabled-flag rule), so this is a fixture+assert correction only.
        "domain": "filesystem_local",
        "name": "Local Files",
        "type": "music",
        "active": True,
        "in_scope": True,
    }


def test_api_list_providers_ingress_prefix(ma_app) -> None:
    """Invariant 10: the MA API works under the Ingress prefix."""
    client, _ = ma_app
    response = client.get("/ingress/api/providers", headers={"X-Ingress-Path": "/ingress"})
    assert response.status_code == 200
    assert [p["provider_id"] for p in response.json()] == [LOCAL, SPOTIFY, "tidal--t"]


def test_api_browse_provider_top_level(ma_app) -> None:
    """Criterion 2 via the API: browse a provider's top level."""
    client, mock = ma_app
    response = client.get(f"/api/providers/{LOCAL}/browse")
    assert response.status_code == 200
    items = response.json()
    assert any(i["is_folder"] and i["path"] == f"{LOCAL}://Music" for i in items)
    # The endpoint's own call is the last one recorded (startup reconcile
    # issues a leading `providers` call).
    _, body = mock.requests[-1]
    assert body["command"] == "music/browse"
    assert body["args"] == {"path": f"{LOCAL}://"}


def test_api_browse_deeper_path(ma_app) -> None:
    """Criterion 2 via the API: browse a deeper level by path."""
    client, _ = ma_app
    response = client.get(f"/api/providers/{LOCAL}/browse", params={"path": f"{LOCAL}://Music"})
    assert response.status_code == 200
    items = response.json()
    track = next(i for i in items if i["media_type"] == "track")
    assert track["track"]["title"] == "Midnight City"
    assert track["track"]["artwork_url"].startswith("http://ma.test:2291/imageproxy/")
    assert track["artist"] == "M83"


def test_api_search_combined_and_filtered(ma_app) -> None:
    """Criterion 3 via the API: combined results, optional provider filter."""
    client, mock = ma_app
    response = client.get("/api/search", params={"q": "midnight"})
    assert response.status_code == 200
    results = response.json()
    assert {r["provider"] for r in results} == {LOCAL, SPOTIFY}
    # Unit 04: the unfiltered search is restricted to the in-scope set
    # (here: both active providers, seeded enabled at start).
    _, body = mock.requests[-1]
    assert body["command"] == "music/search"
    assert body["args"]["providers"] == [LOCAL, SPOTIFY]
    # The provider filter passes through to MA.
    client.get("/api/search", params={"q": "midnight", "provider": SPOTIFY})
    _, body = mock.requests[-1]
    assert body["command"] == "music/search"
    assert body["args"]["providers"] == [SPOTIFY]


def test_api_stream_url(ma_app) -> None:
    """Criterion 4 via the API: token-bearing stream URL for an item."""
    client, mock = ma_app
    response = client.get(f"/api/providers/{LOCAL}/items/f-1/stream-url")
    assert response.status_code == 200
    stream = response.json()
    assert stream["stream_url"] == "http://ma.test:2291/preview?token=eyJ-preview.abc123"
    assert stream["uri"] == f"{LOCAL}://track/f-1"
    # The endpoint's own call is the last one recorded (startup reconcile
    # issues a leading `providers` call).
    _, body = mock.requests[-1]
    assert body["command"] == "music/tracks/preview"
    assert body["args"] == {"provider_instance_id_or_domain": LOCAL, "item_id": "f-1"}


def test_api_stream_url_quality(ma_app) -> None:
    """Criterion 4 via the API: quality passes through and is echoed back."""
    client, _ = ma_app
    response = client.get(
        f"/api/providers/{SPOTIFY}/items/T1/stream-url", params={"quality": "q320"}
    )
    assert response.status_code == 200
    assert response.json()["quality"] == "q320"


def test_api_search_requires_query(ma_app) -> None:
    """The search endpoint requires q (FastAPI validation, 422)."""
    client, _ = ma_app
    assert client.get("/api/search").status_code == 422


def test_ma_unreachable_returns_503_and_app_keeps_serving(tmp_path) -> None:
    """Criterion 6: MA down -> structured 503, rest of the app keeps serving."""
    mock = MockMA(fail="connect")
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app) as client:
        response = client.get("/api/providers")
        assert response.status_code == 503
        body = response.json()
        assert body["error"]["type"] == "ma_unavailable"
        assert "could not reach MA" in body["error"]["detail"]
        # The app keeps serving: health is untouched by the MA outage.
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/health").json() == {"status": "ok", "db": "ok"}


def test_ma_http_error_returns_502_and_app_keeps_serving(tmp_path) -> None:
    """Criterion 6: MA error response -> structured 502, app keeps serving."""
    mock = MockMA(fail="http500")
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app) as client:
        response = client.get("/api/search", params={"q": "anything"})
        assert response.status_code == 502
        body = response.json()
        assert body["error"]["type"] == "ma_error"
        assert "HTTP 500" in body["error"]["detail"]
        assert client.get("/api/health").status_code == 200
