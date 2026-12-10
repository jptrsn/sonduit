---
status: completed
workflow: default
depends_on: [unit-03-sync-manifest]
discipline: backend
---

# Unit 04: File Meta — Media-Map Stat, Lazy SHA-256, Size Budget

Intent D4 (human fork) is normative: `size`/`sha256` come from the
read-only `map: media` share (fact 5), hashed **lazily** (only for items a
request asks for), cached in schema-v6 `file_sync_meta`; the manifest's
`mtime` stays the MA `details` token, with `mtime_disk` carried only on
divergence. Invariant 9 survives because the hash read is a server-side
disk read of a file the client will fetch from HA anyway — it never serves
bytes (D4's WHY).

## Frozen contract

- `app/config.yaml` + schema: option `SONDUIT_SYNC_MEDIA_PATH: ""`
  (schema `str`) — the mapped media dir (the add-on also gains
  `map: {type: media, path: /media}` in U6; dev/tests point the option at
  a temp dir). Invariant 20's bridge consumes it; `create_app` reads it
  once at startup.
- `backend/app/db/schema.py`: `MIGRATIONS` gains version 6 —
  ```sql
  CREATE TABLE IF NOT EXISTS file_sync_meta (
      track_id INTEGER PRIMARY KEY,
      path TEXT NOT NULL,
      size INTEGER NOT NULL,
      mtime INTEGER NOT NULL,
      sha256 TEXT,
      updated_at DATETIME NOT NULL
  )
  ```
  (FK to `tracks(id)` ON DELETE CASCADE; `updated_at` = `now_utc()` —
  invariant 16); `SCHEMA_VERSION = 6`; base STATEMENTS untouched (the R7
  pin). `backend/app/db/file_sync.py` (new): `get_meta(db, track_id)`,
  `put_meta(db, track_id, path, size, mtime, sha256)` (one
  `BEGIN IMMEDIATE` transaction — invariant 17).
- `backend/app/sync/file_meta.py` (new):
  ```python
  class FileMetaResult:  # frozen dataclass
      size: int; mtime: int; sha256: str; disk_path: str
  def resolve_disk_path(media_root: str, url: str) -> str | None:
      # '/media/<rest>' -> <media_root>/<rest>; normalized and confined:
      # realpath must stay under realpath(media_root) or None.
  def stat_and_hash(path, cached) -> ...  # sha256 streamed in 64 KiB blocks
  async def file_meta(db, track_id, mapping: FileMapping,
                      media_root: str) -> FileMetaResult | None
      # stat; missing / escapes-the-map / not-a-file -> None (=> manifest
      # reason 'file_missing'). Cache hit when the stored mtime == stat's
      # mtime AND stored sha256 is not None; else hash (re)compute + put.
  ```
- Manifest integration (`manifest.py`): with the option set, eligible items
  gain `size` (int), `sha256` (str, 64 hex), `total_bytes` (Σ over
  `sync: true` items), and `mtime_disk` (int, `int(st_mtime)`, key omitted
  entirely when equal — never null) ONLY when `int(details) != int(st_mtime)`;
  `file_meta` None → `sync: false, reason: "file_missing"`.
  `max_bytes` now valid: deterministic prefix in playlist position order
  over `sync: true` items (`items` gains `selected: bool`, plus
  `selected_bytes`); option empty → `max_bytes` stays the U3 400
  `budget_unsupported`.
- `version` EXTENDS (frozen update, invariant 34 — amended for U4 in the
  same change; the term set is closed at five): the per-member term becomes
  `f"{track_id}|{path_token or '-'}|{mtime or '-'}|{size or '-'}|{sha256 or '-'}"`
  — documented in the spec's version rule (the U3 test's expectation
  updates in lockstep; a changed version after first-ever hashing is
  correct behavior, not churn).

## Scope

`file_meta.py`, `db/file_sync.py`, the schema v6 tuple, `manifest.py`'s
meta/budget arm, `config.yaml` option + schema lines, the conftest env
scrub for `SONDUIT_SYNC_MEDIA_PATH`,
`backend/tests/test_sync_file_meta.py`. NOT in scope: the file redirect
(U5), scrobbles (U6), config.yaml `map:` addition (U6).

## Build steps

1. `test_sync_file_meta.py`: temp-dir media map (symlink + `../` escape
   fixtures); `resolve_disk_path` confinement pins (escape → None).
2. Stat/hash/cache: first manifest over a fresh DB → `sha256` equals
   `hashlib.sha256(file).hexdigest()`, meta row written; second build →
   NO rehash (count hashlib calls via monkeypatch — zero) served from
   `file_sync_meta`; touch the file (mtime moves) → rehash + updated meta
   row + `mtime_disk` divergence carries while the fixture `details` lags;
   file deleted → `sync: false, reason: file_missing`.
3. Budget: `max_bytes` = exact prefix by position (fixture sizes 100/200/
   300, budget 250 → members 1+2… assert the boundary + `selected_bytes`
   exact + `selected` flags); budget 0 → nothing selected; budget > total →
   all selected; option empty + `max_bytes` → 400 `budget_unsupported`
   (U3 pin still green — the same test now passes through the gate).
4. Byte-identity: the manifest build writes ONLY `file_sync_meta` (the U3
   invariant-2 pin, extended list); zero MA calls on the cached-second-
   build path.

## Completion Criteria

- sha256 values are the file digests (pinned against hashlib directly);
  sizes equal `st_size`; `sha256` is 64 lowercase hex.
- Lazy-hash pin: an item appearing in manifest A never hashed unless A
  requested it (two playlists sharing files: second playlist's first
  request is a cache hit, zero hashlib calls).
- Confinement pins: symlink-out, `..`-out, absolute-target-out all →
  `file_missing`, and the hash never ran (hashlib monkeypatch counter).
- `mtime_disk` appears ONLY on divergence (absent when equal — pin both
  arms); the version rule's updated term pinned.
- `file_sync_meta` rows: exact columns, `updated_at` from `now_utc()`,
  FK cascade behavior (deleting… none exists — assert the DDL via
  `PRAGMA foreign_key_list`, second `migrate()` no-op per the
  `test_db_migrate` pattern).
- Full suite green; ruff clean; B2 tripwire green.
