"""Subsonic REST router: the single ``/rest/{method}`` dispatcher (R2/R3).

One ``APIRouter``, a catch-all ``/rest/{method:path}`` route plus a bare
``/rest`` (D1: no ``/rest/*`` path may escape into the static mount or the
sonduit JSON error model, so every ``/rest`` shape — multi-segment, trailing
slash, bare — answers the Subsonic envelope). Dispatch merges params (R1),
then checks in the frozen precedence: ``f`` (xml -> 0, jsonp-without-callback
-> 0, jsonp-with-bad-callback -> 0) first, then the common params (``v``/``c``
required, ``u``-or-``apiKey`` required -> 10), then a lookup of the method
name (trailing slashes stripped, then a trailing ``.view`` stripped so both
spellings hit one handler) in the module-level ``HANDLERS`` table.
Unknown names answer HTTP-404 with the error-0 "Unknown OpenSubsonic API
call" envelope (R2); it is the catch-all because no other ``/rest`` route is
registered.

Auth shape (chosen, A2): dispatch owns only the common-param checks; each
``HANDLERS`` entry owns its credential gate — every handler begins with
``cred = await authenticate(request, db)`` (Step 3/4), so an unauthenticated
call fails inside the handler before it can touch a payload. ``HANDLERS``
starts empty; each unit merges its per-domain handler dict into it with one
line (Step 4 merges the system handlers).
"""

from collections.abc import Awaitable, Callable

from fastapi import APIRouter, FastAPI, Request
from starlette.responses import Response

from app.subsonic.auth import authenticate
from app.subsonic.envelope import (
    Params,
    SubsonicError,
    callback_for,
    callback_for_request,
    failure_response,
    params,
    require,
)
from app.subsonic.system import HANDLERS as SYSTEM_HANDLERS

router = APIRouter()

# Method name -> async handler(request, params) -> Response. Populated by
# later units (system, browsing, playlists, ...); empty at this step, so
# every reachable method currently answers the unknown-method 404/0.
Handler = Callable[[Request, Params], Awaitable[Response]]
HANDLERS: dict[str, Handler] = {}
HANDLERS.update(SYSTEM_HANDLERS)


def _check_format(p: Params) -> None:
    """Reject ``f`` values this build does not serve (error 0, frozen message).

    The callback-identifier rule is delegated to ``callback_for`` (one regex,
    envelope.py); a set callback it refuses is not a JavaScript identifier.
    """
    fmt = p.get("f")
    if fmt == "xml":
        raise SubsonicError(0, "XML output not supported")
    if fmt == "jsonp":
        callback = p.get("callback")
        if not callback:
            raise SubsonicError(0, "JSONP output requires a callback parameter")
        if callback_for(p) is None:
            raise SubsonicError(0, "JSONP callback must be a valid JavaScript identifier")


def _strip_view(method: str) -> str:
    return method[: -len(".view")] if method.endswith(".view") else method


async def _dispatch(request: Request, method: str) -> Response:
    """Merge params, enforce common-param checks, then look up the handler.

    Each ``HANDLERS`` value owns its own ``await authenticate(...)`` gate as
    its first statement (A2), so no auth call lives on the handler path —
    Step 4 adds it inside each handler rather than at the table lookup. The
    handler-miss branch is the one exception (R3): with no handler to own the
    gate, authentication runs before the 404, so unauthenticated callers get
    the auth failure envelope (40), not the unknown-method 404.

    The path converter is ``:path``, so multi-segment names (``a/b``) reach
    the handler-miss branch instead of FastAPI's ``{"detail": ...}``, and
    trailing slashes are stripped here so ``/rest/ping/`` serves the ping
    handler (D1).
    """
    method = method.rstrip("/")
    p = await params(request)
    _check_format(p)
    require(p, "v", "c")
    if not p.get("u") and not p.get("apiKey"):
        raise SubsonicError(10, "Required username parameter not specified")
    handler = HANDLERS.get(_strip_view(method))
    if handler is None:
        await authenticate(request, request.app.state.db)
        exc = SubsonicError(0, "Unknown OpenSubsonic API call")
        return failure_response(
            request, exc, status_code=404, callback=callback_for_request(request)
        )
    return await handler(request, p)


@router.api_route("/rest/{method:path}", methods=["GET", "POST"])
async def dispatch(request: Request, method: str) -> Response:
    """Catch-all: every ``/rest/<anything>`` shape, multi-segment included."""
    return await _dispatch(request, method)


@router.api_route("/rest", methods=["GET", "POST"])
async def dispatch_bare(request: Request) -> Response:
    """Bare ``/rest`` answers the envelope (empty name -> handler miss), not
    the static-mount 404 (D1). A separate endpoint so FastAPI never binds a
    defaulted ``method`` as a query parameter."""
    return await _dispatch(request, "")


def include_subsonic(application: FastAPI) -> None:
    """Mount the subsonic router on the app (before the static mount)."""
    application.include_router(router)


def register_subsonic_error_handlers(application: FastAPI) -> None:
    """Render ``SubsonicError`` as the HTTP-200 failure envelope.

    Registered for the specific ``SubsonicError`` class only (invariant 23),
    never a base class, mirroring ``register_scope_error_handlers``. JSONP
    wraps the failure body too (R10), resolved from query params only
    (``callback_for_request``) so every renderer treats a body-callback as
    plain JSON (A2 symmetry).
    """

    @application.exception_handler(SubsonicError)
    async def subsonic_failure(request: Request, exc: SubsonicError) -> Response:
        return failure_response(
            request, exc, status_code=200, callback=callback_for_request(request)
        )
