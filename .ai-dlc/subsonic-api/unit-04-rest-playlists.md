---
status: completed
workflow: default
depends_on: [unit-03-rest-annotation]
discipline: backend
---

# Unit 04: Subsonic Playlists — the Five Endpoints over the Frozen Repos

Intent D7 + facts 6/8 are normative. Calls **only** the `app/db/playlists`
public surface (`list_playlists`, `get_playlist`, `create_playlist`,
`add_items`, `remove_item`, `delete_playlist`, `get_items`) — zero
rule-compiler or trigger-(a) duplication (the frozen-D7 discipline).
Builds on U1 envelope/auth, U2 ids/Child, U3 star fields.

## Frozen contract

- **Playlist payload** (`playlist`, fact 6 required `{id,name,songCount,
  duration,created,changed}`): `{"id": str(int), "name", "comment": "",
  "owner": <credential username>, "public": false, "created": <stored
  created_at>, "changed": <stored updated_at>, "songCount": <repo
  track_count>, "duration": Σ COALESCE(member.duration, 0), "coverArt"?
  (first entry's) , "readonly": <bool(is_smart)>}` — `readonly` is
  fact 6's OS field, the truth of smart membership (D7).
- `getPlaylists` (optional `username`): `username` absent/own →
  `{"playlists":{"playlist":[playlist…]}}` (owner-scoped `list_playlists`
  + per-playlist duration via one query over the member rows — no N+1
  `get_items`; static: SUM over `playlist_items JOIN tracks`; smart: SUM
  over `compile_items` rows — the frozen compiler path); foreign
  `username` → error 50 (no `adminRole`, D3).
- `getPlaylist(id)` → `{"playlist":{playlist + "entry":[Child… with
  `track` position order]}}` — entries from `get_items` (static:
  stored positions; smart: compiler order, D5-of-intent-3); unknown /
  foreign → `PlaylistNotFound` → 70.
- `createPlaylist`: `name` required (missing → 10); `songId` (repeated
  song ids, may be empty) → rows' `{provider, provider_item_id, title,
  artist, album, duration, artwork_url}` projected into
  `create_playlist(db, user_id, name, items=[…])` — the **trigger-(a)**
  path (invariant 2's (a)-trigger; duplicate ids dedup by the repo's
  rule); returns `{"playlist":{…entry}}` (the 1.14 create-returns-
  playlist behaviour, fact 1's since-notes); repo `ValueError` → 0,
  `PlaylistKindError` → 0 with its `error_type` in the message.
- `updatePlaylist(playlistId, name?, comment?, public?, songIdToAdd*,
  songIndexToRemove*)`: owner-checked (else 70); **smart → error 0**
  (`readonly`'s truth; also assert `repo.remove_item` raises
  `PlaylistKindError` for smart and is mapped); static: removals applied
  **descending by 0-based index** first (the spec leaves order
  unconstrained — documented choice; `songIndexToRemove` out of range →
  70 via the repo's `PlaylistItemNotFound`), then additions via
  `add_items` with row projections (trigger (a), positions dense after);
  `comment`/`public` accepted-and-ignored (no columns — documented
  no-op); returns `{"playlist":{…entry}}`.
- `deletePlaylist(id)`: owner-scoped `delete_playlist` (memberships
  cascade; `tracks` rows survive — invariant 2/5/D5-of-intent-3 semantics
  inherited); missing → 70; returns empty success.
- Errors: `PlaylistNotFound` → 70; `PlaylistItemNotFound` → 70;
  `PlaylistKindError` → 0 (message carries its `error_type`); repo
  `ValueError` → 0 (message verbatim). No handler registration changes
  beyond U1's `SubsonicError` (these map at call sites, never by adding
  app-level handlers — invariant 23).

## Scope

- `backend/app/subsonic/playlists_api.py` + include line in `router.py`
- Tests: `backend/tests/test_subsonic_playlists.py` (seeds: static +
  smart playlists via the repos directly, tracks via
  `get_or_insert_track`)

## Build steps

(one fresh sub-agent session per step; gates after each)

- **Step 1 — read endpoints** (`playlists_api.py`, tests): `getPlaylists`
  (duration sum single-query), `getPlaylist` static/smart entries,
  owner scoping, foreign `username` → 50.
- **Step 2 — mutations** (`playlists_api.py`, tests): create (+
  songIds → lazy rows asserted: `tracks` gains the row with `date_added`
  stamped once), update removal-then-add ordering, smart mutation → 0,
  delete cascade + row survival.

## Completion Criteria

- [ ] A seeded static playlist of 3 rows: `getPlaylist` entries match
      stored `position` order with the U2 Child fields + `starred`
      (U3 join); `songCount == 3`, `duration` == Σ durations (tests).
- [ ] A seeded smart playlist: `entry` equals the frozen `get_items`
      output (same order as `GET /api/playlists/{id}/items` on the same
      data — no compiler duplication proven) and `readonly: true`;
      `updatePlaylist` on it → error 0 (tests; intent-3 D5 inherited).
- [ ] `createPlaylist` with 2 `songId`s + `name`: repo-created, member
      rows present, `date_added` equals `now_utc()`-shape stamped exactly
      once (invariant 3 — re-add same track leaves it), response carries
      the entries (1.14 shape) (tests; trigger (a)).
- [ ] `updatePlaylist` with `songIndexToRemove=1&songIndexToRemove=0&
      songIdToAdd=<new>`: both removals land on the ORIGINAL positions
      (descending), the add appends, final order asserted (tests).
- [ ] Ownership: foreign playlist id → 70 on get/update/delete, no
      existence leak (nonexistent id byte-equal shape) (tests; D6
      inherited).
- [ ] `deletePlaylist` removes membership + playlist, `tracks` rows
      byte-identical after (invariant 2/5 semantics) (tests).
- [ ] `comment="x"&public=true` accepted, no-ops asserted at the repo
      (row unchanged besides `updated_at` when only those given) (tests).
- [ ] Zero MA calls on all five endpoints (MockMA log) (tests).
- [ ] Gates: backend trio (frontend N/A).
