"""Playlist API surface (unit-03, intent D7 — the contract ingress-ui consumes).

CRUD over per-user playlists of both kinds: routes, D7 shapes, and the
structured error model ({"error": {"type", "detail"}}) for the domain
exceptions; validation errors (bad names, grammar violations, bad payloads)
answer standard pydantic 422 so a rule editor can address the failing
condition. User resolution honours X-Remote-User-Id (invariant 7); the
Ingress path prefix is applied by the app middleware (invariant 14).
"""

from collections.abc import Awaitable
from typing import Any

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

from app.db import (
    REMOTE_USER_HEADER,
    PlaylistItemNotFound,
    PlaylistKindError,
    PlaylistNotFound,
    add_items,
    create_playlist,
    delete_playlist,
    get_items,
    get_playlist,
    list_playlists,
    move_item,
    remove_item,
    rename_playlist,
    update_rules,
    validate_rules,
)
from app.db.playlists import _validate_name
from app.db.users import resolve_user_id
from app.playlists.rules import rule_fields_catalog

router = APIRouter()


# ------------------------------------------------------------------- models


class ItemPayload(BaseModel):
    provider: str
    provider_item_id: str
    title: str
    artist: str | None = None
    album: str | None = None
    duration: int | None = None
    artwork_url: str | None = None


class PlaylistCreate(BaseModel):
    name: str
    is_smart: bool = False
    rules: dict | None = None
    items: list[ItemPayload] | None = None


class PlaylistPatch(BaseModel):
    name: str | None = None
    rules: dict | None = None


class PlaylistOut(BaseModel):
    id: int
    name: str
    is_smart: bool
    track_count: int
    created_at: str
    updated_at: str


class PlaylistDetailOut(PlaylistOut):
    rules: dict | None = None


class ItemsAdd(BaseModel):
    items: list[ItemPayload]


class ItemMove(BaseModel):
    track_id: int
    position: int


class PlaylistItemOut(BaseModel):
    position: int
    id: int
    provider: str
    provider_item_id: str
    title: str
    artist: str | None = None
    album: str | None = None
    duration: int | None = None
    artwork_url: str | None = None
    play_count: int
    skip_count: int
    rating: int
    date_added: str
    last_played: str | None = None
    last_skipped: str | None = None


# ----------------------------------------------------------------- helpers


def _user(request: Request) -> str:
    return resolve_user_id(request.headers.get(REMOTE_USER_HEADER))


def _db(request: Request):
    return request.app.state.db


def _request_mirror_sync(request: Request) -> None:
    """D5 trigger (U4): fire-and-forget mirror sync after a successful
    mutation. getattr-with-default keeps the hook a total no-op when the
    mirror option is off (app.state carries None) or predates the mirror
    surface entirely — a mutation route can never fail because of the hook
    (request_sync itself never blocks and never raises)."""
    mirror = getattr(request.app.state, "ma_playlist_mirror", None)
    if mirror is not None:
        mirror.request_sync()


def _as_request_validation_error(exc: ValidationError | ValueError) -> RequestValidationError:
    """Shape a playlist-surface validation failure into the standard 422.

    Called only from this router's routes — the conversion must not be an
    app-level handler: base-class (ValidationError/ValueError) handlers
    would rewrite error semantics for every non-playlist route. Grammar
    violations keep pydantic's own entries (the failing node stays in
    `input`, which is how the intent-4 rule editor addresses the condition;
    `ctx` is dropped — it embeds a non-serializable ValueError — and `url`
    is the pydantic-docs link, not a link into this app). Repository
    ValueErrors collapse to a single body entry.
    """
    if isinstance(exc, ValidationError):
        errors = exc.errors(include_url=False, include_input=True, include_context=False)
    else:
        errors = [{"loc": ("body",), "msg": str(exc), "type": "value_error"}]
    return RequestValidationError(errors)


async def _validated(coro: Awaitable[Any]) -> Any:
    """Await a repository call, converting its validation failures to the
    standard 422. `PlaylistKindError` (a ValueError subclass) is re-raised
    untouched: its registered 400 handler owns it."""
    try:
        return await coro
    except PlaylistKindError:
        raise
    except (ValidationError, ValueError) as exc:
        raise _as_request_validation_error(exc) from exc


def _detail(meta: dict) -> PlaylistDetailOut:
    # The repository hands back parsed SmartRules; the API shape is a dict.
    meta = dict(meta)
    if meta.get("rules") is not None:
        meta["rules"] = meta["rules"].model_dump()
    return PlaylistDetailOut(**meta)


# -------------------------------------------------------------------- CRUD


@router.get("/playlists", response_model=list[PlaylistOut])
async def list_playlists_route(request: Request) -> list[dict]:
    user = _user(request)
    return [PlaylistOut(**meta) for meta in await list_playlists(_db(request), user)]


@router.post("/playlists", response_model=PlaylistOut, status_code=201)
async def create_playlist_route(request: Request, body: PlaylistCreate) -> PlaylistOut:
    """Create either kind; initial items (static) run the (a) trigger."""
    user = _user(request)
    meta = await _validated(
        create_playlist(
            _db(request),
            user,
            body.name,
            is_smart=body.is_smart,
            rules=body.rules,
            items=[item.model_dump() for item in body.items] if body.items is not None else None,
        )
    )
    _request_mirror_sync(request)  # D5 trigger (U4): created
    return PlaylistOut(**meta)


@router.get("/playlists/rule-fields")
async def rule_fields_route() -> dict:
    """The rule-field catalog for the intent-4 rule editor (unit-01, verbatim).

    Registered before /playlists/{playlist_id} so it is not shadowed by the
    path parameter.
    """
    return rule_fields_catalog()


# `response_model_exclude_unset` (D7: `rules` is smart-only): `_detail`
# leaves `rules` unset for static playlists, so the key is omitted from the
# response instead of serializing as `null`. The base fields are always
# set by the repository meta, so nothing else can be excluded.
_DETAIL_KWARGS = {"response_model": PlaylistDetailOut, "response_model_exclude_unset": True}


@router.get("/playlists/{playlist_id}", **_DETAIL_KWARGS)
async def get_playlist_route(request: Request, playlist_id: int) -> PlaylistDetailOut:
    meta = await get_playlist(_db(request), _user(request), playlist_id)
    if meta is None:
        raise PlaylistNotFound(f"playlist {playlist_id} not found")
    return _detail(meta)


@router.patch("/playlists/{playlist_id}", **_DETAIL_KWARGS)
async def patch_playlist_route(
    request: Request, playlist_id: int, body: PlaylistPatch
) -> PlaylistDetailOut:
    """Rename (both kinds) and/or rule update (smart only); D7."""
    if body.name is None and body.rules is None:
        raise RequestValidationError(
            [{"loc": ("body",), "msg": "provide name and/or rules", "type": "value_error"}]
        )
    meta = await get_playlist(_db(request), _user(request), playlist_id)
    if meta is None:
        raise PlaylistNotFound(f"playlist {playlist_id} not found")
    # Both operands are validated before the first write: an invalid name
    # must not 422 after a rules update has already committed in the same
    # request (review F2).
    try:
        if body.rules is not None:
            validate_rules(body.rules)  # grammar 422 before the kind/ownership path
        if body.name is not None:
            _validate_name(body.name)
        if body.rules is not None:
            meta = await update_rules(_db(request), _user(request), playlist_id, body.rules)
        if body.name is not None:
            meta = await rename_playlist(_db(request), _user(request), playlist_id, body.name)
    except PlaylistKindError:
        raise
    except (ValidationError, ValueError) as exc:
        raise _as_request_validation_error(exc) from exc
    _request_mirror_sync(request)  # D5 trigger (U4): renamed and/or rules
    return _detail(meta)


@router.delete("/playlists/{playlist_id}", status_code=204)
async def delete_playlist_route(request: Request, playlist_id: int) -> None:
    deleted = await delete_playlist(_db(request), _user(request), playlist_id)
    if not deleted:
        raise PlaylistNotFound(f"playlist {playlist_id} not found")
    _request_mirror_sync(request)  # D5 trigger (U4): deleted (stray removed)
    return None


# ------------------------------------------------------------------- items


async def _owned_playlist(request: Request, playlist_id: int) -> dict:
    meta = await get_playlist(_db(request), _user(request), playlist_id)
    if meta is None:
        raise PlaylistNotFound(f"playlist {playlist_id} not found")
    return meta


@router.get("/playlists/{playlist_id}/items", response_model=list[PlaylistItemOut])
async def get_playlist_items_route(request: Request, playlist_id: int) -> list[dict]:
    meta = await _owned_playlist(request, playlist_id)
    return await get_items(_db(request), _user(request), meta)


@router.post("/playlists/{playlist_id}/items", response_model=list[PlaylistItemOut])
async def add_playlist_items_route(
    request: Request, playlist_id: int, body: ItemsAdd
) -> list[dict]:
    """Trigger (a): the payload names tracks; unindexed ones are indexed in
    the same all-or-nothing batch as the membership."""
    meta = await _owned_playlist(request, playlist_id)
    items = [item.model_dump() for item in body.items]
    result = await _validated(add_items(_db(request), _user(request), meta["id"], items))
    _request_mirror_sync(request)  # D5 trigger (U4): items added
    return result


@router.delete("/playlists/{playlist_id}/items/{track_id}", status_code=204)
async def remove_playlist_item_route(request: Request, playlist_id: int, track_id: int) -> None:
    meta = await _owned_playlist(request, playlist_id)
    await remove_item(_db(request), _user(request), meta["id"], track_id)
    _request_mirror_sync(request)  # D5 trigger (U4): item removed
    return None


@router.patch("/playlists/{playlist_id}/items", response_model=list[PlaylistItemOut])
async def move_playlist_item_route(
    request: Request, playlist_id: int, body: ItemMove
) -> list[dict]:
    meta = await _owned_playlist(request, playlist_id)
    result = await _validated(
        move_item(_db(request), _user(request), meta["id"], body.track_id, body.position)
    )
    _request_mirror_sync(request)  # D5 trigger (U4): order changed
    return result


# --------------------------------------------------------- error handlers


def register_playlist_error_handlers(application) -> None:
    """The D7 structured error model for the playlist domain exceptions.

    Only the specific domain classes are registered (the providers.py
    pattern). No base-class handlers: an app-level ValidationError/ValueError
    handler would serve every route (Starlette dispatches by MRO) and rewrite
    non-playlist semantics — e.g. a pydantic ValidationError raised inside
    the telemetry route would answer 422 where a 500 is documented. The
    playlist surface's 422s are raised locally in its routes as
    RequestValidationError (see `_as_request_validation_error`), which
    FastAPI's own built-in handler serves with the standard 422 shape.
    """

    @application.exception_handler(PlaylistNotFound)
    async def playlist_not_found(request: Request, exc: PlaylistNotFound) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"error": {"type": "playlist_not_found", "detail": str(exc)}},
        )

    @application.exception_handler(PlaylistItemNotFound)
    async def playlist_item_not_found(request: Request, exc: PlaylistItemNotFound) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"error": {"type": "playlist_item_not_found", "detail": str(exc)}},
        )

    _kind_details = {
        "smart_playlist_readonly": "smart playlists are read-only",
        "static_playlist_no_rules": "static playlists carry no rules",
    }

    @application.exception_handler(PlaylistKindError)
    async def playlist_kind_error(request: Request, exc: PlaylistKindError) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "type": exc.error_type,
                    "detail": _kind_details.get(exc.error_type, str(exc)),
                }
            },
        )
