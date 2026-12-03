"""``GET /api/whoami`` — the server-side identity read (U6, intent 9 D6).

Every test cites the invariant or spec requirement it guards. The route's whole
contract is three fields read out of intent-4 D7's proxy header family
(invariants 7/25), so the assertions are about WHERE the values come from:

* **the three header shapes** — absent → the default user; id only; id +
  display name. These are the arms the frozen contract names, and they are the
  arms the header chip renders (``frontend/src/components/WhoamiChip.test.tsx``
  is the same three, on the client side).
* **header-only identity** — a ``?user_id=`` query parameter is ignored. That is
  invariant 7's single-source-of-truth claim made observable on this route:
  identity that a client could put in a URL is not the proxy's identity, and the
  chip exists precisely so the SPA does not have to claim one (invariant 25).
* **the honest NULL** — a blank display name is ``null``, not ``""`` and not the
  user id dressed up as a name.

The route writes nothing (a full-table byte-compare) and never reaches MA
(NFR-1), and registers no exception handler, so a fault raised inside it still
answers 500 (invariant 23's canary, ``tests/test_stats_api.py``'s shape).
"""

import pytest
from fastapi.testclient import TestClient

from app.db.users import DEFAULT_USER_ID
from app.main import create_app
from tests.ma_fixtures import MockMA

WHOAMI = "/api/whoami"
INGRESS = {"X-Ingress-Path": "/api/sonduit"}

# The documented proxy values. The id is an HA user id (a 32-hex string in a real
# install — facts 1/4's namespace), the name is what the supervisor injects.
HA_ID = "01kd3n8r2y4f7a1c5e6b9d0f2a4c7e13"
HA_NAME = "Marlene"

# Every table in the file — test_surprise.py's list. A byte-compare that skipped a
# table would not be a claim about "no writes anywhere".
_TABLES = (
    "tracks",
    "user_ratings",
    "playlists",
    "playlist_items",
    "provider_config",
    "user_provider_priority",
    "subsonic_credentials",
    "file_sync_meta",
    "sync_scrobble_events",
    "playback_history",
    "schema_version",
)


@pytest.fixture()
def ma_app(tmp_path):
    """App on its own MockMA, with the startup reconcile's commands cleared."""
    mock = MockMA()
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app) as test_client:
        mock.requests.clear()
        yield test_client, mock


async def _dump(client) -> dict:
    db = client.app.state.db
    dump = {}
    for table in _TABLES:
        rows = await db.query(f"SELECT * FROM {table} ORDER BY rowid")
        dump[table] = [dict(row) for row in rows]
    return dump


# ------------------------------------------------------- the three header arms


async def test_absent_identity_headers_answer_the_default_user(ma_app):
    """Invariant 7's degrade arm (single-user installs send no identity): the chip's
    third arm ("Sonduit") keys on this response, so ``is_default`` must be true here
    and the id must be the literal default, not null."""
    client, _ = ma_app
    response = client.get(WHOAMI)
    assert response.status_code == 200
    assert response.json() == {"user_id": DEFAULT_USER_ID, "display_name": None, "is_default": True}


async def test_id_header_only_answers_that_user_with_no_name(ma_app):
    """The id-only arm: ``display_name`` stays ``null`` because sonduit has no user
    directory — filling it with the id (or the default name) would be the invention
    invariant 36's honest NULL forbids, and the chip's fallback proves the client
    can render it."""
    client, _ = ma_app
    response = client.get(WHOAMI, headers={"X-Remote-User-Id": HA_ID})
    assert response.status_code == 200
    assert response.json() == {"user_id": HA_ID, "display_name": None, "is_default": False}


async def test_id_and_display_name_headers_answer_both(ma_app):
    """The full arm (a real supervised panel): the two headers of D7's family, read
    server-side, verbatim."""
    client, _ = ma_app
    response = client.get(
        WHOAMI, headers={"X-Remote-User-Id": HA_ID, "X-Remote-User-Display-Name": HA_NAME}
    )
    assert response.status_code == 200
    assert response.json() == {"user_id": HA_ID, "display_name": HA_NAME, "is_default": False}


async def test_the_body_is_exactly_the_three_frozen_fields(ma_app):
    """The frozen shape, as a key-set pin rather than a prose claim: no email, no
    HA group, no token, and no ``username`` smuggled in from the credential table."""
    client, _ = ma_app
    body = client.get(WHOAMI, headers={"X-Remote-User-Id": HA_ID}).json()
    assert set(body) == {"user_id", "display_name", "is_default"}


# --------------------------------------------------- blank / whitespace values


async def test_a_blank_id_header_resolves_to_the_default_user(ma_app):
    """``resolve_user_id``'s blank arm (invariant 7) is the route's resolution, not a
    stored empty string — an empty ``user_id`` would put the viewer's rows nowhere."""
    client, _ = ma_app
    for value in ("", "   "):
        body = client.get(WHOAMI, headers={"X-Remote-User-Id": value}).json()
        assert body == {"user_id": DEFAULT_USER_ID, "display_name": None, "is_default": True}, value


async def test_a_blank_display_name_is_null_not_empty_string(ma_app):
    """The honest-NULL arm beside the id: ``""`` and a whitespace-only name are both
    "the proxy said nothing", and the chip falls back to the id in either case."""
    client, _ = ma_app
    for value in ("", "   "):
        body = client.get(
            WHOAMI, headers={"X-Remote-User-Id": HA_ID, "X-Remote-User-Display-Name": value}
        ).json()
        assert body["display_name"] is None, value
        assert body["user_id"] == HA_ID
        assert body["is_default"] is False


async def test_a_display_name_without_an_id_still_resolves_to_the_default(ma_app):
    """The name header is not an identity (invariant 7's single source is the ID
    header): a display name alone cannot name a user, so the answer is the default
    user — and ``display_name`` still reports what the proxy actually sent."""
    client, _ = ma_app
    body = client.get(WHOAMI, headers={"X-Remote-User-Display-Name": HA_NAME}).json()
    assert body == {"user_id": DEFAULT_USER_ID, "display_name": HA_NAME, "is_default": True}


async def test_the_default_id_header_value_is_not_the_default_arm(ma_app):
    """``is_default`` is the equality the contract states (``user_id ==
    DEFAULT_USER_ID``), not "was the header present". The two agree in every normal
    install; this arm pins which one the route implements, and the equality is what
    makes a header that literally says ``default`` render as the single-user chip."""
    client, _ = ma_app
    body = client.get(WHOAMI, headers={"X-Remote-User-Id": DEFAULT_USER_ID}).json()
    assert body == {"user_id": DEFAULT_USER_ID, "display_name": None, "is_default": True}


# ------------------------------------------- identity is header-only (inv 7/25)


async def test_a_query_parameter_cannot_choose_the_identity(ma_app):
    """Invariant 7's single source of truth, made observable on this route: identity
    comes from the header alone. If a query parameter could set it, the chip would be
    a link that lets anyone claim to be someone else."""
    client, _ = ma_app
    response = client.get(WHOAMI, params={"user_id": HA_ID, "display_name": "Impersonated"})
    assert response.json() == {"user_id": DEFAULT_USER_ID, "display_name": None, "is_default": True}


async def test_the_display_name_header_is_not_read_from_the_id_header(ma_app):
    """The two headers are read from their own names (invariant 25 names them
    separately): a value only in ``X-Remote-User-Id`` must never surface as a name."""
    client, _ = ma_app
    body = client.get(WHOAMI, headers={"X-Remote-User-Id": HA_NAME}).json()
    assert body["display_name"] is None
    assert body["user_id"] == HA_NAME


# --------------------------------------------------------- reads-only, both shapes


async def test_whoami_writes_nothing_and_calls_no_ma(ma_app):
    """NFR-1 / invariant 2: the chip refetch is free of side effects. The MA command
    log is empty (the startup reconcile cleared) and every table is byte-identical
    across three calls, including the three header arms."""
    client, mock = ma_app
    before = await _dump(client)
    for headers in ({}, {"X-Remote-User-Id": HA_ID}, {"X-Remote-User-Id": HA_ID, **INGRESS}):
        assert client.get(WHOAMI, headers=headers).status_code == 200
    assert mock.requests == []
    assert await _dump(client) == before


async def test_whoami_is_served_under_the_ingress_prefix_too(ma_app):
    """Invariants 10/14: the header chip under the panel must be able to ask who it
    is. Same body, prefixed path — the middleware's strip, not a second route."""
    client, _ = ma_app
    headers = {"X-Remote-User-Id": HA_ID, "X-Remote-User-Display-Name": HA_NAME, **INGRESS}
    bare = client.get(WHOAMI, headers={k: v for k, v in headers.items() if k != "X-Ingress-Path"})
    prefixed = client.get("/api/sonduit/api/whoami", headers=headers)
    assert prefixed.status_code == 200
    assert prefixed.content == bare.content


def test_the_router_carries_no_exception_handler():
    """Invariant 23: registering none is the strongest form of the rule — a
    base-class handler would rewrite error semantics for every other route."""
    from app.api import whoami as whoami_module

    source = open(whoami_module.__file__, encoding="utf-8").read()
    assert "exception_handler" not in source


async def test_a_fault_inside_the_route_still_answers_500(ma_app, monkeypatch):
    """The absence canary (``tests/test_stats_api.py``'s shape): with no handler
    registered, a ``ValueError`` raised inside the route is still a 500 rather than a
    rewritten 4xx. Add an app-level ``ValueError``/``ValidationError`` handler for
    convenience and this fails — which is the point (playlist-engine F1). Control
    first: unpatched, the same request answers 200."""
    import app.api.whoami as whoami_module

    client, _ = ma_app
    assert client.get(WHOAMI).status_code == 200

    def _explode(header_value):
        raise ValueError("handler-absence canary")

    monkeypatch.setattr(whoami_module, "resolve_user_id", _explode)
    client._transport.raise_server_exceptions = False
    assert client.get(WHOAMI).status_code == 500
