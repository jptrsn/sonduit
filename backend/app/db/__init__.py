"""SQLite data layer: WAL connection, idempotent schema, repository helpers."""

from .database import BUSY_TIMEOUT_MS, Database, now_utc, resolve_db_path
from .playlists import (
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
from .priorities import (
    DURATION_BUCKET_SECONDS,
    find_sibling_tracks,
    list_priority,
    replace_priority,
)
from .repositories import (
    TRACK_FIELDS,
    get_or_insert_track,
    get_track_by_id,
    get_user_rating,
    list_tracks,
    set_user_rating,
    update_playback_stats,
)
from .schema import SCHEMA_VERSION
from .subsonic_credentials import (
    create_api_key_hash,
    get_by_api_key,
    get_by_username,
    upsert_bootstrap,
)
from .users import DEFAULT_USER_ID, REMOTE_USER_HEADER, resolve_user_id

__all__ = [
    "BUSY_TIMEOUT_MS",
    "DURATION_BUCKET_SECONDS",
    "Database",
    "DEFAULT_USER_ID",
    "PlaylistItemNotFound",
    "PlaylistKindError",
    "PlaylistNotFound",
    "REMOTE_USER_HEADER",
    "SCHEMA_VERSION",
    "TRACK_FIELDS",
    "add_items",
    "create_api_key_hash",
    "create_playlist",
    "delete_playlist",
    "find_sibling_tracks",
    "get_by_api_key",
    "get_by_username",
    "get_items",
    "get_or_insert_track",
    "get_playlist",
    "get_track_by_id",
    "get_user_rating",
    "list_playlists",
    "list_priority",
    "list_tracks",
    "move_item",
    "now_utc",
    "remove_item",
    "rename_playlist",
    "replace_priority",
    "resolve_db_path",
    "resolve_user_id",
    "set_user_rating",
    "update_playback_stats",
    "update_rules",
    "upsert_bootstrap",
    "validate_rules",
]
