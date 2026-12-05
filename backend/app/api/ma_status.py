"""``GET /api/ma/status`` — the MA connection truth (app-distribution U04/U05).

A supervised install with no ``MA_ACCESS_TOKEN`` fails opaquely: every MA command
surfaces as a generic ``ma_error`` (``docs/ha-bridge.md``'s troubleshooting row).
This route is the read-only surface that makes that state visible, and the reason
it exists at all is that MA's app-mode no-login is the Supervisor discovery
handoff and closed to apps (intent F1-F5, recorded with its citations in
``docs/ma-auth.md``).

Three properties are the whole contract:

* **it reads the resolution order, never a token value** — the five values come
  from :func:`app.ma.credentials.resolve_ma_token` and the process
  :class:`app.ma.credentials.MaAuthState`. ``MA_ACCESS_TOKEN`` is the invariant-20
  options bridge's output (the bridge exports non-blank option values under their
  own names, so the env *is* the post-bridge view; a blank or whitespace value is
  the same arm as an absent one, the bridge's own rule), and U05's stored sign-in
  credential is the arm below it.
* **it never calls MA** — it must answer when MA is down, which is precisely the
  case an operator is diagnosing. Nothing here imports ``app/ma/client.py`` or
  httpx; ``tests/test_ma_status_api.py`` pins both the observable (an unreachable
  ``MA_BASE_URL`` still answers 200) and the structure.
* **U05 added two fields and changed no shape rule** — ``needs_reauth`` (a boolean
  that is true only for the stored-credential arm after MA refused it) and the
  reachable ``token_source: "signin"`` U04 reserved. The published schema is still
  asserted field-by-field, so a sixth field has to be declared and pinned.

Like its siblings (``app/api/health.py``, ``app/api/whoami.py``) this is a new
one-file router on the same ``/api`` mount: it registers no exception handler,
because there is nothing that can fail here and a base-class handler would rewrite
error semantics for every other route (invariant 23). The ``X-Ingress-Path``
middleware gives the bare + prefixed duality by construction (invariants 10/14).
"""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from app.ma.config import MAConfig
from app.ma.credentials import MaAuthState, needs_reauth, resolve_ma_token

router = APIRouter(tags=["ma-status"])


class MaStatusOut(BaseModel):
    """The frozen contract's fields — no token value, ever.

    ``extra="forbid"`` is part of the freeze, not decoration: without it a later
    unit can hand this model an unexpected keyword and Pydantic drops it silently,
    so the wire shape looks unchanged while the code says otherwise. With it, the
    next field has to be declared, and declaring it trips the published-schema pin
    in ``tests/test_ma_status_api.py``.
    """

    model_config = ConfigDict(extra="forbid")

    token_present: bool
    token_source: Literal["option", "signin", "none"]
    base_url: str
    stream_base_url: str | None = None
    # U05: true when the STORED sign-in credential is live and MA refused it
    # (revoked/expired). The SPA's Connect button is the re-entry point (intent's
    # deliberate alternative to pre-empting MA's token expiry). False for the
    # option arm always — an operator-managed token is not fixed by signing in.
    needs_reauth: bool = False


@router.get("/ma/status", response_model=MaStatusOut)
async def ma_status_route(request: Request) -> MaStatusOut:
    """Report how this process would reach Music Assistant, without asking it.

    Resolved per request rather than cached at app start (the ``create_app``
    convention): the reads are one ``os.environ`` lookup plus one indexed row, and
    a sign-in or a disconnect changes the answer immediately — binding the route to
    the boot-time client would report the boot answer after that changes.

    ``auth_state`` is read off ``app.state`` (the factory's seam) rather than
    re-derived, because the flag is a record of what the LIVE client has observed;
    a missing one (a hand-built app in a test) is honestly "no evidence yet".
    """
    config = MAConfig.from_env()
    auth_state: MaAuthState | None = getattr(request.app.state, "ma_auth", None)
    token = await resolve_ma_token(request.app.state.db)
    # The option is the only source this route reports as "option": an env token
    # means the bridge supplied one, and it wins over the stored row by the
    # resolution order. MAConfig strips the value, so this is the bridge's rule.
    token_present = bool(token.token)
    return MaStatusOut(
        token_present=token_present,
        token_source=token.source,
        base_url=config.base_url,
        stream_base_url=config.stream_base_url,
        needs_reauth=needs_reauth(auth_state, token),
    )
