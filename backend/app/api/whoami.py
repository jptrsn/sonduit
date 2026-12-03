"""``GET /api/whoami`` — the identity the proxy gave this request (U6, intent 9 D6).

One route, one read, zero writes and zero MA calls: it reports the *server-side*
resolution of intent-4 D7's header family so the SPA can show who it is talking
as. The SPA never sends an identity header (invariant 25) and never learns its
identity from anything but this response — reading a client-supplied identity
would split invariant 7's single source of truth into two, one of them
forgeable (the reason the chip exists at all).

``user_id`` is invariant 7's resolution and nothing else: a missing (or blank)
``X-Remote-User-Id`` is the default user, exactly as on every other read route.
``display_name`` is the sibling ``X-Remote-User-Display-Name`` header verbatim
when the proxy supplies a non-blank one and ``null`` when it does not — the
honest-NULL discipline this intent's history rows already follow (invariant
36): sonduit has no user directory and inventing a name (or echoing the id back
as one) would put words in the proxy's mouth. ``is_default`` is the equality
``user_id == DEFAULT_USER_ID``, which is what lets the header chip fall back to
"Sonduit" for a single-user install instead of showing the literal string
``default``.

Placement is the unit spec's owner's choice ("``app/api/stats.py`` or a new
one-line router"); this is the new one-line router, so ``app/api/stats.py``
(invariant 37: registers no handler, writes nothing, identity from the header
only) keeps its own surface. Like its siblings it registers no exception
handler — there is no id to miss and no state that can be corrupt, so the only
refusals are FastAPI's own, and a base-class handler would rewrite error
semantics for every other route in the app (invariant 23). The existing
``X-Ingress-Path`` middleware gives bare + prefixed duality by construction
(invariants 10/14).
"""

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.db.users import (
    DEFAULT_USER_ID,
    REMOTE_USER_DISPLAY_NAME_HEADER,
    REMOTE_USER_HEADER,
    resolve_user_id,
)

router = APIRouter(tags=["whoami"])


class WhoamiOut(BaseModel):
    """The frozen contract's three fields — no email, no HA group, no token."""

    user_id: str
    display_name: str | None = None
    is_default: bool


@router.get("/whoami", response_model=WhoamiOut)
async def whoami_route(request: Request) -> WhoamiOut:
    """Report the resolved identity from the proxy headers (never from the client)."""
    user_id = resolve_user_id(request.headers.get(REMOTE_USER_HEADER))
    raw_name = request.headers.get(REMOTE_USER_DISPLAY_NAME_HEADER)
    display_name = raw_name.strip() if raw_name is not None else ""
    return WhoamiOut(
        user_id=user_id,
        # A blank/whitespace name is no name — the same blank-means-absent rule
        # ``resolve_user_id`` applies to the id header.
        display_name=display_name or None,
        is_default=user_id == DEFAULT_USER_ID,
    )
