"""``GET /api/ma/status`` — the MA connection truth (app-distribution U04).

A supervised install with no ``MA_ACCESS_TOKEN`` fails opaquely: every MA command
surfaces as a generic ``ma_error`` (``docs/ha-bridge.md``'s troubleshooting row).
This route is the read-only surface that makes that state visible *before* the
sign-in flow (U05) replaces the warning, and the reason it exists at all is that
MA's app-mode no-login is the Supervisor discovery handoff and closed to apps
(intent F1-F5, recorded with its citations in ``docs/ma-auth.md``).

Two properties are the whole contract:

* **it reads only the environment** — the four values come from
  :class:`app.ma.config.MAConfig` (invariant 18's config), whose ``access_token``
  is the invariant-20 options bridge's output (the bridge exports non-blank option
  values under their own names, so the env *is* the post-bridge view; a blank or
  whitespace value is the same arm as an absent one, the bridge's own rule).
* **it never calls MA** — it must answer when MA is down, which is precisely the
  case an operator is diagnosing. Nothing here imports ``app/ma/client.py`` or
  httpx; ``tests/test_ma_status_api.py`` pins both the observable (an unreachable
  ``MA_BASE_URL`` still answers 200) and the structure.

Like its siblings (``app/api/health.py``, ``app/api/whoami.py``) this is a new
one-file router on the same ``/api`` mount: it registers no exception handler,
because there is nothing that can fail here and a base-class handler would rewrite
error semantics for every other route (invariant 23). The ``X-Ingress-Path``
middleware gives the bare + prefixed duality by construction (invariants 10/14).

``token_source`` is a three-member ``Literal`` while only two members are
producible here: ``"signin"`` is U05's stored-credential arm, frozen now so U05
adds a branch and not a wire-shape change. The emitted set is pinned to
``{"option", "none"}`` by ``tests/test_ma_status_api.py``.
"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from app.ma.config import MAConfig

router = APIRouter(tags=["ma-status"])


class MaStatusOut(BaseModel):
    """The frozen contract's four fields — no token value, ever.

    ``extra="forbid"`` is part of the freeze, not decoration: without it a later
    unit can hand this model an unexpected keyword and Pydantic drops it silently,
    so the wire shape looks unchanged while the code says otherwise. With it, the
    fifth field has to be declared, and declaring it trips the published-schema
    pin in ``tests/test_ma_status_api.py``.
    """

    model_config = ConfigDict(extra="forbid")

    token_present: bool
    token_source: Literal["option", "signin", "none"]
    base_url: str
    stream_base_url: str | None = None


@router.get("/ma/status", response_model=MaStatusOut)
async def ma_status_route() -> MaStatusOut:
    """Report how this process would reach Music Assistant, without asking it.

    The config is resolved per request rather than once at app start (the
    ``create_app`` convention): nothing here races a constructed client, the reads
    are a ``os.environ`` lookup, and U05 re-resolves the token through the stored
    credential — binding the route to the boot-time client would report the boot
    answer after that changes.
    """
    config = MAConfig.from_env()
    # MAConfig strips the token, so this is the bridge's own non-blank rule.
    token_present = bool(config.access_token)
    return MaStatusOut(
        token_present=token_present,
        # "signin" is deliberately unreachable in this unit (U05 owns the stored
        # credential that produces it).
        token_source="option" if token_present else "none",
        base_url=config.base_url,
        stream_base_url=config.stream_base_url,
    )
