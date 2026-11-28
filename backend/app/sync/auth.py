"""Sync credential gate (local-file-sync unit-02, intent-8 D1).

Two mechanisms over the existing ``subsonic_credentials`` table: ``Authorization:
Bearer <apiKey>`` (the at-rest sha256 list, ``get_by_api_key``) and
``Authorization: Basic base64(username:password)`` (clear or ``enc:``-hex, the
intent-6 D2 ``p`` semantics). The password helpers are IMPORTED from
``app.subsonic.auth``, not copied: two gates over one table must not be able to
drift on what a valid secret is (the frozen contract's rule).

The credential row is the identity (D1): ``request.state.sync_user_id`` is the
row's ``user_id`` and ``request.state.sync_auth_method`` records the winning
mechanism (``apiKey`` | ``basic``). No ``X-Remote-User-*`` header is ever
consulted — a direct sync client sits outside the supervisor proxy's trust
domain, so any header identity would be forgeable (invariant 25 generalized;
invariant 7's resolution belongs to the SPA/proxy surface only). The
header-never-wins pin lives in tests/test_sync_auth.py, which records every
header name this module looks up.

Refusals all raise ``SyncUnauthorized`` — the same answer for missing,
malformed, unsupported-scheme, unknown-user/key, wrong-secret and blank-secret
cases, so the response cannot be used to probe which of them happened, and no
secret is ever logged (D1). Every secret compare runs through
``hmac.compare_digest``, including the apiKey arm inside
``db.subsonic_credentials.get_by_api_key`` (R5's discipline, reused rather than
re-implemented).

Like the subsonic gate, no endpoint is exempt: every ``/api/sync`` handler
calls ``authenticate_sync`` itself, so the probe route validates too.
"""

import base64
import binascii

from fastapi import Request

from app.db.database import Database
from app.db.subsonic_credentials import get_by_api_key, get_by_username
from app.subsonic.auth import _check_password, _password_from_param

# The two helpers are re-exported, not just imported: the frozen contract's
# "import them, do not copy" is pinned by a test asserting identity with
# app.subsonic.auth, and _password_from_param has no call site of its own here
# (it is reached through _check_password) — listing both keeps that re-export
# from reading as a dead import.
__all__ = [
    "SyncUnauthorized",
    "authenticate_sync",
    "_password_from_param",
    "_check_password",
]


class SyncUnauthorized(Exception):
    """401; answered by the router's specific-class handler (invariant 23)."""


def _refuse() -> SyncUnauthorized:
    """One refusal shape for every failure arm (D1: no probing signal, no secret)."""
    return SyncUnauthorized("Valid sync credentials are required")


def _split_scheme(header: str) -> tuple[str, str] | None:
    """``(scheme, credential)`` from a well-formed single-token ``Scheme token``
    header, else ``None``.

    The scheme match is EXACT, not RFC 9110's case-insensitive one: the frozen
    contract names ``Bearer`` and ``Basic`` and refuses "any other" header, and
    refusing what it does not name is the fail-closed reading (every real
    client sends the canonical spelling; see the report's ASSUMPTIONS). Two
    whitespace-separated parts only — ``Bearer a b`` is malformed, not a
    credential with a space in it (neither a key nor a base64 blob can contain
    one).
    """
    parts = header.split(" ")
    if len(parts) != 2:
        return None
    scheme, credential = parts
    if not scheme or not credential:
        return None
    return scheme, credential


async def authenticate_sync(request: Request, db: Database) -> dict:
    """Verify the request's credentials; return the row or raise SyncUnauthorized.

    The returned row (``user_id``, ``username``, ...) is the caller's identity
    and the ONLY identity this surface has; the mechanism is recorded on
    ``request.state.sync_auth_method``. Nothing is written to ``request.state``
    before a row is verified, so a refused request leaves no stale identity for
    a later handler to trust.
    """
    header = request.headers.get("authorization")
    if header is None:
        raise _refuse()
    split = _split_scheme(header)
    if split is None:
        raise _refuse()
    scheme, credential = split
    if scheme == "Bearer":
        row = await get_by_api_key(db, credential)
        if row is None:
            raise _refuse()
        request.state.sync_user_id = row["user_id"]
        request.state.sync_auth_method = "apiKey"
        return row
    if scheme != "Basic":
        raise _refuse()
    try:
        decoded = base64.b64decode(credential, validate=True)
    except (binascii.Error, ValueError):
        raise _refuse() from None
    try:
        pairs = decoded.decode("utf-8")
    except UnicodeDecodeError:
        raise _refuse() from None
    username, separator, password = pairs.partition(":")
    if not separator:
        raise _refuse()
    row = await get_by_username(db, username)
    if row is None:
        raise _refuse()
    secret = row["password_secret"] or ""
    if not secret:
        # Blank-secret trap (intent-6 G4, same shape): ``_check_password("", "")``
        # compares two empty strings and returns True, so a row whose
        # password_secret is empty — the repo stays un-opinionated, any future
        # writer (intent 9) can land one — would authenticate on a blank
        # password. Refuse before any comparison. The apiKey arm above never
        # reads the secret and is untouched.
        raise _refuse()
    if not _check_password(password, secret):
        raise _refuse()
    request.state.sync_user_id = row["user_id"]
    request.state.sync_auth_method = "basic"
    return row
