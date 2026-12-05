"""Schema DDL: spec section 4 extended by the section 6 decisions.

- tracks gain the optional MusicBrainz anchor columns (section 6.2).
- playlists gain user_id; per-user ratings live in user_ratings, not on
  tracks (section 6.1 / invariant 6).
- provider_config stores the per-install provider scope (unit 04, US-01).
- user_provider_priority stores per-user provider preference order
  (playback-plan unit 03, intent D4); its one consumer is the un-indexed
  single-track re-rank.
- subsonic_credentials stores the single Subsonic bootstrap credential row
  (subsonic-api unit 01, D2); it arrives through MIGRATIONS, not the base
  STATEMENTS (R7), so base-only files keep their shape until migrate()
  applies the version-4 tuple.
- user_ratings.starred_at (subsonic-api unit 03, D6) likewise arrives
  through MIGRATIONS (version 5) as a _GuardedColumn ALTER, never in the
  base STATEMENTS: base-only files keep their pre-v5 shape until
  migrate() applies the tuple.
- file_sync_meta (local-file-sync unit 04, D4) likewise arrives through
  MIGRATIONS (version 6), never in the base STATEMENTS: the manifest's
  disk stat/hash cache, keyed by track with a tracks(id) FK that cascades
  so a cached digest can never outlive the row it describes.
- sync_scrobble_events (local-file-sync unit 06, D6) likewise arrives through
  MIGRATIONS (version 7), never in the base STATEMENTS: the reconnect
  scrobble batch's applied-once record, keyed (user_id, event_id) so the
  client-generated event_id is the idempotency key PER USER.
- playback_history (multi-user-ui-stats unit 01, D1) likewise arrives through
  MIGRATIONS (version 8), never in the base STATEMENTS: the spec §6.1 per-user
  event history — the deferred half of the multi-user model, and user-scoped
  state, so it is a table of its own and NOT columns on tracks (invariant 6).
- ma_credentials (app-distribution unit 05, D3) likewise arrives through
  MIGRATIONS (version 9), never in the base STATEMENTS: the single row holding
  the MA sign-in credential (the stored token that MA_ACCESS_TOKEN overrides).
- schema_version records which schema version a file has been migrated to.

Every statement is idempotent (IF NOT EXISTS, or PRAGMA-guarded for the
ALTER); migrate() may run on every startup.
"""

from dataclasses import dataclass

SCHEMA_VERSION = 9


@dataclass(frozen=True)
class _GuardedColumn:
    """A guarded ``ALTER TABLE ... ADD COLUMN`` inside a MIGRATIONS tuple.

    Plain ``str`` statements replay every migration as before; the runner
    (database.migrate()) checks ``PRAGMA table_info(<table>)`` for
    ``<column>`` before executing ``sql`` and skips it when the column is
    already there — the spec-mandated belt-and-braces idempotence for the
    one statement shape where replay is otherwise an OperationalError.
    """

    table: str
    column: str
    sql: str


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
    # Playback-plan unit 03 (D4): per-user provider preference order.
    # Lower priority number = preferred; ties broken by provider_id asc.
    # updated_at is UTC ISO-8601 TEXT stamped by app.db.now_utc() (invariant 16).
    """
    CREATE TABLE IF NOT EXISTS user_provider_priority (
        user_id TEXT NOT NULL,
        provider_id TEXT NOT NULL,
        priority INTEGER NOT NULL CHECK (priority >= 0),
        updated_at DATETIME NOT NULL,
        PRIMARY KEY (user_id, provider_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_user_provider_priority_user "
    "ON user_provider_priority(user_id, priority)",
    """
    CREATE TABLE IF NOT EXISTS schema_version (
        version INTEGER PRIMARY KEY,
        applied_at DATETIME NOT NULL
    )
    """,
)

# Versioned migrations (R7): (version, statements) tuples that Database.
# migrate() applies once each, iff that version's schema_version row is
# absent — unlike the base STATEMENTS, which run every start. Deliberately
# NOT in STATEMENTS: a pre-MIGRATIONS check (test_db_migrate) pins that base
# STATEMENTS alone never create the v4 table, and never carry v5's column.
# Statements are plain SQL strings or _GuardedColumn ALTERs (PRAGMA-guarded
# by the runner). The whole tuple — DDL and version-row INSERT — applies in
# ONE transaction (invariant 17).
MIGRATIONS: tuple[tuple[int, tuple[str | _GuardedColumn, ...]], ...] = (
    # Subsonic credential bootstrap row (subsonic-api unit 01, D2): one row,
    # keyed by the UNIQUE username; password_secret is recoverable by design
    # (fact 2), api_key_hash stores sha256 hexdigests at rest (A1).
    # created_at/updated_at are stamped by app.db.now_utc() (invariant 16).
    (
        4,
        (
            """
            CREATE TABLE IF NOT EXISTS subsonic_credentials (
                user_id TEXT NOT NULL,
                username TEXT NOT NULL UNIQUE,
                password_secret TEXT NOT NULL,
                api_key_hash TEXT NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            )
            """,
        ),
    ),
    # Star annotations (subsonic-api unit 03, D6): per-user starred_at on
    # the existing (track, user) rating row; stamped by app.db.now_utc()
    # (invariant 16). Guarded so a file that somehow already has the column
    # upgrades cleanly instead of dying on duplicate-column.
    (
        5,
        (
            _GuardedColumn(
                table="user_ratings",
                column="starred_at",
                sql="ALTER TABLE user_ratings ADD COLUMN starred_at DATETIME",
            ),
        ),
    ),
    # File meta cache (local-file-sync unit 04, D4): the disk-side identity of
    # one track's mapped file — st_size/st_mtime and the sha256 computed over
    # the media map — so a repeat manifest re-serves the digest instead of
    # re-reading the file. ``sha256`` is NULL until it has been computed
    # (lazily, per item a manifest actually showed). track_id is the PRIMARY
    # KEY and an FK with ON DELETE CASCADE: a track row is per
    # (provider, provider_item_id) (invariant 4), so the cached identity has
    # exactly one owner and a deleted track must never leave a stale digest
    # behind for a future row to inherit. updated_at is stamped by
    # app.db.now_utc() (invariant 16).
    (
        6,
        (
            """
            CREATE TABLE IF NOT EXISTS file_sync_meta (
                track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
                path TEXT NOT NULL,
                size INTEGER NOT NULL,
                mtime INTEGER NOT NULL,
                sha256 TEXT,
                updated_at DATETIME NOT NULL
            )
            """,
        ),
    ),
    # Reconnect scrobble batch (local-file-sync unit 06, D6): the applied-once
    # record for POST /api/sync/scrobbles. The client-generated ``event_id`` is
    # the idempotency key, and the PRIMARY KEY is (user_id, event_id) —
    # PER USER, so the same event_id under a second credential applies
    # independently. No FK onto tracks: a rejected item leaves no row here and
    # a track delete must not resurrect an applied event for a replay.
    # applied_at is stamped by app.db.now_utc() (invariant 16).
    (
        7,
        (
            """
            CREATE TABLE IF NOT EXISTS sync_scrobble_events (
                event_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                track_id INTEGER NOT NULL,
                applied_at DATETIME NOT NULL,
                PRIMARY KEY (user_id, event_id)
            )
            """,
        ),
    ),
    # Per-user playback history (multi-user-ui-stats unit 01, D1 — intent 9's
    # verbatim DDL): the spec §6.1 event history the multi-user model deferred.
    # ``user_id`` stores the HA user id AS-IS with honest NULL when HA names no
    # user (fact 2 — folding NULL into DEFAULT_USER_ID would silently credit one
    # person's stats with the cat's automations, and inventing a user is the
    # failure mode fact 2 forbids). ``kind``/``source`` are CHECK-ed to the two
    # and three writers, so a bad writer fails loudly at the DB rather than
    # writing a row no consumer can read. The FK cascades so a history row can
    # never outlive (or be inherited by a future owner of) its track, the way
    # file_sync_meta's does. occurred_at is stamped by app.db.now_utc()
    # (invariant 16). idx_playback_history_user_time is what makes U3's per-user
    # window reads a range scan; idx_playback_history_track serves the
    # per-track reads (D5's recently-played exclusion).
    (
        8,
        (
            """
            CREATE TABLE IF NOT EXISTS playback_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT,               -- HA user id as-is; NULL when HA has no user
                track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK (kind IN ('play','skip')),
                source TEXT NOT NULL CHECK (source IN ('telemetry','subsonic','sync')),
                occurred_at DATETIME NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_playback_history_user_time"
            " ON playback_history(user_id, occurred_at)",
            "CREATE INDEX IF NOT EXISTS idx_playback_history_track ON playback_history(track_id)",
        ),
    ),
    # The MA sign-in credential (app-distribution unit 05, D3): the ONE row
    # holding the long-lived token sonduit minted for itself via MA
    # ``auth/token/create`` when the user signed in (intent F6). ``id`` is
    # ``INTEGER PRIMARY KEY`` — which in SQLite is the rowid alias, so it can
    # only ever be 1..N — and CHECK-ed to the literal 1: a second insert is
    # rejected by the constraint rather than silently coexisting, which is the
    # single-row semantics the frozen contract asks for (the
    # ``subsonic_credentials`` bootstrap row is single by a UNIQUE username
    # instead; there is no natural key here). ``token`` is a bearer secret:
    # NOT NULL, never returned by any GET, never logged, never in a URL
    # (invariant 18 as amended by D3, D4). ``created_at`` is stamped by
    # app.db.now_utc() (invariant 16) and — unlike subsonic_credentials'
    # updated_at — there is no updated_at: a replacement mints a NEW token and
    # restamps when it was created, so "connected since" stays truthful.
    (
        9,
        (
            """
            CREATE TABLE IF NOT EXISTS ma_credentials (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                token TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
)
