---
status: completed
workflow: default
depends_on: [unit-03-playback-events]
discipline: backend
---

# Unit 04: Playlists as HA Media Sources — Opt-in Mirror into MA Builtin Playlists

Intent D5 is normative (**human fork — U4 builds only after D5 is
explicitly re-approved**): the §6.5 "media sources" surface is delivered by
reconciling sonduit playlists into MA **builtin** playlists, which appear
in the HA media browser through the `music_assistant` integration's browse
(fact 13) and play through MA's first-class playlist flow (fact 10) — sonduit
never composes a per-item URL (invariant 18 / B2). Facts 9/10/11/12 are
the MA contract. This is the intent's only MA-**write** surface ⇒ option-
gated, default **off**.

## Frozen contract

- `backend/app/ma/client.py` (extend-only, command strings verbatim from
  fact 9):
  `playlist_library_items(provider=None, search=None, limit=500,
  offset=0)` → `music/playlists/library_items`;
  `playlist_create(name)` → `music/playlists/create_playlist` (builtin
  provider default, media_types omitted — fact 9);
  `playlist_add_tracks(db_playlist_id, uris)` →
  `music/playlists/add_playlist_tracks`;
  `playlist_remove(db_playlist_id)` → `music/playlists/remove` (exact args
  pinned at build time from `controllers/music/media/base.py` ~230;
  MockMA validates the pinned shape);
  `task_get(task_id)` → `tasks/get` (BackgroundTask poll —
  `music_assistant_models/background_task.py` `BackgroundTask`: `id`,
  `status`; `TaskStatus` ∈ SUCCESS/PARTIAL_SUCCESS (done) / FAILED/
  CANCELLED (fail) / PENDING/RUNNING/IDLE/UNKNOWN (continue)).
  `playlist_add_tracks` returns the BackgroundTask dict;
  `MirrorCoordinator` awaits completion via bounded polling of
  `task_get` (module consts: interval 0.5 s, timeout 30 s; FAILED/
  CANCELLED or timeout → `MAError` subclass raised to the coordinator).
- `backend/app/media_source/mirror.py` (new): `MirrorCoordinator(db, ma)`
  with `request_sync()` (coalescing: one in-flight sync; a request during
  a run sets a single pending re-run; nothing while disabled) and
  `async def sync_once()` (the reconcile step, also the unit-test entry).
  Name marker: `sonduit · {sanitized} · #{playlist_id}` (D5 — stable
  across renames via the id suffix); sanitize per fact 12: replace `/`
  and `\` with `-`, collapse repeated `..` to `.` until absent
  (deterministic, total — no name can produce `is_safe_name` failure;
  test asserts a `/ \ ..`-laden name).
  Reconcile (source-of-truth = sonduit, D5):
  1. `ma.playlist_library_items(provider="builtin", limit=500)` → current
     mirror set = items whose name starts `sonduit · ` (defense filter).
  2. Desired: `SELECT DISTINCT user_id FROM playlists` (new additive
     `app/db/playlists.py::list_all_user_ids`) → `list_playlists(db,
     u)` per user → per playlist, `get_items(db, u, row)` (the same
     compiler the plan uses — smart playlists are **computed at sync
     time**, staleness documented) → URIs
     `f"{item['provider']}://track/{item['provider_item_id']}"` (fact 11
     form — byte-identical to intent-5 fixtures).
  3. Match current↔desired by the `· #<id>` suffix. Identical name **and**
     identical ordered track-URI list → untouched. Any drift (name,
     membership, order) → `playlist_remove` then `playlist_create` +
     `playlist_add_tracks` (+ task wait). Missing → create. Extra
     `sonduit · ` items (deleted playlists, renames leaving strays) →
     `playlist_remove`.
  4. One MA command log is the observable; **idempotence: a second
     `sync_once()` with no changes issues zero write commands** (only the
     listing read).
- Trigger points (D5): startup (coordinator started in `main.py` when the
  option is on — an initial `request_sync()` scheduled, not blocking
  startup); **after each successful mutating route** in
  `app/api/playlists.py` (one hook line per mutation:
  `create_playlist`, `rename_playlist`, `update_rules`, `delete_playlist`,
  `add_items`, `remove_item`, `move_item` — a no-op when the coordinator
  is absent); the `sync_playlists` command action (U4 extends
  `app/ha/bridge.py`'s registry — explicit scope edit — returns `ok: true`
  immediately, sync runs in background; option off → `ok: false`,
  `error_type: "disabled"`).
- Option `SONDUIT_MA_PLAYLIST_MIRROR` (`app/config.yaml` + schema,
  `ha_options.py` consumer pattern — boolean-ish, default `"false"`);
  `main.py` reads it; disabled ⇒ **coordinator never constructed, zero
  playlist commands observed** (MockHA/MockMA command log is the test).
  `backend/tests/conftest.py`: add to the HA env-scrub fixture.
- `backend/tests/ma_fixtures.py` (extend-only): `MockMA` playlist
  handlers over an in-memory store mirroring fact 9/10 semantics —
  `create_playlist` enforces `is_safe_name` (fact 12) →
  `MAAPIError`-shaped error reply; `add_playlist_tracks` appends URIs and
  returns `{"id": <task>, "status": "success"}` (a configurable
  pending→success path exercises the poll); `remove` deletes; existing
  command behaviour **frozen** (whole suite green = regression);
  `get_stream_url` untouched (B2 tripwire green).

## Scope

- `backend/app/ma/client.py` (playlist + task methods)
- `backend/app/media_source/__init__.py` + `mirror.py` (new)
- `backend/app/db/playlists.py` (additive `list_all_user_ids`)
- `backend/app/ha/bridge.py` (`sync_playlists` handler — explicit edit)
- `backend/app/api/playlists.py` (one hook line per mutation route)
- `backend/app/main.py` (option + coordinator lifecycle)
- Tests: `backend/tests/test_media_source_mirror.py` (new),
  `test_ma_client.py` extension (playlist commands),
  `test_ha_bridge_command.py` extension (`sync_playlists`),
  `test_playlists_api.py` extension (mutation hooks), `ma_fixtures.py`,
  conftest scrub

## Build steps

(one fresh sub-agent session per step; gates after each)

- **Step 1 — client + mock** (`client.py`, `ma_fixtures.py`,
  `test_ma_client.py`): the five methods' exact command strings/args
  (command-log assertions), task-poll success/failed/timeout paths,
  `is_safe_name` rejection path.
- **Step 2 — coordinator reconcile** (`mirror.py`,
  `test_media_source_mirror.py`): create/drift-delete-recreate/delete-
  stray/idempotent-zero-writes matrix over MockMA's store; name marker +
  sanitizer (hostile names); smart-playlist computed membership; multi-
  user distinct enumeration; `list_all_user_ids`.
- **Step 3 — triggers + option + command action** (`api/playlists.py`
  hooks, `bridge.py` `sync_playlists`, `main.py`, conftest): mutation →
  coalesced sync observed (two rapid mutations ⇒ one extra sync);
  option matrix (off ⇒ zero playlist commands anywhere); startup sync
  scheduled without blocking; `sync_playlists` ok/disabled results.

## Completion Criteria

- [ ] Option on, seeded static + smart playlists for two users ⇒ after
      `sync_once()` MockMA's store holds exactly one
      `sonduit · <sanitized> · #<id>` per playlist with the expected
      ordered `{provider}://track/{pid}` URIs (static) and computed
      membership (smart, same `get_items` as the plan) (tests; facts
      9/11).
- [ ] Idempotence: second `sync_once()` ⇒ MockMA command log shows only
      the `library_items` reads — **zero** create/add/remove (tests; D5).
- [ ] Rename and membership drift ⇒ delete+recreate converges to the
      desired state; deleting a sonduit playlist ⇒ the stray `sonduit · `
      item is removed next sync (tests).
- [ ] Hostile names (`a/b`, `c\d`, `x..y`) are sanitized into
      `is_safe_name`-clean markers; a name MockMA rejects (fixture
      bypassing sanitize) surfaces as a logged failure, the sync
      continues for the rest (tests; fact 12).
- [ ] `add_playlist_tracks` background task: pending→success poll reaches
      done; FAILED ⇒ logged failure, other playlists still synced,
      `MAError` shape pinned (tests; fact 9/10).
- [ ] Triggers: each of the seven mutation routes coalesces into syncs
      (rapid mutations observed); startup sync scheduled; the
      `sync_playlists` command answers `ok: true` (option on) /
      `error_type: "disabled"` (off) (tests; D5, invariant 23).
- [ ] Option off (default): coordinator absent; **zero** `music/playlists/*`
      or `tasks/get` commands in MockMA's full-run log; mutation routes
      behave byte-identically to intent 2 (tests; invariant 20).
- [ ] `play_playlist` unaffected by this unit (U2 suite green); B2 tripwire
      green; `get_stream_url` never called (tests; invariant 18).
- [ ] Gates: backend trio; frontend untouched (N/A).
- [ ] NOT VERIFIED: real MA builtin playlists appearing in a real HA
      media browser and playing through MA (facts 10/13 claim it;
      container-side, human smoke — U5 list); real background-task
      timings (mock-verified poll loop only).
