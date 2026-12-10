---
status: completed
workflow: default
depends_on: [unit-02-sync-auth]
discipline: backend
---

# Unit 03: Sync Manifest — Stateless Versioned Playlist Manifest

Intent D3 is normative: the manifest is the sync contract (§6.4's
"manifest" + "delta sync"), the server is STATELESS (the invariant-30
lesson — a server-side sync-state table storms after restart and is
rejected), and non-eligible members appear `sync: false` + a reason instead
of vanishing.

## Frozen contract

- `GET /api/sync/manifest` (in `app/sync/api.py`): auth via
  `authenticate_sync`; query params `playlist_id` (required, StrictInt ≥ 1
  else 422), `since_version` (optional str), `max_bytes` (optional — U4
  gives it meaning; this unit answers 400 `budget_unsupported` whenever it
  is supplied). Owner-scoped via `request.state.sync_user_id`: foreign →
  404 `playlist_not_found` (the repo's no-existence-leak semantics).
- Response (200):
  ```json
  {"playlist_id": int, "name": str, "is_smart": bool, "updated_at": str,
   "version": str, "changed": [ ...items... ] or null,
   "items": null or [...]}
  ```
  when `since_version == version` → `{"…": …, "changed": null, "items":
   null}` (client keeps its copy). Otherwise `items` carries every member.
  An item:
  ```json
  {"track_id": int, "sync": bool, "reason": "not_local_file"|
   "not_media_served"|null, "provider": str, "provider_item_id": str,
   "title": str, "artist": str|null, "album": str|null, "duration": int|null,
   "path_token": str|null, "mtime": str|null}
  ```
  `path_token`/`mtime` = the U1 `file_mapping`'s `url`/`details`
  (fact 4) for eligible items; null + reason otherwise —
  `not_media_served` when a `filesystem_local` mapping exists but its url
  is not under `/media/`, `not_local_file` when no `filesystem_local`
  mapping exists at all (incl. the `filesystem_smb`/`nfs`/`*_drive`/`webdav`
  domains — fact 3), `file_missing` when `get_item_by_uri` answers None.
- `version` (frozen builder in `app/sync/manifest.py`):
  `sha1("\n".join(sorted(f"{track_id}|{path_token or '-'}|{mtime or '-'}"))).hexdigest()`
  over ALL members (both kinds; stable across restarts, changes on
  membership or `details` change). Membership = the repo's frozen
  `get_items` (smart = computed at request time; staleness documented,
  intent-6 D7 precedent).
- MA calls: exactly one `music/item_by_uri` per member row, served through
  U1's shared item cache when the route composes repeatedly (document the
  cache identity in the report); zero MA calls when the playlist is empty;
  zero rows written anywhere (invariant 2).
- `total_bytes`: null in this unit (U4 fills it).

## Scope

`app/sync/manifest.py` (builder + version), the manifest route in
`app/sync/api.py`, `backend/tests/test_sync_manifest.py`. NOT in scope:
file_meta/hash/budget (U4), the file redirect (U5), scrobbles (U6).

## Build steps

1. `test_sync_manifest.py` over seeded fixtures (stable identities per
   invariant 28's e2e rule for DB seeding): static playlist with members
   spanning eligible / spotify (`not_local_file`) / `/share/…`-path
   (`not_media_served`) / MA-missing (`file_missing`); assert item-by-item
   shape + reasons + the fact-4 `mtime` values.
2. Version pins: same DB → same version across two calls and across a
   rebuild; add/remove a member → version changes; a fixture `details`
   change → version changes; ordering-independence (shuffle seed order).
3. Delta: `since_version` equal → `changed/items null`, all other fields
   present; unequal → full `items`.
4. Smart playlist: membership equals `get_items` byte-order; mutation of
   the rule changes the version (computed staleness documented).
5. Auth/404/422 arms: unauthenticated 401 (reuse U2 gate), foreign
   playlist 404, bad ids 422, `max_bytes` supplied → 400
   `{"error": {"type": "budget_unsupported"}}` (U4 replaces this when the
   option maps media).
6. Byte-identity: `tracks`/`playlists`/`playlist_items`/`user_ratings`
   dumps identical before/after (invariant 2); zero-MA-call assertion on
   the empty-playlist path.

## Completion Criteria

- All item-shape/reason arms observed (the four kinds above); `sync: true`
  ⟺ the U1 `eligible()` rule (single source — the test drives it through
  the route only).
- `version` determinism + sensitivity pins as specced; `since_version` hit
  returns `changed: null` and issues NO MA calls (command log empty).
- Owner scoping + no-existence-leak (foreign id and nonexistent id answer
  one indistinguishable 404); `is_smart` true response sets `readonly`-style
  honesty (the flag present, membership computed).
- Invariant 2 byte-identity + zero-MA pins green; duality green; full
  suite + ruff clean.
