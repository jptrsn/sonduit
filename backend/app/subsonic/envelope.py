"""Subsonic REST envelope, params, and the error type (unit-01, frozen contract).

Owns the single ``subsonic-response`` success/failure shape (status, version
"1.16.1", type "sonduit", serverVersion "1.0.0", openSubsonic true, serverUrl,
then payload keys or an ``error`` object), the formPost param merge (query
pairs then urlencoded body pairs, last value wins — R1), ``serverUrl``
composition (invariant 14 duality + ``X-Forwarded-Proto``/``Host``, R9), and
``SubsonicError``. The registered handler renders every failure as the
HTTP-200 envelope (Subsonic convention: clients read the envelope, not the
status — sole exception the unknown-method 404, built by the router). JSONP
(``f=jsonp``) wraps both statuses with ``application/javascript`` (R10).

No auth lives here: each ``HANDLERS`` entry owns its credential gate
(Step 3/4), so this module stays auth-free.
"""

import json
import re
from urllib.parse import parse_qsl

from fastapi import Request
from starlette.responses import Response

VERSION = "1.16.1"
SERVER_TYPE = "sonduit"
SERVER_VERSION = "1.0.0"

_FORM_MEDIA = "application/x-www-form-urlencoded"


class SubsonicError(Exception):
    """A Subsonic failure carried as ``(code, message[, help_url])``."""

    def __init__(self, code: int, message: str, help_url: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.help_url = help_url


class Params:
    """Merged query + urlencoded-form params; scalar access is last-value-wins."""

    def __init__(self, pairs: list[tuple[str, str]]) -> None:
        self._pairs = pairs

    def get(self, name: str, default: str | None = None) -> str | None:
        value = default
        for key, val in self._pairs:
            if key == name:
                value = val
        return value

    def getlist(self, name: str) -> list[str]:
        return [val for key, val in self._pairs if key == name]

    def has(self, name: str) -> bool:
        return any(key == name for key, _ in self._pairs)


def _is_form(request: Request) -> bool:
    media = request.headers.get("content-type", "").split(";")[0].strip().lower()
    return media == _FORM_MEDIA


async def params(request: Request) -> Params:
    """Query pairs first, then (urlencoded body only) parsed form pairs (R1).

    ``request.form()`` is never used: python-multipart is not installed.
    """
    pairs = list(request.query_params.multi_items())
    if _is_form(request):
        body = (await request.body()).decode("utf-8", errors="replace")
        pairs += parse_qsl(body, keep_blank_values=True)
    return Params(pairs)


def require(params: Params, *names: str) -> None:
    """Raise the error-10 envelope for a missing or blank required parameter."""
    for name in names:
        if not params.get(name):
            raise SubsonicError(10, f"Required {name} parameter not specified")


def _first_header_value(value: str | None) -> str:
    """First comma-list value of a forwarded header, stripped ('' if absent)."""
    return value.split(",")[0].strip() if value else ""


def _server_url(request: Request) -> str:
    """Compose ``{scheme}://{host}{ingress_prefix}``, never a trailing slash (R9).

    A forwarded value is honoured only when its first list item is non-blank:
    a proxy-sent ``X-Forwarded-Proto: " "`` must not yield ``://host``, and
    an only-blank ``X-Forwarded-Host`` must not yield ``http:`` — each falls
    back to its request-derived source (URL scheme, then Host header).
    """
    scheme = _first_header_value(request.headers.get("x-forwarded-proto")) or request.url.scheme
    host = _first_header_value(request.headers.get("x-forwarded-host"))
    if not host:
        host = _first_header_value(request.headers.get("host"))
    prefix = getattr(request.state, "ingress_path", "")
    return f"{scheme}://{host}{prefix}".rstrip("/")


def _envelope(request: Request, status: str) -> dict:
    return {
        "status": status,
        "version": VERSION,
        "type": SERVER_TYPE,
        "serverVersion": SERVER_VERSION,
        "openSubsonic": True,
        "serverUrl": _server_url(request),
    }


_JSONP_CALLBACK = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")


def callback_for(params: Params) -> str | None:
    """The JSONP callback name when ``f=jsonp`` and one is set, else None (R10).

    Defense-in-depth: a callback that is not a JavaScript identifier yields
    None — the renderer never wraps a body with a scriptable string, even on
    the failure path where the router's error-0 rejection is what surfaced.
    ``f`` is matched case-insensitively (``f=JSONP`` wraps like ``f=jsonp``).
    """
    if (params.get("f") or "").lower() == "jsonp":
        callback = params.get("callback") or None
        if callback is not None and not _JSONP_CALLBACK.fullmatch(callback):
            return None
        return callback
    return None


def callback_for_request(request: Request) -> str | None:
    """JSONP callback resolved from QUERY params only (A2: jsonp is a
    browser-GET technique) — symmetric across every renderer, so a formPost
    body asking ``f=jsonp`` renders plain JSON on success and failure alike.
    """
    return callback_for(Params(list(request.query_params.multi_items())))


def _render(body: dict, callback: str | None, status_code: int) -> Response:
    document = json.dumps(body)
    if callback:
        return Response(
            content=f"{callback}({document})",
            media_type="application/javascript",
            status_code=status_code,
        )
    return Response(content=document, media_type="application/json", status_code=status_code)


def ok(request: Request, payload: dict) -> Response:
    """HTTP-200 success envelope; payload keys are siblings inside the response.

    Sync by contract (A2): it never reads the body, so JSONP is decided from
    query params only.
    """
    body = {"subsonic-response": {**_envelope(request, "ok"), **payload}}
    return _render(body, callback_for_request(request), 200)


def failure_response(
    request: Request,
    exc: SubsonicError,
    *,
    status_code: int = 200,
    callback: str | None = None,
) -> Response:
    """Failure envelope; ``helpUrl`` appears only when the error carries one."""
    error: dict = {"code": exc.code, "message": exc.message}
    if exc.help_url is not None:
        error["helpUrl"] = exc.help_url
    body = {"subsonic-response": {**_envelope(request, "failed"), "error": error}}
    return _render(body, callback, status_code)
