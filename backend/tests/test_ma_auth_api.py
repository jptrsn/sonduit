"""The self-service MA sign-in routes (app-distribution U05).

Every test cites the invariant or completion criterion it guards. The contract
routes are driven over ``TestClient`` against ``MockMA`` — the real client, the
real DB, the real ingress middleware. Nothing mocks a client method here: the
point of the unit is WHICH token reaches MA and WHICH bytes come back out.

* **``GET /api/ma/auth/login``** — 302 to ``{MA_BASE_URL}/login`` with a single-use
  ``state`` and a ``return_url`` built from the *request* (invariants 10/14: the HA
  ingress prefix and the forwarded scheme/host must survive), plus
  ``device_name=sonduit`` (criterion 3, intent F6's HA-Core shape).
* **``GET /api/ma/auth/callback``** — the state machine (unknown / expired /
  already-used ⇒ 400 whose body carries no token material), the
  session-token→long-lived-token exchange over ``auth/token/create``, the one-row
  replacement, the 302 to the SPA root, and the MA-failure arm that leaves the
  stored row untouched (criteria 4/5/6).
* **``POST /api/ma/auth/disconnect``** — deletes the row, answers
  ``{"disconnected": true}``, issues NO MA command, idempotent (criterion 7).
* **secrecy (D4)** — no response body or ``Location`` carries the session token or
  the stored token, and uvicorn's access-log line for the callback loses its query.
* **the SPA-visible consequence** — ``GET /api/ma/status`` reports
  ``token_source: "signin"`` and flips ``needs_reauth`` (criteria 2/6), which is
  what the frontend Alert keys on.
"""

import logging
import re
from urllib.parse import parse_qs, urlencode, urlparse

import pytest
from fastapi.testclient import TestClient
from uvicorn.protocols.utils import get_client_addr, get_path_with_query_string

from app.db.ma_credentials import get_credential, store_credential
from app.ma.config import BASE_URL_ENV, STREAM_BASE_URL_ENV, TOKEN_ENV
from app.ma_auth import (
    CALLBACK_PATH,
    ERROR_QUERY,
    STATE_TTL_SECONDS,
    CallbackAccessLogFilter,
    SignInStateStore,
    install_access_log_redaction,
)
from app.main import create_app
from tests.ma_fixtures import MINTED_TOKEN, MockMA

API = "/api/ma/auth"
LOGIN = f"{API}/login"
CALLBACK = f"{API}/callback"
DISCONNECT = f"{API}/disconnect"
CREDENTIAL = f"{API}/credential"
STATUS = "/api/ma/status"
PLAYERS = "/api/players"
INGRESS = {"X-Ingress-Path": "/api/sonduit"}
# MA's own login page (MAConfig's hermetic default base URL + intent F6's path).
MA_LOGIN = "http://homeassistant:2291/login"
# The path uvicorn's access logger records for the callback: the RAW request path,
# /api mount prefix included (that is what get_path_with_query_string builds).
SERVED_CALLBACK = "/api" + CALLBACK_PATH
STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z")


@pytest.fixture()
def signin(tmp_path, monkeypatch):
    """App + MockMA with the MA env scrubbed to the hermetic default.

    Each arm sets exactly the variables it claims about, so a token exported on the
    dev host cannot silently turn "no credential" into "option" (the conftest's
    leak class). The injected client carries no token, so anything authenticated
    that reaches MA here came from the sign-in flow.
    """
    for name in (BASE_URL_ENV, TOKEN_ENV, STREAM_BASE_URL_ENV):
        monkeypatch.delenv(name, raising=False)
    mock = MockMA()
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app) as client:
        mock.requests.clear()
        yield client, mock


def _query(location: str) -> dict[str, list[str]]:
    return parse_qs(urlparse(location).query)


def _callback(client, state: str, code: str, headers: dict[str, str] | None = None):
    """Hit the callback the way MA's browser redirect does, WITHOUT following the
    302 — the Location header is half of what these tests pin."""
    return client.get(
        f"{CALLBACK}?{urlencode({'state': state, 'code': code})}",
        headers=headers or {},
        follow_redirects=False,
    )


def _login(client, headers: dict[str, str] | None = None):
    return client.get(LOGIN, headers=headers or {}, follow_redirects=False)


def _return_url(client, headers: dict[str, str] | None = None):
    """Follow the login redirect once and return (location, parsed return_url)."""
    response = _login(client, headers)
    assert response.status_code == 302
    location = response.headers["location"]
    return location, _query(location)["return_url"][0]


def _issued_state(client, headers: dict[str, str] | None = None) -> str:
    """Run the login redirect and return the state the app issued inside it.

    The state rides INSIDE ``return_url`` (the login query the frozen contract
    fixes carries only ``return_url`` and ``device_name``, and MA redirects to
    ``return_url`` verbatim — so the state has to be part of the URL we hand it for
    the callback to receive ``state`` + ``code`` as the contract requires)."""
    _, return_url = _return_url(client, headers)
    return parse_qs(urlparse(return_url).query)["state"][0]


# ------------------------------------------------------------------ login route


def test_login_redirects_to_the_ma_login_page(signin):
    """Criterion 3: the Connect button lands on MA's own login page with
    ``return_url`` and ``device_name`` (intent F6's HA-Core ``async_step_auth``
    shape). No MA command is issued on the way — login only redirects."""
    client, mock = signin
    response = _login(client)
    assert response.status_code == 302
    target = response.headers["location"]
    assert target.startswith(f"{MA_LOGIN}?")
    query = _query(target)
    # The login query the frozen contract fixes: exactly return_url + device_name.
    assert set(query) == {"return_url", "device_name"}
    assert query["device_name"] == ["sonduit"]
    callback, state = _split_state(query["return_url"][0])
    assert callback == "http://testserver/api/ma/auth/callback"
    assert re.fullmatch(r"[A-Za-z0-9_-]{40,48}", state)
    assert mock.requests == []


def _split_state(return_url: str) -> tuple[str, str]:
    """Split a login ``return_url`` into its callback path and embedded state."""
    parts = urlparse(return_url)
    query = parse_qs(parts.query)
    assert set(query) == {"state"}, query
    return f"{parts.scheme}://{parts.netloc}{parts.path}", query["state"][0]


def test_login_states_are_random_and_urlsafe(signin):
    """Criterion 3: ``secrets.token_urlsafe(32)`` — URL-safe, long, and no two
    logins share one (a guessable or reused state is exactly the CSRF this stops)."""
    client, _ = signin
    states = [_issued_state(client) for _ in range(3)]
    assert len(set(states)) == 3
    for state in states:
        assert re.fullmatch(r"[A-Za-z0-9_-]{40,48}", state), state


def test_login_return_url_carries_the_ingress_prefix(signin):
    """Invariants 10/14: under HA ingress the ``return_url`` must bring the browser
    back through the prefix, or the callback 404s. The prefix comes from
    ``X-Ingress-Path`` (the middleware's normalized value), never from config; the
    bare request is the other arm."""
    client, _ = signin
    _, prefixed = _return_url(client, INGRESS)
    assert _split_state(prefixed)[0] == "http://testserver/api/sonduit/api/ma/auth/callback"
    assert _split_state(_return_url(client)[1])[0] == "http://testserver/api/ma/auth/callback"


def test_login_return_url_honours_x_forwarded_prefix(signin):
    """The acceptance criterion's "X-Forwarded-Prefix evidence": a reverse proxy
    that names its prefix with that header (rather than HA's ``X-Ingress-Path``)
    still gets a callback URL it can route back through. ``X-Ingress-Path`` wins
    when both are present — it is invariant 14's single source of truth."""
    client, _ = signin
    _, forwarded = _return_url(client, {"X-Forwarded-Prefix": "/sonduit"})
    assert _split_state(forwarded)[0] == "http://testserver/sonduit/api/ma/auth/callback"
    _, both = _return_url(client, {"X-Forwarded-Prefix": "/other", **INGRESS})
    assert _split_state(both)[0] == "http://testserver/api/sonduit/api/ma/auth/callback"


def test_login_return_url_follows_forwarded_headers(signin):
    """Invariant 14's other half: behind the HA proxy the scheme/host are the
    forwarded ones, so MA redirects the browser somewhere it can reach. A
    proxy-sent BLANK must fall back rather than yield ``://host`` (the subsonic
    envelope's lesson, applied to the sign-in URL)."""
    client, _ = signin
    _, proxied = _return_url(
        client, {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "ha.example:8123"}
    )
    assert _split_state(proxied)[0] == "https://ha.example:8123/api/ma/auth/callback"
    _, blank = _return_url(client, {"X-Forwarded-Proto": "  ", "X-Forwarded-Host": ""})
    assert _split_state(blank)[0] == "http://testserver/api/ma/auth/callback"


def test_login_is_reachable_under_both_ingress_shapes(signin):
    """Invariants 10/14: the bare and ``/api/sonduit``-prefixed paths are the same
    route — and the prefixed one is what makes the prefixed return_url."""
    client, _ = signin
    bare = _login(client)
    prefixed = client.get("/api/sonduit" + LOGIN, headers=INGRESS, follow_redirects=False)
    assert bare.status_code == 302
    assert prefixed.status_code == 302
    assert prefixed.headers["location"].startswith(f"{MA_LOGIN}?")
    assert "%2Fapi%2Fsonduit%2Fapi%2Fma%2Fauth%2Fcallback" in prefixed.headers["location"]


# -------------------------------------------------------------- callback: state


@pytest.mark.parametrize("state", ["", "never-issued", "a" * 43])
async def test_an_unknown_state_is_a_400_without_token_material(signin, state):
    """Criterion 5: a state this process never issued is refused — a fixed body with
    no state echo and no token material (D4), and no MA call at all."""
    client, mock = signin
    response = _callback(client, state, "ultra-secret-code")
    assert response.status_code == 400
    assert response.json() == {
        "error": {
            "type": "ma_auth_failed",
            "detail": "sign-in state is invalid, expired, or already used",
        }
    }
    assert "ultra-secret-code" not in response.text
    if state:
        assert state not in response.text
    assert mock.requests == []
    assert await get_credential(client.app.state.db) is None


def test_an_expired_state_is_a_400():
    """Criterion 5's TTL arm (intent D4's 600 s). The store takes a clock exactly so
    this is tested rather than slept through; the harness-sanity half is that a
    NON-expired nonce still redeems."""
    now = [1_000.0]
    store = SignInStateStore(clock=lambda: now[0])
    state = store.issue()
    now[0] += STATE_TTL_SECONDS + 1
    assert store.consume(state) is False
    assert store.consume(store.issue()) is True


def test_a_state_is_single_use(signin):
    """Criterion 5: one state cannot buy a second token. It is consumed on the FIRST
    attempt, so even a callback whose MA exchange then failed cannot be replayed —
    a replayable state is a minting oracle."""
    client, mock = signin
    state = _issued_state(client)
    assert _callback(client, state, "ma-session").status_code == 302
    assert len(mock.requests) == 1
    assert _callback(client, state, "ma-session").status_code == 400
    assert len(mock.requests) == 1


async def test_a_blank_code_is_a_400(signin):
    """Valid state, no session token (a truncated or hand-edited callback): refused
    before MA is dialled, and nothing is stored."""
    client, mock = signin
    state = _issued_state(client)
    response = client.get(CALLBACK, params={"state": state, "code": "   "}, follow_redirects=False)
    assert response.status_code == 400
    assert response.json()["error"]["detail"] == "Music Assistant returned no session token"
    assert mock.requests == []
    assert await get_credential(client.app.state.db) is None


# ------------------------------------------------------- callback: the exchange


async def test_a_completed_sign_in_mints_stores_and_lands_on_the_panel(signin):
    """Criteria 4/6: ``code`` authenticates ``auth/token/create`` under the fixed
    name, the minted token becomes the one row, and the browser is redirected to the
    SPA root with no token material in the ``Location`` (D4)."""
    client, mock = signin
    state = _issued_state(client)
    response = _callback(client, state, "ma-session-token")
    assert response.status_code == 302
    assert response.headers["location"] == "http://testserver/"

    request, body = mock.requests[-1]
    assert request.url.path == "/api"
    assert body["command"] == "auth/token/create"
    assert body["args"] == {"name": "sonduit"}
    # The mint went out authenticated with MA's SESSION token — not a stored one,
    # and not the option (there is none in this fixture).
    assert request.headers["authorization"] == "Bearer ma-session-token"

    row = await get_credential(client.app.state.db)
    assert row is not None and row["token"] == MINTED_TOKEN
    assert STAMP.fullmatch(row["created_at"])

    # The SPA-visible consequence (criterion 2's signin arm activates).
    assert client.get(STATUS).json() == {
        "token_present": True,
        "token_source": "signin",
        "base_url": "http://homeassistant:2291",
        "stream_base_url": "http://homeassistant:2293",
        "needs_reauth": False,
    }

    # …and the LIVE client, not just the row: the very next command it sends is
    # authenticated with the minted token, so the panel works without a restart
    # (criterion 4's runtime half). The status body above reads the DB through the
    # resolution helper and cannot see a client that was never re-pointed — only
    # request bytes can, which is why this is asserted at the mock.
    mock.requests.clear()
    client.get(PLAYERS)
    assert mock.requests, "the players route must have reached MA"
    assert mock.requests[-1][0].headers["authorization"] == f"Bearer {MINTED_TOKEN}"


async def test_a_sign_in_replaces_the_previous_row(signin):
    """The frozen contract's "replaces the single ma_credentials row": signing in
    twice (the MA-side-revoked case) leaves exactly ONE row."""
    client, _ = signin
    for _ in range(2):
        assert _callback(client, _issued_state(client), "ma-session-token").status_code == 302
    rows = await client.app.state.db.query("SELECT COUNT(*) AS n FROM ma_credentials")
    assert rows[0]["n"] == 1
    row = await get_credential(client.app.state.db)
    assert row is not None and row["token"] == MINTED_TOKEN


def test_the_callback_lands_on_the_prefixed_root_under_ingress(signin):
    """Invariant 14 for the success redirect: the user returns to the panel they
    came from, prefix included."""
    client, _ = signin
    state = _issued_state(client, INGRESS)
    response = _callback(client, state, "ma-session-token", headers=INGRESS)
    assert response.headers["location"] == "http://testserver/api/sonduit/"


async def test_an_ma_failure_keeps_the_stored_credential_and_marks_the_redirect(signin):
    """Criteria 5/6's failure arm: MA refuses the exchange ⇒ 302 to the SPA root with
    ``?ma_auth=error``, and the pre-existing row is EXACTLY as it was (the frozen
    contract's DB-untouched arm) — a broken MA must not log the user out."""
    client, mock = signin
    await store_credential(client.app.state.db, "pre-existing-token")
    mock.fail = "http500"
    response = _callback(client, _issued_state(client), "ma-session-token")
    assert response.status_code == 302
    assert response.headers["location"] == f"http://testserver/?{ERROR_QUERY}"
    row = await get_credential(client.app.state.db)
    assert row is not None and row["token"] == "pre-existing-token"
    assert client.get(STATUS).json()["token_source"] == "signin"


async def test_an_unreachable_ma_is_the_same_error_arm(signin):
    """The connect-failure arm (MA not up yet, the common first-run state): same
    302 + marker, nothing stored."""
    client, mock = signin
    mock.fail = "connect"
    response = _callback(client, _issued_state(client), "ma-session-token")
    assert response.headers["location"] == f"http://testserver/?{ERROR_QUERY}"
    assert await get_credential(client.app.state.db) is None


async def test_an_empty_minted_token_is_an_error_arm_not_a_stored_blank(signin):
    """A 200 whose result is empty must not store a blank token — that would report
    "connected" while sending no Authorization header (the repo's own blank guard,
    reached through the route)."""
    client, mock = signin
    mock.mint = "   "
    response = _callback(client, _issued_state(client), "ma-session-token")
    assert response.headers["location"] == f"http://testserver/?{ERROR_QUERY}"
    assert await get_credential(client.app.state.db) is None
    assert client.get(STATUS).json()["token_source"] == "none"


async def test_the_session_token_never_appears_in_a_response(signin):
    """D4: the session token arrives in a query string — already the worst place for
    a secret — so sonduit must not echo it anywhere. ``MockMA`` recorded the
    Authorization header (so it demonstrably reached MA), and neither token value
    appears in any response body or redirect target."""
    client, mock = signin
    state = _issued_state(client)
    response = _callback(client, state, "ultra-secret-code")
    assert response.headers["location"] == "http://testserver/"
    assert "ultra-secret-code" not in response.text
    assert MINTED_TOKEN not in response.text
    # What sonduit SENT to MA is allowed to carry the session token (that is the
    # exchange); what matters is that no MA-side or sonduit-side answer does.
    assert "ultra-secret-code" not in mock_bodies(mock)
    assert MINTED_TOKEN not in mock_bodies(mock)
    # The read-only surfaces too (the frozen "not returned by any GET" rule).
    for path in (STATUS, CREDENTIAL, "/api/whoami", PLAYERS):
        got = client.get(path)
        assert MINTED_TOKEN not in got.text, path
        assert "ultra-secret-code" not in got.text, path


async def test_the_credential_route_reports_the_row_without_the_token(signin):
    """The Connected state's data: existence plus ``created_at``, never the bearer
    value (which is why it can be a GET at all)."""
    client, _ = signin
    assert client.get(CREDENTIAL).json() == {"connected": False, "created_at": None}
    await store_credential(client.app.state.db, MINTED_TOKEN)
    body = client.get(CREDENTIAL).json()
    assert body["connected"] is True
    assert STAMP.fullmatch(body["created_at"])
    assert MINTED_TOKEN not in client.get(CREDENTIAL).text


# --------------------------------------------------------------- disconnect


async def test_disconnect_deletes_the_row_and_answers(signin):
    """Criterion 7: ``POST /api/ma/auth/disconnect`` → 200 ``{"disconnected": true}``,
    the row gone, the status page back to ``"none"``, the credential route empty."""
    client, mock = signin
    assert _callback(client, _issued_state(client), "ma-session-token").status_code == 302
    mock.requests.clear()

    response = client.post(DISCONNECT)
    assert response.status_code == 200
    assert response.json() == {"disconnected": True}
    assert await get_credential(client.app.state.db) is None
    assert client.get(CREDENTIAL).json() == {"connected": False, "created_at": None}
    assert client.get(STATUS).json()["token_present"] is False
    assert client.get(STATUS).json()["token_source"] == "none"


async def test_disconnect_issues_no_ma_command_and_is_idempotent(signin):
    """Criterion 7 + the intent's Non-goals: no ``auth/token/revoke`` exists (no
    token id is persisted), so a disconnect must be MA-free — TWICE, because the
    second one is a success rather than an error."""
    client, mock = signin
    await store_credential(client.app.state.db, MINTED_TOKEN)
    mock.requests.clear()
    assert client.post(DISCONNECT).status_code == 200
    assert client.post(DISCONNECT).status_code == 200
    assert mock.requests == []


async def test_disconnect_drops_the_authorization_header(signin):
    """Invariant 18's "header omitted when the token is empty" at the LIVE client:
    after a disconnect the next MA command carries no Authorization header at all,
    so the unauthenticated request bytes are what they were before U05 existed."""
    client, mock = signin
    assert _callback(client, _issued_state(client), "ma-session-token").status_code == 302
    client.post(DISCONNECT)
    mock.requests.clear()
    client.get(PLAYERS)
    assert mock.requests, "the players route must have reached MA"
    assert "authorization" not in {k.lower() for k in mock.requests[-1][0].headers}


async def test_the_option_token_still_wins_after_a_disconnect(signin, monkeypatch):
    """Criterion 2 at the route boundary: disconnect clears only the DB arm. An
    operator-managed option token keeps authenticating — the flow must not be able
    to strip a token the operator configured."""
    client, _ = signin
    monkeypatch.setenv(TOKEN_ENV, "option-token")
    assert _callback(client, _issued_state(client), "ma-session-token").status_code == 302
    assert client.post(DISCONNECT).status_code == 200
    body = client.get(STATUS).json()
    assert body["token_present"] is True
    assert body["token_source"] == "option"


# ---------------------------------------------------------- needs_reauth wiring


async def test_needs_reauth_tracks_the_stored_credential(signin):
    """Criterion 6 as the SPA sees it: MA refuses the stored token ⇒
    ``needs_reauth: true`` (the Alert's re-entry); a later successful command clears
    it. Driven by refusing MA-side, not by setting the flag."""
    client, mock = signin
    assert _callback(client, _issued_state(client), "ma-session-token").status_code == 302
    assert client.get(STATUS).json()["needs_reauth"] is False

    mock.reject_token = True
    client.get(PLAYERS)
    assert client.get(STATUS).json() == {
        "token_present": True,
        "token_source": "signin",
        "base_url": "http://homeassistant:2291",
        "stream_base_url": "http://homeassistant:2293",
        "needs_reauth": True,
    }

    mock.reject_token = False
    client.get(PLAYERS)
    assert client.get(STATUS).json()["needs_reauth"] is False


async def test_needs_reauth_stays_false_for_an_option_token(signin, monkeypatch):
    """Criterion 6's other arm: a Connect button cannot fix an operator-managed
    token, so offering one would mislead — the flag stays false under refusals."""
    client, mock = signin
    monkeypatch.setenv(TOKEN_ENV, "option-token")
    mock.reject_token = True
    client.get(PLAYERS)
    body = client.get(STATUS).json()
    assert body["token_source"] == "option"
    assert body["needs_reauth"] is False


async def test_needs_reauth_is_false_on_a_fresh_install(signin):
    """Criterion 6's negative baseline: with no stored credential, MA refusals may
    not offer a sign-in that cannot help (the unauthenticated arm's own 401s are an
    MA configuration problem, not a token problem)."""
    client, mock = signin
    mock.reject_token = True
    client.get(PLAYERS)
    assert client.get(STATUS).json()["needs_reauth"] is False


async def test_signing_in_again_clears_the_banner(signin):
    """Criterion 6's purpose: the banner exists so the user can sign in again, and a
    completed sign-in must clear it."""
    client, mock = signin
    assert _callback(client, _issued_state(client), "ma-session-token").status_code == 302
    mock.reject_token = True
    client.get(PLAYERS)
    assert client.get(STATUS).json()["needs_reauth"] is True
    mock.reject_token = False

    assert _callback(client, _issued_state(client), "ma-session-token").status_code == 302
    assert client.get(STATUS).json()["needs_reauth"] is False


# --------------------------------------------------------------- access-log D4


def _access_record(target: str) -> logging.LogRecord:
    """A record shaped like uvicorn's access log: ``get_path_with_query_string``
    (uvicorn/protocols/utils.py) puts ``path?query`` in the third positional."""
    return logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        None,
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:1234", "GET", target, "1.1", 302),
        None,
    )


def test_the_access_log_filter_strips_the_callback_query():
    """D4: the callback's session token must not reach the container log. The filter
    rewrites the recorded target to the bare path and keeps the line — dropping it
    would be worse for the operator than an uninformative path."""
    installed = CallbackAccessLogFilter()
    record = _access_record(f"{SERVED_CALLBACK}?state=abc&code=ultra-secret-code")
    assert installed.filter(record) is True
    assert record.args[2] == SERVED_CALLBACK
    assert "ultra-secret-code" not in str(record.args)


def test_the_access_log_filter_leaves_other_paths_alone():
    """The two-claim rule (AGENTS.md): the same assertion shows a NON-callback line
    keeps its query, so the filter is scoped and the harness can see a real line."""
    installed = CallbackAccessLogFilter()
    record = _access_record("/api/players?limit=5")
    assert installed.filter(record) is True
    assert record.args[2] == "/api/players?limit=5"


def test_the_access_log_filter_survives_the_ingress_prefix():
    """Ingress keeps the token redacted: uvicorn records the RAW path, prefix
    included, which is why the match is a suffix and not an equality."""
    installed = CallbackAccessLogFilter()
    record = _access_record(f"/api/sonduit{SERVED_CALLBACK}?code=ultra-secret-code")
    assert installed.filter(record) is True
    assert record.args[2] == f"/api/sonduit{SERVED_CALLBACK}"


def test_the_callback_request_is_logged_without_its_token(tmp_path, monkeypatch, caplog):
    """The D4 pin the unit asks for: drive the callback through the access-log path
    and assert no captured record carries the session or the minted token.

    The record is built exactly the way uvicorn builds it (``protocols/http/
    httptools_impl.py``: ``get_client_addr(scope)``, method,
    ``get_path_with_query_string(scope)``, version, status) over the request's REAL
    ASGI scope, captured by wrapping the app — so this pins the filter ``create_app``
    installed rather than a hand-made record. Delete the install call from
    ``create_app`` and the session token shows up in the captured line.
    """
    for name in (BASE_URL_ENV, TOKEN_ENV, STREAM_BASE_URL_ENV):
        monkeypatch.delenv(name, raising=False)
    captured: list[dict] = []
    mock = MockMA()
    app = _scope_capture(
        create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client()), captured
    )
    session = "ultra-secret-code"
    with TestClient(app) as client:
        state = _issued_state(client)
        assert _callback(client, state, session).status_code == 302
        assert client.get(f"{PLAYERS}?limit=5").status_code == 200
    callback_scopes = [s for s in captured if s["path"].endswith(SERVED_CALLBACK)]
    player_scopes = [s for s in captured if s["path"] == PLAYERS]
    assert callback_scopes and player_scopes, "the wrapper must have seen both requests"

    def emit(scope: dict, status: int) -> None:
        # verbatim uvicorn access-log call, same logger, same format string
        logging.getLogger("uvicorn.access").info(
            '%s - "%s %s HTTP/%s" %d',
            get_client_addr(scope),
            scope["method"],
            get_path_with_query_string(scope),
            scope.get("http_version", "1.1"),
            status,
        )

    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        emit(callback_scopes[-1], 302)
        emit(player_scopes[-1], 200)
    lines = [r.getMessage() for r in caplog.records if r.name == "uvicorn.access"]
    assert any(SERVED_CALLBACK in line for line in lines), "the callback must be logged at all"
    assert all(session not in line for line in lines), lines
    assert all(MINTED_TOKEN not in line for line in lines), lines
    # Harness sanity (the two-claim rule): the NON-callback line kept its query.
    assert any(f"{PLAYERS}?limit=5" in line for line in lines), lines


def test_install_is_idempotent():
    """create_app is called once per TestClient in this suite, so the install must
    replace rather than stack (a growing filter list would eventually log twice)."""
    access_logger = logging.getLogger("uvicorn.access")
    for _ in range(3):
        install_access_log_redaction()
    assert len([f for f in access_logger.filters if isinstance(f, CallbackAccessLogFilter)]) == 1


def _scope_capture(app, sink: list[dict]):
    """ASGI wrapper that records each http scope, so the log record above is built
    from the scope uvicorn would have logged."""

    async def wrapped(scope, receive, send):
        if scope["type"] == "http":
            sink.append(dict(scope))
        await app(scope, receive, send)

    return wrapped


# --------------------------------------------------------------- route hygiene


def test_the_routes_are_on_the_api_mount_and_need_no_credential(signin):
    """Invariants 10/11: the routes ride the same ``/api`` mount as their siblings
    (so the ingress duality comes for free) and are reachable without a Subsonic
    credential — the sign-in flow CREATES the MA credential, so it cannot require
    one."""
    client, _ = signin
    assert _login(client).status_code == 302
    assert client.post(DISCONNECT).status_code == 200
    assert client.get(CREDENTIAL).status_code == 200


def test_the_callback_is_get_only(signin):
    """Method discipline: the callback is a browser GET endpoint, so a POST cannot
    reach a second code path with a state guess."""
    client, _ = signin
    assert client.post(CALLBACK, params={"state": "x", "code": "y"}).status_code == 405


def test_a_pending_state_is_not_persisted():
    """Intent D4: nonces live in the process, never in the DB — the file that holds
    the bearer token must not also hold a replayable nonce."""
    store = SignInStateStore()
    assert len(store) == 0
    state = store.issue()
    assert len(store) == 1
    assert store.consume(state) is True
    assert len(store) == 0


async def test_a_restart_loses_pending_states_but_not_the_credential(tmp_path, monkeypatch):
    """The documented cost of the in-process store: after a restart a pending
    callback is refused (the user clicks Connect again) while a COMPLETED sign-in
    survives, which is the point of persisting the row."""
    for name in (BASE_URL_ENV, TOKEN_ENV, STREAM_BASE_URL_ENV):
        monkeypatch.delenv(name, raising=False)
    database_path = tmp_path / "sonduit.db"
    seed = MockMA()
    app = create_app(db_path=database_path, ma_client=seed.client())
    with TestClient(app) as client:
        state = _issued_state(client)
        assert _callback(client, state, "ma-session-token").status_code == 302

    restarted = create_app(db_path=database_path, ma_client=MockMA().client())
    with TestClient(restarted) as client:
        assert _callback(client, state, "ma-session-token").status_code == 400
        assert client.get(STATUS).json()["token_source"] == "signin"


async def test_the_boot_time_client_adopts_a_stored_credential(tmp_path, monkeypatch):
    """Criterion 2's runtime arm: a restart with a stored row authenticates MA
    commands with it — resolution runs after ``open()``, so the row is readable at
    boot and the LIVE client carries it."""
    for name in (BASE_URL_ENV, TOKEN_ENV, STREAM_BASE_URL_ENV):
        monkeypatch.delenv(name, raising=False)
    database_path = tmp_path / "sonduit.db"
    seed = MockMA()
    app = create_app(db_path=database_path, ma_client=seed.client())
    with TestClient(app) as client:
        assert _callback(client, _issued_state(client), "ma-session-token").status_code == 302

    mock = MockMA()
    restarted = create_app(db_path=database_path, ma_client=mock.client())
    with TestClient(restarted) as client:
        mock.requests.clear()
        client.get(PLAYERS)
    assert mock.requests
    assert mock.requests[-1][0].headers["authorization"] == f"Bearer {MINTED_TOKEN}"


def mock_bodies(mock: MockMA) -> str:
    """The request paths and JSON bodies MA saw, as one searchable string (NOT the
    Authorization headers — the session token is legitimately one of those)."""
    parts: list[str] = []
    for request, body in mock.requests:
        parts.append(str(request.url))
        parts.append(str(body))
    return "\n".join(parts)
