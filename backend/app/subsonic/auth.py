"""Subsonic credential gate (subsonic-api unit 01, D2).

Four credential mechanisms over the ``subsonic_credentials`` table (D2):
clear-text ``p``, ``enc:``-hex ``p``, salt+token (``t`` == md5(secret + s),
verified case-insensitively), and ``apiKey`` against the at-rest sha256 list.
The recoverable ``password_secret`` is the point, not an oversight (fact 2):
token auth is unverifiable from a hash. The credential row is the identity
(D3/A7) — ``X-Remote-User-Id`` is never consulted under ``/rest``
(invariant 25 generalized), and the winning mechanism is recorded on
``request.state.subsonic_auth_method``. No endpoint is exempt: every handler
calls ``authenticate`` itself, so even ping validates.

Mechanism comparisons run through ``hmac.compare_digest`` (R5). Common-param
checks (``v``/``c``/``u``-or-``apiKey`` -> 10) are the router's, not here;
this module owns only the credential matrix.
"""

import hashlib
import hmac

from fastapi import Request

from app.db.database import Database
from app.db.subsonic_credentials import get_by_api_key, get_by_username
from app.subsonic.envelope import SubsonicError, params


def _password_from_param(value: str) -> str:
    """``enc:``+hex-of-utf8 decodes; anything else (bad hex included) is literal."""
    if value.startswith("enc:"):
        try:
            return bytes.fromhex(value[4:]).decode("utf-8")
        except ValueError:
            return value
    return value


def _check_password(present: str | None, secret: str) -> bool:
    if present is None:
        return False
    candidate = _password_from_param(present)
    return hmac.compare_digest(candidate.encode("utf-8"), secret.encode("utf-8"))


def _check_token(token: str | None, salt: str, secret: str) -> bool:
    if token is None:
        return False
    digest = hashlib.md5(f"{secret}{salt}".encode()).hexdigest()
    return hmac.compare_digest(digest.encode("ascii"), token.lower().encode("utf-8"))


# Frozen-contract codes (fact 3): 41 (token authentication not supported) is defined-unreachable
# here; 42 (auth method unsupported) is raised by system.token_info per R4. Raises use literals.
async def authenticate(request: Request, db: Database) -> dict:
    """Verify the request's credentials; return the row or raise SubsonicError.

    Re-parses params via ``envelope.params`` — safe on formPost POSTs because
    Starlette caches the body. The returned row (``user_id``, ``username``,
    ...) is the caller's identity; the mechanism is on
    ``request.state.subsonic_auth_method`` (A7). Codes are frozen: 40
    missing/wrong credential, unknown user, or incomplete token mechanism,
    43 multi-mechanism (and ``u`` alongside ``apiKey``), 44 unknown API key.
    """
    p = await params(request)
    has_password = p.has("p")
    has_token = p.has("t") or p.has("s")
    has_api_key = p.has("apiKey")
    mechanisms = has_password + has_token + has_api_key
    if mechanisms > 1:
        raise SubsonicError(43, "Multiple authentication mechanisms provided")
    if mechanisms == 0:
        raise SubsonicError(40, "Wrong username or password")
    if has_api_key:
        if p.has("u"):
            raise SubsonicError(43, "Parameter u may not be provided with apiKey")
        row = await get_by_api_key(db, p.get("apiKey") or "")
        if row is None:
            raise SubsonicError(44, "Invalid API key")
        request.state.subsonic_auth_method = "apiKey"
        return row
    if has_token and not (p.has("t") and p.has("s")):
        raise SubsonicError(40, "Wrong username or password")
    username = p.get("u") or ""
    row = await get_by_username(db, username)
    if row is None:
        raise SubsonicError(40, "Wrong username or password")
    secret = row["password_secret"] or ""
    if not secret:
        # Blank-secret trap: the repo (upsert_bootstrap) stays un-opinionated,
        # so any future writer (intent 9) can land an empty secret; it would
        # otherwise authenticate on the public constants md5("") (empty p, or
        # t == md5(salt)). Refuse before any comparison. The apiKey path above
        # never reads the secret and is untouched.
        raise SubsonicError(40, "Wrong username or password")
    if has_password:
        ok = _check_password(p.get("p"), secret)
        method = "password"
    else:
        ok = _check_token(p.get("t"), p.get("s") or "", secret)
        method = "token"
    if not ok:
        raise SubsonicError(40, "Wrong username or password")
    request.state.subsonic_auth_method = method
    return row
