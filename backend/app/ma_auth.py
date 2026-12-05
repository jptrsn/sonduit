"""The self-service MA sign-in routes (app-distribution unit 05, intent F6/D4).

Three contract routes on the same ``/api`` mount and the same ingress guard as the
rest of the app (``app/main.py`` includes this router with ``prefix="/api"``):

* ``GET /api/ma/auth/login`` — issue a single-use state nonce and 302 the browser
  to ``{MAConfig.base_url}/login?return_url=…&device_name=sonduit``. That is
  exactly HA Core's ``async_step_auth`` shape (intent F6), so the user signs in at
  MA's own page and MA decides who they are — sonduit never sees a password.
* ``GET /api/ma/auth/callback`` — ``?state=&code=``. An unknown, expired or
  already-used state is a 400 whose body carries no token material. Otherwise the
  ``code`` is MA's **session** token: sonduit authenticates a throwaway client
  with it, mints its own long-lived token over ``auth/token/create``, replaces the
  one ``ma_credentials`` row, and 302s to the SPA root. Any MA failure 302s to
  the SPA root with ``?ma_auth=error`` and leaves the stored row exactly as it was.
* ``POST /api/ma/auth/disconnect`` — delete the row → ``200 {"disconnected":
  true}``. It issues **no** MA command: no token id is persisted, so MA-side
  revocation stays a manual MA Settings → Profile step (intent Non-goals).

Plus ``GET /api/ma/auth/credential`` — the Connected state's read-only row
(``created_at``, never the token) — and the access-log redaction filter
(:func:`install_access_log_redaction`).

Two rules shape every line here (intent D4):

**No token material in a redirect, a body, or a log.** The session token arrives
in a query string, which is precisely where logs and browser history collect
secrets, so the callback's access-log request line is rewritten to drop the query,
and no response ever echoes a ``code``, a minted token, or the stored one.

**Absolute URLs come from the request, not from config.** The ``return_url`` must
bring the browser back through whatever prefix it arrived by (invariant 14), so
it is composed from the forwarded scheme/host plus ``request.state.ingress_path``
— the same ``X-Ingress-Path``-derived prefix the SPA static resolver serves
under, and the same composition ``app/subsonic/envelope.py`` already uses for its
``serverUrl``. HA ingress sends the prefix in the header, not in the path, so
building the URL from ``request.url`` alone would return the browser to a path
sonduit does not serve.
"""

from __future__ import annotations

import logging
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.db.ma_credentials import delete_credential, get_credential, store_credential
from app.ma.client import MAError, MusicAssistantClient
from app.ma.config import MAConfig
from app.ma.credentials import MaAuthState, apply_ma_token

router = APIRouter(tags=["ma-auth"])

logger = logging.getLogger(__name__)

# The route paths (the router is mounted under /api in create_app, like its
# siblings) and the same paths as served, for the redirect targets and the
# access-log filter.
LOGIN_PATH = "/ma/auth/login"
CALLBACK_PATH = "/ma/auth/callback"
DISCONNECT_PATH = "/ma/auth/disconnect"
CREDENTIAL_PATH = "/ma/auth/credential"
API_PREFIX = "/api"
# What uvicorn's access logger records for the callback under ingress is the RAW
# path (prefix included), so the filter matches on this suffix.
ACCESS_LOG_CALLBACK_SUFFIX = API_PREFIX + CALLBACK_PATH

# The MA-side token name and the device name MA shows its user (intent F6: HA
# Core passes device_name; the frozen contract fixes both to "sonduit").
MA_DEVICE_NAME = "sonduit"
MA_TOKEN_NAME = "sonduit"

# How long an issued state nonce stays redeemable (intent D4).
STATE_TTL_SECONDS = 600.0

# The SPA query marker on a failed sign-in. It carries no token material — the
# frozen contract allows the marker and forbids everything else.
ERROR_QUERY = "ma_auth=error"


class SignInStateStore:
    """The in-memory single-use state nonces (intent D4).

    In-process by design: a sign-in is a browser round trip measured in seconds,
    and a restart that loses pending nonces costs a user one extra click, whereas
    persisting them would put a nonce in the same file as the token. ``clock`` is
    injectable so the TTL and the single-use arms are testable without sleeping.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._pending: dict[str, float] = {}

    def issue(self) -> str:
        """Mint a state nonce (``secrets.token_urlsafe(32)``) and remember it."""
        state = secrets.token_urlsafe(32)
        now = self._clock()
        self._purge(now)
        self._pending[state] = now + STATE_TTL_SECONDS
        return state

    def consume(self, state: str) -> bool:
        """True iff ``state`` was issued, is unexpired, and has not been used.

        The entry is removed on the FIRST attempt either way — single-use is a
        property of the nonce, not of the outcome, so a callback whose MA exchange
        then failed cannot be replayed for a second mint.
        """
        expires_at = self._pending.pop(state, None)
        if expires_at is None:
            return False
        return self._clock() < expires_at

    def _purge(self, now: float) -> None:
        for state in [state for state, expires_at in self._pending.items() if now >= expires_at]:
            del self._pending[state]

    def __len__(self) -> int:
        return len(self._pending)


@dataclass(frozen=True)
class _Forwarded:
    """The request-derived absolute-URL parts (invariant 14, envelope.py R9)."""

    scheme: str
    host: str
    prefix: str


def _forwarded_value(request: Request, name: str) -> str:
    """First comma-list value of a forwarded header, stripped (envelope.py's rule)."""
    raw = request.headers.get(name)
    return raw.split(",")[0].strip() if raw else ""


def _forwarded(request: Request) -> _Forwarded:
    """The forwarded values, each falling back when blank: a proxy-sent
    ``X-Forwarded-Proto: " "`` must not yield ``://host`` (the subsonic envelope
    learned that; the same discipline applies to the sign-in return URL).

    The prefix prefers the normalized ``X-Ingress-Path`` the middleware already
    computed (invariant 14's single source of truth for absolute-URL generation),
    and falls back to ``X-Forwarded-Prefix`` when that header is absent — the
    header a plain reverse proxy sets, which is the "X-Forwarded-Prefix evidence"
    the unit's acceptance criteria ask for.
    """
    scheme = _forwarded_value(request, "x-forwarded-proto") or request.url.scheme
    host = _forwarded_value(request, "x-forwarded-host") or _forwarded_value(request, "host")
    if not host:
        host = request.url.netloc
    # Deferred: app.main owns normalize_ingress_path and imports this module.
    from app.main import normalize_ingress_path

    prefix = getattr(request.state, "ingress_path", "") or normalize_ingress_path(
        _forwarded_value(request, "x-forwarded-prefix")
    )
    return _Forwarded(scheme=scheme, host=host, prefix=prefix)


def _origin(request: Request) -> str:
    """``{scheme}://{host}{ingress_prefix}``, never a trailing slash."""
    forwarded = _forwarded(request)
    return f"{forwarded.scheme}://{forwarded.host}{forwarded.prefix}".rstrip("/")


def _callback_url(request: Request) -> str:
    """The absolute URL MA must send the browser back to (both ingress shapes)."""
    return f"{_origin(request)}{API_PREFIX}{CALLBACK_PATH}"


def _spa_root(request: Request) -> str:
    """The panel's root under the same prefix — the post-sign-in landing page."""
    return f"{_origin(request)}/"


def _auth_state(request: Request) -> MaAuthState:
    state: MaAuthState | None = getattr(request.app.state, "ma_auth", None)
    if state is None:
        state = MaAuthState()
        request.app.state.ma_auth = state
    return state


def _states(request: Request) -> SignInStateStore:
    store: SignInStateStore | None = getattr(request.app.state, "ma_signin_states", None)
    if store is None:
        store = SignInStateStore()
        request.app.state.ma_signin_states = store
    return store


def _ma(request: Request) -> MusicAssistantClient:
    return request.app.state.ma


def _denied(detail: str) -> JSONResponse:
    """A 400 in the app's structured-error shape, with a FIXED string: never a
    state value, never token material (D4; the envelope every ApiError reads)."""
    return JSONResponse(
        status_code=400,
        content={"error": {"type": "ma_auth_failed", "detail": detail}},
    )


@router.get(LOGIN_PATH)
async def ma_auth_login(request: Request) -> RedirectResponse:
    """Start MA's own login flow (intent F6) — the SPA's Connect button target.

    No MA command is issued here: this only redirects. The state nonce binds the
    callback to a login this process started, is single-use, and expires.
    """
    state = _states(request).issue()
    # The state rides INSIDE return_url rather than beside it: the frozen contract
    # fixes the login query to exactly {return_url, device_name}, MA redirects to
    # return_url verbatim, and the callback's contract is "query ``state`` +
    # ``code``" — code from MA, state from the URL we handed it. Anything else
    # would have to assume MA echoes an unknown parameter (it does not, and neither
    # of the two flows MA's own frontend uses does).
    callback = f"{_callback_url(request)}?{urlencode({'state': state})}"
    query = urlencode({"return_url": callback, "device_name": MA_DEVICE_NAME})
    target = f"{MAConfig.from_env().base_url}/login?{query}"
    return RedirectResponse(target, status_code=302)


@router.get(CALLBACK_PATH)
async def ma_auth_callback(request: Request, state: str = "", code: str = "") -> RedirectResponse:
    """Finish MA's login flow: exchange the session token for a long-lived one.

    ``code`` is MA's short-lived **session** token (intent F6's ``code``), never
    the stored credential: it authenticates a throwaway sibling of the live
    client, which is closed before responding. On success the row is replaced,
    the live client adopts the minted token through the resolution helper (so the
    option still wins if one is configured), and the needs-reauth flag clears.
    """
    if not _states(request).consume(state):
        # Unknown, expired, or already used — one answer, no hint which, and no
        # token material in either arm (D4).
        return _denied("sign-in state is invalid, expired, or already used")
    if not code.strip():
        return _denied("Music Assistant returned no session token")

    session_client = _ma(request).with_access_token(code)
    try:
        try:
            minted = await session_client.create_token(MA_TOKEN_NAME)
        except MAError:
            # MA refused the session token or is unreachable: the stored row is
            # untouched (the contract's DB-untouched arm) and the browser lands
            # on the panel with the error marker. Names-only logging (the
            # ha_options.py precedent) — never a token value.
            logger.warning("MA sign-in could not mint a token; the stored credential is unchanged")
            return RedirectResponse(f"{_spa_root(request)}?{ERROR_QUERY}", status_code=302)
        finally:
            await session_client.aclose()

        if not minted or not minted.strip():
            logger.warning("MA returned an empty token for auth/token/create")
            return RedirectResponse(f"{_spa_root(request)}?{ERROR_QUERY}", status_code=302)

        try:
            await store_credential(request.app.state.db, minted)
        except ValueError:
            # store_credential's blank guard (the empty-token arm above) and
            # nothing else is expected here; a refused write must never answer
            # as if the sign-in succeeded.
            logger.warning("MA sign-in could not store the minted credential")
            return RedirectResponse(f"{_spa_root(request)}?{ERROR_QUERY}", status_code=302)
    except Exception:
        # Belt on braces: an unexpected failure in the exchange must not become a
        # 200-shaped success or leak an exception message (which could carry a
        # URL) to the browser. Logged without arguments, redirected like any other
        # MA failure.
        logger.exception("MA sign-in failed unexpectedly")
        return RedirectResponse(f"{_spa_root(request)}?{ERROR_QUERY}", status_code=302)

    # A completed sign-in both claims and clears: token_source becomes "signin"
    # (U04's reserved value activates) and the banner goes away — then the
    # resolution helper re-points the LIVE client, option still winning.
    _auth_state(request).signed_in()
    # force: this IS the state change, so the live client must take the resolved
    # token even when the row was just replaced with an equivalent-looking value.
    await apply_ma_token(request.app.state.db, _ma(request), _auth_state(request), force=True)
    return RedirectResponse(_spa_root(request), status_code=302)


@router.post(DISCONNECT_PATH)
async def ma_auth_disconnect(request: Request) -> dict[str, bool]:
    """Forget the stored credential (the SPA's Disconnect action).

    No MA command: revoking MA's side of the token is a manual step in MA's own
    Settings → Profile (no token id is persisted to revoke by — intent Non-goals).
    Idempotent — an already-disconnected install still answers 200.
    """
    await delete_credential(request.app.state.db)
    state = _auth_state(request)
    state.disconnected()
    # Drop the token from the live client too (unless an option still supplies
    # one — resolution decides, the route does not).
    await apply_ma_token(request.app.state.db, _ma(request), state, force=True)
    return {"disconnected": True}


@router.get(CREDENTIAL_PATH)
async def ma_auth_credential(request: Request) -> dict[str, object]:
    """The Connected state's data: whether a sign-in credential exists and when it
    was created. NEVER the token — the frozen contract's "not returned by any GET"
    rule; this route exists so the SPA can show ``created_at`` without the status
    response growing a fifth field (which U04's published-schema pin forbids)."""
    row = await get_credential(request.app.state.db)
    return {"connected": row is not None, "created_at": row["created_at"] if row else None}


class CallbackAccessLogFilter(logging.Filter):
    """Drop the query string from the access-log line for the callback path (D4).

    uvicorn logs ``'%s - "%s %s HTTP/%s" %d'`` where the third positional is
    ``scope["path"] + "?" + query_string`` (``get_path_with_query_string``,
    ``protocols/http/*_impl.py``), so the session token would otherwise be written
    to the container log on every sign-in attempt — including the failed ones
    anyone can generate. Matching is on the recorded path's SUFFIX (under ingress
    the raw path still carries the prefix), and the rewrite is in place: returning
    ``False`` would drop the whole line, which is worse for the operator than an
    uninformative path.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3:
            target = args[2]
            if isinstance(target, str):
                path = target.split("?", 1)[0]
                if path.endswith(ACCESS_LOG_CALLBACK_SUFFIX):
                    record.args = (*args[:2], path, *args[3:])
        return True


def install_access_log_redaction(logger_name: str = "uvicorn.access") -> CallbackAccessLogFilter:
    """Attach the callback redaction filter to the uvicorn access logger.

    Idempotent: re-installing replaces the previous instance rather than stacking
    filters, so ``create_app`` (which tests call many times) leaves exactly one.
    """
    access_logger = logging.getLogger(logger_name)
    for existing in list(access_logger.filters):
        if isinstance(existing, CallbackAccessLogFilter):
            access_logger.removeFilter(existing)
    installed = CallbackAccessLogFilter()
    access_logger.addFilter(installed)
    return installed
