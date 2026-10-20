"""SQLite data layer: WAL connection, idempotent schema, repository helpers."""

from .database import BUSY_TIMEOUT_MS, Database, now_utc, resolve_db_path
from .playlists import (
    PlaylistKindError,
    PlaylistNotFound,
    create_playlist,
    delete_playlist,
    get_playlist,
    list_playlists,
    rename_playlist,
    update_rules,
)
from .repositories import (
    TRACK_FIELDS,
    get_or_insert_track,
    get_user_rating,
    list_tracks,
    set_user_rating,
    update_playback_stats,
)
from .schema import SCHEMA_VERSION
from .users import DEFAULT_USER_ID, REMOTE_USER_HEADER, resolve_user_id

__all__ = [
    "BUSY_TIMEOUT_MS",
    "Database",
    "DEFAULT_USER_ID",
    "PlaylistKindError",
    "PlaylistNotFound",
    "REMOTE_USER_HEADER",
    "SCHEMA_VERSION",
    "TRACK_FIELDS",
    "create_playlist",
    "delete_playlist",
    "get_or_insert_track",
    "get_playlist",
    "get_user_rating",
    "list_playlists",
    "list_tracks",
    "now_utc",
    "rename_playlist",
    "resolve_db_path",
    "resolve_user_id",
    "set_user_rating",
    "update_playback_stats",
    "update_rules",
]
