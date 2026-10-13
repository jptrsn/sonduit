"""GET /api/health contract (unit-01 completion criterion; invariant 11 stack)."""


def test_health_returns_ok_with_db_unavailable(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "unavailable"}
