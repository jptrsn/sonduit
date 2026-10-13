"""Schema DDL: spec section 4 extended by the section 6 decisions.

- tracks gain the optional MusicBrainz anchor columns (section 6.2).
- playlists gain user_id; per-user ratings live in user_ratings, not on
  tracks (section 6.1 / invariant 6).
- provider_config stores the per-install provider scope (unit 04, US-01).
- schema_version records which schema version a file has been migrated to.

Every statement is idempotent (IF NOT EXISTS); migrate() may run on every
startup.
"""

SCHEMA_VERSION = 2

STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS tracks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        provider TEXT NOT NULL,
        provider_item_id TEXT NOT NULL,
        title TEXT NOT NULL,
        artist TEXT,
        album TEXT,
        duration INTEGER,
        artwork_url TEXT,
        rating INTEGER DEFAULT 0,
        play_count INTEGER DEFAULT 0,
        skip_count INTEGER DEFAULT 0,
        date_added DATETIME NOT NULL,
        last_played DATETIME,
        last_skipped DATETIME,
        mb_track_id TEXT,
        mb_album_id TEXT,
        mb_artist_id TEXT,
        CONSTRAINT uq_provider_track UNIQUE (provider, provider_item_id)
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_tracks_provider_item "
    "ON tracks(provider, provider_item_id)",
    "CREATE INDEX IF NOT EXISTS idx_smart_playlist_filter "
    "ON tracks(rating, play_count, last_played, date_added)",
    """
    CREATE TABLE IF NOT EXISTS user_ratings (
        track_id INTEGER NOT NULL,
        user_id TEXT NOT NULL,
        rating INTEGER NOT NULL CHECK (rating >= 0 AND rating <= 100),
        PRIMARY KEY (track_id, user_id),
        FOREIGN KEY (track_id) REFERENCES tracks(id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_user_ratings_user ON user_ratings(user_id)",
    """
    CREATE TABLE IF NOT EXISTS playlists (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        name TEXT NOT NULL,
        is_smart BOOLEAN DEFAULT 0,
        rules_json TEXT,
        created_at DATETIME NOT NULL,
        updated_at DATETIME NOT NULL
    )
    """,
    # Covering index for per-user playlist queries
    # (SELECT id, ... WHERE user_id = ? [AND is_smart = ?] ORDER BY name).
    "CREATE INDEX IF NOT EXISTS idx_playlists_user ON playlists(user_id, is_smart, name)",
    """
    CREATE TABLE IF NOT EXISTS playlist_items (
        playlist_id INTEGER NOT NULL,
        track_id INTEGER NOT NULL,
        position INTEGER NOT NULL,
        PRIMARY KEY (playlist_id, track_id),
        FOREIGN KEY (playlist_id) REFERENCES playlists(id) ON DELETE CASCADE,
        FOREIGN KEY (track_id) REFERENCES tracks(id) ON DELETE CASCADE
    )
    """,
    # Unit 04 (US-01): which MA music providers sonduit pulls from.
    # One row per tracked (active) provider; user enable/disable choice.
    # updated_at is UTC ISO-8601 TEXT stamped by app.db.now_utc() (invariant 16).
    """
    CREATE TABLE IF NOT EXISTS provider_config (
        provider_id TEXT PRIMARY KEY,
        enabled INTEGER NOT NULL DEFAULT 1,
        updated_at DATETIME NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS schema_version (
        version INTEGER PRIMARY KEY,
        applied_at DATETIME NOT NULL
    )
    """,
)
