"""SQLite data layer: WAL connection, idempotent schema, repository helpers."""

from .database import BUSY_TIMEOUT_MS, Database, now_utc, resolve_db_path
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
    "REMOTE_USER_HEADER",
    "SCHEMA_VERSION",
    "TRACK_FIELDS",
    "get_or_insert_track",
    "get_user_rating",
    "list_tracks",
    "now_utc",
    "resolve_db_path",
    "resolve_user_id",
    "set_user_rating",
    "update_playback_stats",
]
