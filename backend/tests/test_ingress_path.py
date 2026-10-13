"""X-Ingress-Path handling (invariant 10: all API and static routes honor it).

Serving both shapes is deliberate: HA's Ingress proxy sends requests without
the prefix in production, while local dev/curl sends the full path with the
header. Both must resolve to the same routes.
"""

INGRESS = {"X-Ingress-Path": "/api/sonduit"}


def test_api_under_ingress_prefix_is_served(client):
    response = client.get("/api/sonduit/api/health", headers=INGRESS)
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "unavailable"}


def test_api_without_header_is_served_at_bare_path(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "unavailable"}


def test_static_panel_under_ingress_prefix_is_served(client):
    response = client.get("/api/sonduit/", headers=INGRESS)
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Sonduit" in response.text


def test_static_panel_at_bare_root_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Sonduit" in response.text


def test_ingress_prefix_is_segment_aware(client):
    # Known-absent route: /api/sonduit-extra must NOT be treated as /api/sonduit.
    # (The positive tests above confirm the harness sees known-present routes.)
    response = client.get("/api/sonduit-extra/api/health", headers=INGRESS)
    assert response.status_code == 404


def test_header_without_leading_slash_is_normalized(client):
    response = client.get("/api/sonduit/api/health", headers={"X-Ingress-Path": "api/sonduit"})
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "unavailable"}
