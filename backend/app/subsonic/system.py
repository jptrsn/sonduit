"""Subsonic system methods (subsonic-api unit 01, fact 12 / D3 / D9 / R4).

The eight endpoints every Subsonic client probes first. Payload shapes are
frozen (fact 12): legacy clients refuse unlicensed servers, so ``getLicense``
answers valid unconditionally; the ``getUser`` role table (D3) mirrors what
sonduit actually serves — playlists/comments/downloads yes, jukebox/upload/
share no. ``tokenInfo`` belongs to the apiKeyAuthentication extension and so
answers apiKey-authenticated requests only (R4). ``getScanStatus`` reports a
live track count; ``startScan`` is refused with code 0 because scanning is
Music Assistant's job, and ``getAvatar`` answers 70 because there are no
avatars (D9).

No handler is auth-exempt — each begins by authenticating (A2/D3), and the
credential row, never ``X-Remote-User-Id``, is the identity (invariant 25).
``SubsonicError`` propagates uncaught; the registered handler renders it.
"""

from collections.abc import Awaitable, Callable

from fastapi import Request
from starlette.responses import Response

from app.subsonic.auth import authenticate
from app.subsonic.envelope import Params, SubsonicError, ok, require

# Same shape as router.Handler (the import direction is router -> system, so
# the alias is mirrored here rather than imported to avoid a cycle).
Handler = Callable[[Request, Params], Awaitable[Response]]

LICENSE = {
    "valid": True,
    "email": "sonduit@localhost",
    "licenseExpires": "2099-01-01T00:00:00Z",
    "allowedDownloads": 500,
}
EXTENSIONS = [
    {"name": "formPost", "versions": [1]},
    {"name": "apiKeyAuthentication", "versions": [1]},
]
_ROLES = {
    "email": "",
    "folder": [1],
    "scrobblingEnabled": True,
    "adminRole": False,
    "settingsRole": True,
    "downloadRole": True,
    "uploadRole": False,
    "playlistRole": True,
    "coverArtRole": False,
    "commentRole": True,
    "podcastRole": False,
    "streamRole": True,
    "jukeboxRole": False,
    "shareRole": False,
}


async def ping(request, p: Params) -> Response:
    await authenticate(request, request.app.state.db)
    return ok(request, {})


async def get_license(request, p: Params) -> Response:
    await authenticate(request, request.app.state.db)
    return ok(request, {"license": LICENSE})


async def get_open_subsonic_extensions(request, p: Params) -> Response:
    await authenticate(request, request.app.state.db)
    return ok(request, {"openSubsonicExtensions": EXTENSIONS})


async def token_info(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    if getattr(request.state, "subsonic_auth_method", None) != "apiKey":
        raise SubsonicError(42, "Only API key authentication is supported")
    return ok(request, {"tokenInfo": {"username": cred["username"]}})


async def get_user(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    require(p, "username")
    # Casefold mirrors the NOCASE credential lookup (subsonic_credentials),
    # so a differently-cased own-username is "own", not foreign (50).
    if p.get("username", "").casefold() != cred["username"].casefold():
        raise SubsonicError(50, "Requested user does not exist")
    return ok(request, {"user": {"username": cred["username"], **_ROLES}})


async def get_scan_status(request, p: Params) -> Response:
    await authenticate(request, request.app.state.db)
    count = await request.app.state.db.scalar("SELECT COUNT(*) FROM tracks")
    return ok(request, {"scanStatus": {"scanning": False, "count": count}})


async def start_scan(request, p: Params) -> Response:
    await authenticate(request, request.app.state.db)
    raise SubsonicError(0, "Scanning is managed by Music Assistant")


async def get_avatar(request, p: Params) -> Response:
    await authenticate(request, request.app.state.db)
    raise SubsonicError(70, "Avatar not found")


HANDLERS: dict[str, Handler] = {
    "ping": ping,
    "getLicense": get_license,
    "getOpenSubsonicExtensions": get_open_subsonic_extensions,
    "tokenInfo": token_info,
    "getUser": get_user,
    "getScanStatus": get_scan_status,
    "startScan": start_scan,
    "getAvatar": get_avatar,
}
