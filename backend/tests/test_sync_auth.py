"""Sync credential gate + router skeleton (local-file-sync unit-02, intent-8 D1/D2).

Pins the frozen contract: ``Authorization: Bearer <apiKey>`` (sha256 hexdigest
against ``api_key_hash``, via the existing ``get_by_api_key``) and
``Authorization: Basic base64(user:pass)`` (clear or ``enc:``-hex, through the
IMPORTED ``app.subsonic.auth`` helpers), over the existing
``subsonic_credentials`` table; every other/missing/malformed Authorization
header, unknown user/key, wrong secret and blank-secret row answers 401 with
the exact structured body, through a handler registered for the
``SyncUnauthorized`` class only (invariant 23).

Invariant/requirement each group guards:
- identity is the credential row, never a header — intent-8 D1, invariant 25
  generalized (a direct sync client is outside the proxy trust domain);
- the exact 401 body + specific-class-only registration — invariant 23;
- 401-until-configured — intent-8 D2 ("off until configured", the same shape
  as Subsonic's 40);
- no secret ever logged — D1's constant-time discipline (R5's sibling);
- bare + ``X-Ingress-Path`` duality — invariants 10/14.
"""

import base64
import hashlib
import logging
from pathlib import Path

import pytest
from starlette.datastructures import Headers
from starlette.requests import Request

from app.db.subsonic_credentials import create_api_key_hash, upsert_bootstrap
from app.main import create_app
from app.subsonic.auth import _check_password, _password_from_param
from app.sync.api import router as sync_router
from app.sync.auth import SyncUnauthorized, authenticate_sync
from tests.ma_fixtures import MockMA

USER_ID_A = "usr-alpha"
USER_A = "alice"
PASS_A = "sesame"
KEY_A = "a" * 40
USER_ID_B = "usr-beta"
USER_B = "bob"
PASS_B = "sesame-b"
KEY_B = "b" * 40
BLANK_ID = "usr-blank"
BLANK_USER = "blankuser"
BLANK_KEY = "d" * 40

PING = "/api/sync/ping"
UNAUTHORIZED = {
    "error": {
        "type": "sync_unauthorized",
        "detail": "Valid sync credentials are required",
    }
}
INGRESS = {"X-Ingress-Path": "/api/sonduit"}


async def _seed(client):
    """Three credential rows: two complete, one blank-secret (the intent-6 trap)."""
    await upsert_bootstrap(client.app.state.db, USER_ID_A, USER_A, PASS_A, [KEY_A])
    await upsert_bootstrap(client.app.state.db, USER_ID_B, USER_B, PASS_B, [KEY_B])
    await upsert_bootstrap(client.app.state.db, BLANK_ID, BLANK_USER, "", [BLANK_KEY])


def _bearer(key):
    return {"Authorization": f"Bearer {key}"}


def _basic(username, password):
    token = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
    return {"Authorization": f"Basic {token}"}


def _enc(value):
    return "enc:" + value.encode("utf-8").hex()


# ----------------------------------------------------- header-visibility spy
# D1's pin needs more than "the response is right": the gate must never even
# LOOK at X-Remote-User-*, so the test records every header name the module
# touches and asserts none of them is a remote-user header.


class _RecordingHeaders(Headers):
    def __init__(self, raw):
        super().__init__(raw=raw)
        self.accessed: list[str] = []

    def __getitem__(self, key):
        self.accessed.append(str(key).lower())
        return super().__getitem__(key)

    def get(self, key, default=None):
        self.accessed.append(str(key).lower())
        return super().get(key, default)

    def __contains__(self, key):
        self.accessed.append(str(key).lower())
        return super().__contains__(key)


class _SpyRequest(Request):
    """A Request whose header lookups are recorded (never a mock: real Headers)."""

    @property
    def headers(self) -> _RecordingHeaders:
        if not hasattr(self, "_spy_headers"):
            self._spy_headers = _RecordingHeaders(self.scope.get("headers", []))
        return self._spy_headers


def _request(authorization: str | None, *, extra: dict[str, str] | None = None) -> _SpyRequest:
    raw: list[tuple[bytes, bytes]] = []
    if authorization is not None:
        raw.append((b"authorization", authorization.encode("latin-1")))
    for name, value in (extra or {}).items():
        raw.append((name.lower().encode("latin-1"), value.encode("latin-1")))
    scope = {
        "type": "http",
        "http_type": "http",
        "headers": raw,
        "query_string": b"",
        "path": PING,
        "method": "GET",
    }
    return _SpyRequest(scope)


def _remote_user_lookups(request: _SpyRequest) -> list[str]:
    return [name for name in request.headers.accessed if name.startswith("x-remote-user")]


# ------------------------------------------------------------ positive arms


async def test_bearer_api_key_authenticates_the_rows_user(client):
    """D1: apiKey against the at-rest sha256 list; the row's user_id is the identity."""
    await _seed(client)
    response = client.get(PING, headers=_bearer(KEY_A))
    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True, "user_id": USER_ID_A}


async def test_basic_clear_password_authenticates_the_rows_user(client):
    await _seed(client)
    response = client.get(PING, headers=_basic(USER_A, PASS_A))
    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True, "user_id": USER_ID_A}


async def test_basic_enc_hex_password_authenticates(client):
    """intent-6 D2's ``p`` semantics (``enc:``+hex-of-utf8) ride the imported helpers."""
    await _seed(client)
    response = client.get(PING, headers=_basic(USER_A, _enc(PASS_A)))
    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True, "user_id": USER_ID_A}


async def test_second_credential_row_yields_its_own_user_id(client):
    """Identity pin: a second row authenticates as ITSELF (username is UNIQUE)."""
    await _seed(client)
    for headers, expected in (
        (_bearer(KEY_B), USER_ID_B),
        (_basic(USER_B, PASS_B), USER_ID_B),
        (_bearer(KEY_A), USER_ID_A),
        (_basic(USER_A, PASS_A), USER_ID_A),
    ):
        response = client.get(PING, headers=headers)
        assert response.status_code == 200, (headers, response.text)
        assert response.json() == {"ok": True, "user_id": expected}


async def test_api_key_auth_needs_only_the_at_rest_digest_shape(client):
    """Build step 1: the Bearer arm reads the row's ``api_key_hash`` = sha256 hexdigest."""
    key = "e" * 40
    stamp = "2026-11-28T00:00:00.000000Z"
    async with client.app.state.db.transaction():
        await client.app.state.db.execute(
            "INSERT INTO subsonic_credentials"
            " (user_id, username, password_secret, api_key_hash, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            ("usr-raw", "rawuser", "unused", create_api_key_hash(key), stamp, stamp),
        )
    row = await client.app.state.db.query(
        "SELECT api_key_hash FROM subsonic_credentials WHERE username = ?", ("rawuser",)
    )
    assert row[0]["api_key_hash"] == hashlib.sha256(key.encode("utf-8")).hexdigest()
    response = client.get(PING, headers=_bearer(key))
    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True, "user_id": "usr-raw"}


@pytest.mark.parametrize("header", ["bearer " + KEY_A, "bEaReR " + KEY_A, "basic " + "AAAA"])
async def test_authorization_scheme_is_matched_exactly(client, header):
    """The frozen contract names the two schemes literally and refuses "any
    other" header, so the match is exact rather than the RFC 9110
    case-insensitive one: widening the accepted credential surface is not this
    unit's call (see the report's ASSUMPTIONS). A real client of sonduit's own
    sends the canonical spelling; a lowercase scheme is refused, not trusted."""
    await _seed(client)
    await _refused(client, {"Authorization": header}, secrets=[KEY_A])


# ---------------------------------------------------- registered-route control
# The two-claim rule: 401s only mean "the gate refused" if the same harness
# answers 200 for a known-good credential — otherwise they are a 404 shadow.


async def test_ping_is_a_registered_route_not_a_404_shadow(client):
    await _seed(client)
    good = client.get(PING, headers=_bearer(KEY_A))
    assert good.status_code == 200
    assert good.json() == {"ok": True, "user_id": USER_ID_A}
    # And the gate is route-specific: an UNREGISTERED sync path keeps FastAPI's
    # 404 (the 401 below is the gate speaking, not every /api/sync/* shape).
    client._transport.raise_server_exceptions = False
    missing = client.get("/api/sync/nope", headers=_bearer(KEY_A))
    assert missing.status_code == 404


async def test_router_carries_the_frozen_prefix_and_tag():
    assert sync_router.prefix == "/api/sync"
    assert sync_router.tags == ["sync"]
    paths = {route.path for route in sync_router.routes}
    # Unit-03's manifest route, unit-05's file route and unit-06's scrobbles
    # route attach to this router, exactly as this unit's docstring anticipated
    # ("the U3-U6 route modules attach to this router later"). The pin's meaning
    # is unchanged — the router carries NOTHING else.
    assert paths == {
        "/api/sync/ping",
        "/api/sync/manifest",
        "/api/sync/file/{track_id}",
        "/api/sync/scrobbles",
    }


# ------------------------------------------------------------- failure arms


async def _refused(client, headers, *, secrets=()):
    """One 401 arm, with the no-500 and no-secret pins attached.

    ``raise_server_exceptions = False`` makes an escaping exception observable
    as a 500 instead of re-raising into the test (the playlists canary's
    pattern), so "no 500 anywhere" is actually asserted rather than assumed.
    """
    client._transport.raise_server_exceptions = False
    response = client.get(PING, headers=headers)
    assert response.status_code == 401, (headers, response.status_code, response.text)
    assert response.json() == UNAUTHORIZED
    for secret in secrets:
        assert secret not in response.text
    return response


async def test_no_authorization_header_is_401(client):
    await _seed(client)
    await _refused(client, {})


async def test_unknown_api_key_is_401(client):
    await _seed(client)
    await _refused(client, _bearer("c" * 40), secrets=["c" * 40])


async def test_wrong_password_is_401(client):
    await _seed(client)
    await _refused(client, _basic(USER_A, "not-sesame"), secrets=["not-sesame", PASS_A])


async def test_wrong_password_enc_hex_is_401(client):
    """The ``enc:`` arm must reject too — decoding happens before the compare."""
    await _seed(client)
    await _refused(client, _basic(USER_A, _enc("not-sesame")), secrets=["not-sesame", PASS_A])


async def test_unknown_username_is_401(client):
    await _seed(client)
    await _refused(client, _basic("nobody", PASS_A), secrets=[PASS_A])


async def test_username_case_insensitive_but_password_still_checked(client):
    """``get_by_username`` is NOCASE (the subsonic precedent the gate reuses);
    the secret still has to match."""
    await _seed(client)
    ok = client.get(PING, headers=_basic("ALIcE", PASS_A))
    assert ok.status_code == 200, ok.text
    assert ok.json() == {"ok": True, "user_id": USER_ID_A}
    await _refused(client, _basic("ALIcE", PASS_B), secrets=[PASS_B])


async def test_blank_secret_row_never_authenticates_basic(client):
    """The intent-6 blank-secret trap, same shape: ``_check_password("", "")``
    would compare two empty strings and PASS, so the gate refuses a blank
    secret before any comparison. The apiKey arm never reads the secret, so it
    stays open (the proof half of this test)."""
    await _seed(client)
    await _refused(client, _basic(BLANK_USER, ""), secrets=[])
    await _refused(client, _basic(BLANK_USER, "anything"))
    await _refused(client, _basic(BLANK_USER, _enc("")))
    api_key = client.get(PING, headers=_bearer(BLANK_KEY))
    assert api_key.status_code == 200, api_key.text
    assert api_key.json() == {"ok": True, "user_id": BLANK_ID}


@pytest.mark.parametrize(
    "header",
    [
        "Bearer",  # scheme alone, no credential
        "Bearer ",  # scheme + empty credential
        "Bearer extra spaces",  # more than scheme + token
        "Basic",  # scheme alone
        "Basic @@@@",  # not base64 at all
        "Basic Y",  # invalid base64 length -> binascii.Error
        "Basic " + base64.b64encode(b"no-colon-here").decode(),  # no user:pass separator
        "Basic " + base64.b64encode(b"\xff\xfe:\xff").decode(),  # non-UTF8 payload
        "Basic " + base64.b64encode(b":").decode(),  # blank username AND password
        "Basic " + base64.b64encode(f"{USER_A}:wrong".encode()).decode(),  # wrong password
        b"Bearer caf\xc3\xa9",  # non-ASCII credential (the compare_digest TypeError class)
        b"Basic ZXJy\xc3\xb6r",  # non-ASCII base64 payload
        "Basic YWxpY2U6 c2VzYW1l",  # whitespace inside the blob: validate=True refuses it,
        # validate=False would silently DISCARD the space and authenticate as alice
        "Basic YWxpY2U6\nc2VzYW1l",  # newline-folded variant of the same trick
        "Digest username=alice",  # unsupported scheme
        "Negotiate",
        "",  # header present but empty
        "Bearer Bearer",  # token that repeats the scheme
    ],
)
async def test_malformed_or_unsupported_authorization_is_401_not_500(client, header):
    """Build step 1's malformed arms, no-500 pin included (malformed base64
    and non-UTF8 payloads included)."""
    await _seed(client)
    await _refused(client, {"Authorization": header}, secrets=[PASS_A, KEY_A])


async def test_credentials_are_not_accepted_from_query_params(client):
    """D1: the Authorization header is the only carrier — a ``?apiKey=``/``?p=``
    Subsonic-style request is not a sync credential."""
    await _seed(client)
    client._transport.raise_server_exceptions = False
    response = client.get(PING, params={"apiKey": KEY_A, "u": USER_A, "p": PASS_A})
    assert response.status_code == 401
    assert response.json() == UNAUTHORIZED


async def test_no_credentials_bootstrapped_answers_401(client):
    """D2's "off until configured": the conftest scrubs SUBSONIC_*, so this DB
    has no rows at all — the surface answers 401 rather than 503/404."""
    rows = await client.app.state.db.query("SELECT * FROM subsonic_credentials")
    assert rows == []
    response = client.get(PING, headers=_bearer(KEY_A))
    assert response.status_code == 401
    assert response.json() == UNAUTHORIZED
    # Harness canary: the same client answers 200 once a row exists.
    await _seed(client)
    assert client.get(PING, headers=_bearer(KEY_A)).status_code == 200


# -------------------------------------------------- identity is never a header


async def test_spoofed_remote_user_header_changes_nothing(client):
    """Invariant 25 generalized: identical request + ``X-Remote-User-Id`` →
    still the credential row's ``user_id``."""
    await _seed(client)
    headers = {**_bearer(KEY_B), "X-Remote-User-Id": "victim", "X-Remote-User": "victim"}
    response = client.get(PING, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True, "user_id": USER_ID_B}
    basic = {**_basic(USER_A, PASS_A), "X-Remote-User-Id": "victim"}
    response = client.get(PING, headers=basic)
    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True, "user_id": USER_ID_A}


async def test_a_spoofed_header_alone_never_authenticates(client):
    await _seed(client)
    response = client.get(PING, headers={"X-Remote-User-Id": USER_ID_A})
    assert response.status_code == 401
    assert response.json() == UNAUTHORIZED


async def test_authenticate_sync_sets_state_and_never_reads_remote_user_headers(client):
    """The frozen contract's state writes + D1's never-read-the-header pin,
    observed on ``request.state`` (the ping body cannot show the method)."""
    await _seed(client)
    db = client.app.state.db
    cases = [
        (f"Bearer {KEY_A}", USER_ID_A, "apiKey"),
        (f"Basic {base64.b64encode(f'{USER_B}:{PASS_B}'.encode()).decode()}", USER_ID_B, "basic"),
        (
            f"Basic {base64.b64encode(f'{USER_A}:{_enc(PASS_A)}'.encode()).decode()}",
            USER_ID_A,
            "basic",
        ),
    ]
    for authorization, expected_user, expected_method in cases:
        request = _request(
            authorization,
            extra={
                "X-Remote-User-Id": "victim",
                "X-Remote-User-Name": "victim",
                "X-Forwarded-For": "1.2.3.4",
            },
        )
        row = await authenticate_sync(request, db)
        assert row["user_id"] == expected_user
        assert request.state.sync_user_id == expected_user
        assert request.state.sync_auth_method == expected_method
        assert _remote_user_lookups(request) == []


async def test_failure_leaves_no_identity_on_state(client):
    """A refused request must not leave a stale identity behind for a later
    handler to trust."""
    await _seed(client)
    for authorization in ("Bearer nope", "Basic @@@@", None, "Digest x"):
        request = _request(authorization, extra={"X-Remote-User-Id": "victim"})
        with pytest.raises(SyncUnauthorized):
            await authenticate_sync(request, client.app.state.db)
        assert not hasattr(request.state, "sync_user_id")
        assert not hasattr(request.state, "sync_auth_method")


# --------------------------------------------------------------- imports only


def test_gate_imports_the_subsonic_password_helpers_rather_than_copying_them():
    """Frozen contract: reuse ``_password_from_param`` / ``_check_password`` —
    importing them means the subsonic gate and the sync gate cannot drift."""
    import app.sync.auth as sync_auth

    assert sync_auth._password_from_param is _password_from_param
    assert sync_auth._check_password is _check_password
    source = Path(sync_auth.__file__).read_text(encoding="utf-8")
    assert "def _check_password" not in source
    assert "def _password_from_param" not in source


async def test_secrets_never_reach_the_log(client, caplog):
    """D1's discipline: the sync gate must be silent about credentials.

    Scoped to the ``app`` loggers: aiosqlite's own DEBUG log reprs every
    statement's bound parameters, so seeding a row puts the recoverable
    password into ``aiosqlite.core``'s output — pre-existing DB-layer
    behaviour, reported under FINDINGS, not something this unit may touch.
    """
    caplog.set_level(1, logger="app")  # DEBUG — the lowest level a logger answers at
    await _seed(client)
    for headers in (
        _bearer(KEY_A),
        _bearer("c" * 40),
        _basic(USER_A, PASS_A),
        _basic(USER_A, "not-sesame"),
        _basic(BLANK_USER, ""),
        {"Authorization": "Basic @@@@"},
        {"Authorization": "Bearer extra spaces"},
        {},
    ):
        client.get(PING, headers=headers)
    logged = "\n".join(
        f"{record.name}:{record.getMessage()}"
        for record in caplog.records
        if record.name == "app" or record.name.startswith("app.")
    )
    # Harness canary (the two-claim rule): a secret that DID reach an app
    # logger is visible to this pin, so absence below is a claim and not an
    # empty-capture artefact.
    logging.getLogger("app.sync.auth").warning("canary %s", KEY_A)
    assert KEY_A in "\n".join(
        f"{record.name}:{record.getMessage()}"
        for record in caplog.records
        if record.name == "app" or record.name.startswith("app.")
    )
    for secret in (
        KEY_A,
        KEY_B,
        BLANK_KEY,
        "c" * 40,
        PASS_A,
        PASS_B,
        "not-sesame",
        create_api_key_hash(KEY_A),
        base64.b64encode(f"{USER_A}:{PASS_A}".encode()).decode(),
    ):
        assert secret not in logged


# ------------------------------------------- invariant 23: handler class scope


def test_handler_is_registered_for_the_specific_class_only():
    """Invariant 23: the app gains a handler for ``SyncUnauthorized`` and
    nothing else — no ``Exception``/``ValueError``/base-class handler."""
    from fastapi import FastAPI

    from app.sync.api import register_sync_error_handlers

    fresh = FastAPI()
    before = set(fresh.exception_handlers)
    register_sync_error_handlers(fresh)
    added = set(fresh.exception_handlers) - before
    assert added == {SyncUnauthorized}
    for base in (Exception, ValueError, TypeError, RuntimeError, KeyError):
        assert base not in added


async def test_unrelated_routes_keep_their_error_semantics(client):
    """Telemetry-canary control (invariant 23): an unrelated route's failure
    still answers 500, exactly as it did before the sync handler existed."""

    class _CorruptPipeline:
        counters = {"events_received": 1}  # six of the seven D10 keys missing

    class _DownListener:
        connected = False

    client.app.state.telemetry = _CorruptPipeline()
    client.app.state.ha_listener = _DownListener()
    client._transport.raise_server_exceptions = False
    response = client.get("/api/telemetry")
    assert response.status_code == 500
    # And the sync body is not what comes back — the new handler did not
    # become a catch-all for unrelated failures.
    assert "sync_unauthorized" not in response.text


async def test_generic_exception_on_another_route_is_not_sync_unauthorized(client):
    """A non-sync failure cannot produce the sync 401 body."""
    from fastapi import FastAPI

    from app.sync.api import register_sync_error_handlers

    app = FastAPI()
    register_sync_error_handlers(app)

    @app.get("/boom")
    async def boom():
        raise ValueError("not a sync failure")

    from fastapi.testclient import TestClient

    probe = TestClient(app, raise_server_exceptions=False)
    response = probe.get("/boom")
    assert response.status_code == 500
    assert "sync_unauthorized" not in response.text


# ------------------------------------------------------------- ingress duality


async def test_ping_is_ingress_dual(client):
    """Invariants 10/14: identical status + body for the three wire shapes the
    middleware must serve alike — bare (no header), the header with the bare
    path, and the header with the FULL PREFIXED path (the shape
    ``test_ingress_path.py`` pins, which the middleware strips before routing) —
    for the accepted AND the refused arms."""
    await _seed(client)
    for headers in (_bearer(KEY_A), _basic(USER_A, PASS_A)):
        bare = client.get(PING, headers=headers)
        header_on_bare = client.get(PING, headers={**headers, **INGRESS})
        prefixed = client.get(f"/api/sonduit{PING}", headers={**headers, **INGRESS})
        assert bare.status_code == header_on_bare.status_code == prefixed.status_code == 200
        assert (
            bare.json()
            == header_on_bare.json()
            == prefixed.json()
            == {
                "ok": True,
                "user_id": USER_ID_A,
            }
        )
    for headers in ({}, _bearer("c" * 40), {"Authorization": "Basic @@@@"}):
        bare = client.get(PING, headers=headers)
        header_on_bare = client.get(PING, headers={**headers, **INGRESS})
        prefixed = client.get(f"/api/sonduit{PING}", headers={**headers, **INGRESS})
        assert bare.status_code == header_on_bare.status_code == prefixed.status_code == 401
        assert bare.json() == header_on_bare.json() == prefixed.json() == UNAUTHORIZED


async def test_ping_still_404s_under_a_foreign_prefix(client):
    """The middleware is segment-aware, and the sync router did not change it."""
    await _seed(client)
    response = client.get("/api/sonduit-extra/api/sync/ping", headers={**_bearer(KEY_A), **INGRESS})
    assert response.status_code == 404


async def test_app_wiring_survives_a_fresh_factory(tmp_path):
    """The main.py wiring lines: a freshly created app serves the route
    (the router is included and the handler is registered)."""
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=MockMA().client())
    assert SyncUnauthorized in app.exception_handlers
    from fastapi.testclient import TestClient

    with TestClient(app) as probe:
        rows = await probe.app.state.db.query("SELECT * FROM subsonic_credentials")
        assert rows == []
        refused = probe.get(PING)
        assert refused.status_code == 401
        await upsert_bootstrap(probe.app.state.db, USER_ID_A, USER_A, PASS_A, [KEY_A])
        accepted = probe.get(PING, headers=_bearer(KEY_A))
        assert accepted.status_code == 200
        assert accepted.json() == {"ok": True, "user_id": USER_ID_A}
