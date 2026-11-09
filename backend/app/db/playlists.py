"""Playlist repositories: per-user CRUD for both kinds (intent 3, D5/D6).

Raw SQL on the single shared connection (invariants 5/17); write paths run
in explicit transactions (invariant 17). Ownership is per-user with no
existence leak: a playlist owned by someone else is indistinguishable from a
missing one (D6). Smart playlists store `rules_json` as canonical JSON —
`json.dumps(model_dump(), sort_keys=True)` — so a no-op re-save is
byte-identical (D1). The module covers the full surface: per-user CRUD for
both kinds (every mutation re-stamps `updated_at`, D6), the static item
operations that implement lazy-insertion trigger (a) through
`get_or_insert_track` (D5), and smart membership evaluation via the unit-01
compiler (D4/D7).
"""

import json
from typing import Any

from app.playlists.rules import SmartRules, compile_count, compile_items, validate_rules

from .database import Database, now_utc
from .repositories import get_or_insert_track

MIN_NAME_LEN = 1
MAX_NAME_LEN = 200

# The (a) trigger's item payload (D5). The `mb_*` fields are deliberately not
# accepted: they arrive with playback-plan/sync paths, not from the UI row.
ADD_ITEM_KEYS = frozenset(
    {"provider", "provider_item_id", "title", "artist", "album", "duration", "artwork_url"}
)


class PlaylistNotFound(LookupError):
    """Missing or foreign playlist (no existence leak, D6)."""


class PlaylistItemNotFound(LookupError):
    """A non-member track on an item operation (D6)."""


class PlaylistKindError(ValueError):
    """A cross-kind operation; carries the API error type for unit-03's 400s."""

    def __init__(self, error_type: str, message: str | None = None):
        self.error_type = error_type
        super().__init__(message or error_type)


def _validate_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a non-empty string")
    stripped = name.strip()
    if not MIN_NAME_LEN <= len(stripped) <= MAX_NAME_LEN:
        raise ValueError(f"name must be {MIN_NAME_LEN}-{MAX_NAME_LEN} characters")
    return stripped


async def _get_row(db: Database, user_id: str, playlist_id: int) -> dict | None:
    rows = await db.query(
        "SELECT id, user_id, name, is_smart, rules_json, created_at, updated_at"
        " FROM playlists WHERE id = ? AND user_id = ?",
        (playlist_id, user_id),
    )
    return rows[0] if rows else None


def _meta(row: dict) -> dict:
    """Row -> public meta; smart playlists carry the parsed rules object (D1/D6)."""
    meta: dict = {
        "id": row["id"],
        "user_id": row["user_id"],
        "name": row["name"],
        "is_smart": bool(row["is_smart"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if row["is_smart"]:
        meta["rules"] = validate_rules(json.loads(row["rules_json"]))
    return meta


async def _track_count(
    db: Database, user_id: str, row: dict, rules: SmartRules | None = None
) -> int:
    """Static = membership rows; smart = the unit-01 compiler's count (D7).

    `rules` (already parsed by `_meta`) is reused so a smart row's
    `rules_json` is parsed and validated exactly once per read.
    """
    if row["is_smart"]:
        if rules is None:
            rules = validate_rules(json.loads(row["rules_json"]))
        sql, params = compile_count(rules, user_id)
        return int(await db.scalar(sql, params) or 0)
    return int(
        await db.scalar("SELECT COUNT(*) FROM playlist_items WHERE playlist_id = ?", (row["id"],))
        or 0
    )


async def _meta_with_count(db: Database, user_id: str, playlist_id: int) -> dict:
    row = await _get_row(db, user_id, playlist_id)
    if row is None:
        raise PlaylistNotFound(f"playlist {playlist_id} not found")
    meta = _meta(row)
    meta["track_count"] = await _track_count(db, user_id, row, rules=meta.get("rules"))
    return meta


def _validate_item_payload(item: Any) -> None:
    if not isinstance(item, dict):
        raise ValueError("items must be dicts")
    if not isinstance(item.get("provider"), str) or not item["provider"].strip():
        raise ValueError("item provider must be a non-empty string")
    if not isinstance(item.get("provider_item_id"), str) or not item["provider_item_id"].strip():
        raise ValueError("item provider_item_id must be a non-empty string")
    if not isinstance(item.get("title"), str) or not item["title"].strip():
        raise ValueError("item title is required")
    unknown = set(item) - ADD_ITEM_KEYS
    if unknown:
        raise ValueError(f"unknown item fields: {sorted(unknown)}")


async def _insert_items(db: Database, playlist_id: int, items: list[dict]) -> None:
    """The trigger-(a) core (D5): payload -> get_or_insert_track -> membership.

    The caller holds the write transaction. Payloads are all validated before
    any DB write; duplicate refs within the request are deduplicated (first
    occurrence wins); re-adding an existing member is a no-op (idempotent on
    the (playlist_id, track_id) PK); new members append at dense positions
    after the current max.
    """
    for item in items:
        _validate_item_payload(item)

    next_position = int(
        await db.scalar(
            "SELECT COALESCE(MAX(position) + 1, 0) FROM playlist_items WHERE playlist_id = ?",
            (playlist_id,),
        )
        or 0
    )
    seen: set[tuple[str, str]] = set()
    for item in items:
        provider, provider_item_id = item["provider"], item["provider_item_id"]
        key = (provider, provider_item_id)
        if key in seen:
            continue
        seen.add(key)
        # The (a) payload keys onto the lazy-insertion field set (D5).
        fields = {k: v for k, v in item.items() if k not in ("provider", "provider_item_id")}
        track, _ = await get_or_insert_track(db, provider, provider_item_id, fields)
        existing = await db.scalar(
            "SELECT 1 FROM playlist_items WHERE playlist_id = ? AND track_id = ?",
            (playlist_id, track["id"]),
        )
        if existing is None:
            await db.execute(
                "INSERT INTO playlist_items (playlist_id, track_id, position) VALUES (?, ?, ?)",
                (playlist_id, track["id"], next_position),
            )
            next_position += 1


async def create_playlist(
    db: Database,
    user_id: str,
    name: str,
    *,
    is_smart: bool = False,
    rules: dict | None = None,
    items: list[dict] | None = None,
) -> dict:
    """Create a playlist for the owner; static or smart (D5/D6).

    `rules` for smart, `items` for static (context-menu instant-create: one
    call creates the playlist and fires the (a) trigger for each item).
    Invalid input is rejected before any row is written.
    """
    clean_name = _validate_name(name)
    smart = bool(is_smart)
    if smart:
        if rules is None:
            raise ValueError("a smart playlist requires rules")
        smart_rules = validate_rules(rules)
    else:
        if rules is not None:
            raise PlaylistKindError("static_playlist_no_rules")
        smart_rules = None
    if items is not None and smart:
        raise PlaylistKindError("smart_playlist_readonly")

    rules_json = (
        json.dumps(smart_rules.model_dump(), sort_keys=True) if smart_rules is not None else None
    )
    stamp = now_utc()
    async with db.transaction():
        await db.execute(
            "INSERT INTO playlists (user_id, name, is_smart, rules_json, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, clean_name, int(smart), rules_json, stamp, stamp),
        )
        playlist_id = int(await db.scalar("SELECT last_insert_rowid()"))
        if items:
            await _insert_items(db, playlist_id, items)
    return await _meta_with_count(db, user_id, playlist_id)


async def list_playlists(db: Database, user_id: str) -> list[dict]:
    """The owner's playlists, `ORDER BY name`, each with its track_count (D7)."""
    rows = await db.query(
        "SELECT id, user_id, name, is_smart, rules_json, created_at, updated_at"
        " FROM playlists WHERE user_id = ? ORDER BY name",
        (user_id,),
    )
    out: list[dict] = []
    for row in rows:
        meta = _meta(row)
        meta["track_count"] = await _track_count(db, user_id, row, rules=meta.get("rules"))
        out.append(meta)
    return out


async def get_playlist(db: Database, user_id: str, playlist_id: int) -> dict | None:
    """Owner's playlist meta (smart carries parsed rules); None for missing/foreign."""
    row = await _get_row(db, user_id, playlist_id)
    if row is None:
        return None
    meta = _meta(row)
    meta["track_count"] = await _track_count(db, user_id, row, rules=meta.get("rules"))
    return meta


async def rename_playlist(db: Database, user_id: str, playlist_id: int, name: str) -> dict:
    """Rename (validated, re-stamps `updated_at`, `created_at` untouched)."""
    clean_name = _validate_name(name)
    if await _get_row(db, user_id, playlist_id) is None:
        raise PlaylistNotFound(f"playlist {playlist_id} not found")
    async with db.transaction():
        await db.execute(
            "UPDATE playlists SET name = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (clean_name, now_utc(), playlist_id, user_id),
        )
    return await _meta_with_count(db, user_id, playlist_id)


async def update_rules(db: Database, user_id: str, playlist_id: int, rules: dict) -> dict:
    """Replace a smart playlist's rules (validated, re-stamps `updated_at`)."""
    row = await _get_row(db, user_id, playlist_id)
    if row is None:
        raise PlaylistNotFound(f"playlist {playlist_id} not found")
    if not row["is_smart"]:
        raise PlaylistKindError("static_playlist_no_rules")
    smart_rules = validate_rules(rules)
    rules_json = json.dumps(smart_rules.model_dump(), sort_keys=True)
    async with db.transaction():
        await db.execute(
            "UPDATE playlists SET rules_json = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (rules_json, now_utc(), playlist_id, user_id),
        )
    return await _meta_with_count(db, user_id, playlist_id)


async def delete_playlist(db: Database, user_id: str, playlist_id: int) -> bool:
    """Delete the owner's playlist; memberships cascade, `tracks` survive (D5)."""
    async with db.transaction():
        cursor = await db.execute(
            "DELETE FROM playlists WHERE id = ? AND user_id = ?",
            (playlist_id, user_id),
        )
        return cursor.rowcount > 0


_ITEM_SELECT = (
    "SELECT pi.position, t.id, t.provider, t.provider_item_id, t.title, t.artist,"
    " t.album, t.duration, t.artwork_url, t.play_count, t.skip_count,"
    " COALESCE(ur.rating, 0) AS rating, t.date_added, t.last_played, t.last_skipped"
    " FROM playlist_items AS pi"
    " JOIN tracks AS t ON t.id = pi.track_id"
    " LEFT JOIN user_ratings AS ur ON ur.track_id = t.id AND ur.user_id = :owner"
    " WHERE pi.playlist_id = :playlist_id"
    " ORDER BY pi.position"
)


async def _require_owned(db: Database, user_id: str, playlist_id: int) -> dict:
    row = await _get_row(db, user_id, playlist_id)
    if row is None:
        raise PlaylistNotFound(f"playlist {playlist_id} not found")
    return row


async def _require_static(db: Database, user_id: str, playlist_id: int) -> dict:
    row = await _require_owned(db, user_id, playlist_id)
    if row["is_smart"]:
        raise PlaylistKindError("smart_playlist_readonly")
    return row


async def _static_items(db: Database, user_id: str, playlist_id: int) -> list[dict]:
    return await db.query(_ITEM_SELECT, {"owner": user_id, "playlist_id": playlist_id})


# The shared D7 item shape (the compiler's row set minus the `mb_*` anchor
# columns, which are not part of the API shape).
_ITEM_KEYS = (
    "id",
    "provider",
    "provider_item_id",
    "title",
    "artist",
    "album",
    "duration",
    "artwork_url",
    "play_count",
    "skip_count",
    "rating",
    "date_added",
    "last_played",
    "last_skipped",
)


async def get_items(db: Database, user_id: str, playlist: dict) -> list[dict]:
    """A playlist's items in the shared D7 shape (0-based `position`).

    `playlist` is the owner-fetched meta (`get_playlist` / `create_playlist`);
    smart playlists carry the parsed `rules`. Static: the stored membership in
    `position` order, joined to `tracks` and the owner's rating (COALESCE → 0
    when unrated). Smart: the unit-01 compiler's result (D4) — the
    membership is a computed view, never stored (D5).
    """
    if playlist["is_smart"]:
        sql, params = compile_items(playlist["rules"], user_id)
        rows = await db.query(sql, params)
        return [
            {"position": position, **{key: row[key] for key in _ITEM_KEYS}}
            for position, row in enumerate(rows)
        ]
    return await _static_items(db, user_id, playlist["id"])


async def add_items(db: Database, user_id: str, playlist_id: int, items: list[dict]) -> list[dict]:
    """The lazy-insertion trigger (a) (D5): static only, all-or-nothing.

    Each item payload goes through `get_or_insert_track` (invariant 2's single
    write path, `date_added` stamped exactly once) and then a membership
    insert. Duplicate refs within the request deduplicate (first wins);
    re-adding an existing member is a no-op. The whole batch runs in one
    `db.transaction()`, so a DB-level failure rolls back every item including
    the track rows it indexed. Returns the updated membership.
    """
    await _require_static(db, user_id, playlist_id)
    async with db.transaction():
        await _insert_items(db, playlist_id, items)
        await db.execute(
            "UPDATE playlists SET updated_at = ? WHERE id = ? AND user_id = ?",
            (now_utc(), playlist_id, user_id),
        )
    return await _static_items(db, user_id, playlist_id)


async def remove_item(db: Database, user_id: str, playlist_id: int, track_id: int) -> None:
    """Remove a member (static only); positions renumber dense. Non-member ->
    `PlaylistItemNotFound` (D6)."""
    await _require_static(db, user_id, playlist_id)
    async with db.transaction():
        cursor = await db.execute(
            "DELETE FROM playlist_items WHERE playlist_id = ? AND track_id = ?",
            (playlist_id, track_id),
        )
        if cursor.rowcount == 0:
            raise PlaylistItemNotFound(f"track {track_id} is not in playlist {playlist_id}")
        await _renumber(db, playlist_id)
        await db.execute(
            "UPDATE playlists SET updated_at = ? WHERE id = ? AND user_id = ?",
            (now_utc(), playlist_id, user_id),
        )


async def move_item(
    db: Database, user_id: str, playlist_id: int, track_id: int, position: int
) -> list[dict]:
    """Move a member to a 0-based `position` (clamped into 0..n−1) and
    renumber dense (FR-1.4/D6). Non-member -> `PlaylistItemNotFound`."""
    if isinstance(position, bool) or not isinstance(position, int):
        raise ValueError("position must be an int")
    await _require_static(db, user_id, playlist_id)
    async with db.transaction():
        rows = await db.query(
            "SELECT track_id, position FROM playlist_items WHERE playlist_id = ? ORDER BY position",
            (playlist_id,),
        )
        order = [row["track_id"] for row in rows]
        if track_id not in order:
            raise PlaylistItemNotFound(f"track {track_id} is not in playlist {playlist_id}")
        # `track_id in order` above implies len(order) >= 1, so the clamp's
        # upper bound needs no empty-list guard.
        target = min(max(position, 0), len(order) - 1)
        order.remove(track_id)
        order.insert(target, track_id)
        await _renumber_to(db, playlist_id, order)
        await db.execute(
            "UPDATE playlists SET updated_at = ? WHERE id = ? AND user_id = ?",
            (now_utc(), playlist_id, user_id),
        )
    return await _static_items(db, user_id, playlist_id)


async def _renumber(db: Database, playlist_id: int) -> None:
    """Renumber a playlist's members dense 0..n−1 in the current order."""
    rows = await db.query(
        "SELECT track_id FROM playlist_items WHERE playlist_id = ? ORDER BY position",
        (playlist_id,),
    )
    await _renumber_to(db, playlist_id, [row["track_id"] for row in rows])


async def _renumber_to(db: Database, playlist_id: int, order: list[int]) -> None:
    for new_position, track_id in enumerate(order):
        await db.execute(
            "UPDATE playlist_items SET position = ? WHERE playlist_id = ? AND track_id = ?",
            (new_position, playlist_id, track_id),
        )


async def list_all_user_ids(db: Database) -> list[str]:
    """Every user id owning at least one playlist, ascending (unit-04 spec:
    ``SELECT DISTINCT user_id FROM playlists``).

    The playlist mirror's cross-user enumeration (``MirrorCoordinator``
    walks ``list_playlists``/``get_items`` per id); read-only (invariant 2).
    """
    rows = await db.query("SELECT DISTINCT user_id FROM playlists ORDER BY user_id")
    return [row["user_id"] for row in rows]
