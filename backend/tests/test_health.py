"""GET /api/health contract (unit-02 criterion: reports db: "ok")."""

import asyncio

from fastapi.testclient import TestClient

from app.main import create_app


def test_health_reports_db_ok(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "ok"}


def test_health_under_ingress_prefix_reports_db_ok(client):
    response = client.get("/api/sonduit/api/health", headers={"X-Ingress-Path": "/api/sonduit"})
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "ok"}


def test_health_reports_unavailable_when_database_is_closed(tmp_path):
    # The "unavailable" branch must stay reachable: a watchdog polling while
    # the DB is down must not read a false "ok".
    app = create_app(db_path=tmp_path / "closed.db")
    with TestClient(app) as test_client:
        assert test_client.get("/api/health").json()["db"] == "ok"
        asyncio.run(app.state.db.close())
        response = test_client.get("/api/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "db": "unavailable"}
