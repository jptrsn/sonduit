---
status: completed
workflow: tdd
depends_on: [unit-01-ha-app-scaffold]
discipline: backend
---

# Unit 02: SQLite Layer (WAL, Schema, Repositories)

The durable state layer: async aiosqlite connection with WAL pragmas,
idempotent schema creation matching spec §4 extended by §6 decisions, and
repository helpers for the lazy-indexing contract later intents build on.

## Scope

- `backend/app/db/` module:
  - Connection manager (aiosqlite): on open, `PRAGMA journal_mode=WAL`,
    `PRAGMA foreign_keys=ON`, sane busy_timeout; single writer connection or
    queue for writes.
  - `migrate()` (idempotent `CREATE TABLE IF NOT EXISTS` / index DDL) run at
    startup; schema version table for future migrations.
  - Tables: `tracks` (with `mb_track_id`, `mb_album_id`, `mb_artist_id`),
    `playlists` (with `user_id`), `playlist_items`, `user_ratings`,
    `schema_version`. Indexes per spec §4 plus `idx_user_ratings_user` and
    covering index for playlist queries.
- Repository functions (pure SQL, tested):
  - `get_or_insert_track(provider, provider_item_id, fields) -> (row, created)`
    — the lazy-insertion primitive; stamps `date_added = now(UTC)` only on
    creation.
  - `set_user_rating(track_id, user_id, rating)` (0–100, upsert).
  - `update_playback_stats(track_id, played|skipped)` (counters + timestamps).
  - Track list query with search (title/artist/album ILIKE), pagination, and
    user-filtered rating join.
- User resolution helper: `X-Remote-User-Id` header → stable user_id, default
  user for missing header.

## Completion Criteria

- [ ] `PRAGMA journal_mode` returns `wal` on the opened database (asserted in test).
- [ ] Running `migrate()` twice in a row is a no-op (idempotency test).
- [ ] All tables and indexes from spec §4 + §6 exist after migration (introspection test).
- [ ] `get_or_insert_track` inserts once for a new `(provider, provider_item_id)`
      with UTC `date_added`, and returns the existing row on repeat (test asserts
      no duplicate + `date_added` unchanged).
- [ ] Rating upsert persists 0–100 per (track, user); out-of-range rejected.
- [ ] Playback stats update increments counters and sets `last_played`/`last_skipped`.
- [ ] Track list search returns matches across title/artist/album with pagination.
- [ ] `GET /api/health` now reports `db: "ok"`.
- [ ] Quality gates pass: pytest, ruff check, ruff format.
