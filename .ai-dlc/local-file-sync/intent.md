---
workflow: default
git:
  change_strategy: intent
  auto_merge: true
  auto_squash: false
announcements: []
passes: [dev]
active_pass: "dev"
iterates_on: ""
created: 2026-11-24
status: approved
quality_gates:
  - name: backend-tests
    command: "cd backend && uv run pytest -q"
  - name: backend-lint
    command: "cd backend && uv run ruff check ."
  - name: backend-format
    command: "cd backend && uv run ruff format --check ."
  - name: frontend-tests
    command: "cd frontend && npm run test:unit"
  - name: frontend-lint
    command: "cd frontend && npm run lint"
  - name: frontend-build
    command: "cd frontend && npm run build"
  - name: frontend-e2e
    command: "cd frontend && npm run test:e2e"
---

# Local File Sync: Offline Sync Manifests, File Redirects, Offline Telemetry Batch

## Problem

Spec §6.4 (LOCKED) promises "Manifest-based offline sync of local-library
files to clients": "Manifest carries checksum + mtime; delta sync with size
budgets, resume, WiFi-only option. No offline download of licensed streams."
FR-3.1 names the REST half of this surface ("offline file sync manifests, and
background scrobble batch reconciliation") and US-10 its consumer — the
independent offline sync/playback client apps: "sync playlists for offline use
and push background playback telemetry upon reconnection."

The Subsonic layer (intent 6) already gives **third-party** clients their
offline story (`stream`/`download` redirects — §6.7's rationale: Subsonic
clients "also provide offline download for local files"). What nothing in the
repo serves today is **sonduit's own sync clients**: there is no manifest
endpoint, no file-eligibility rule expressed once, no size budget, no
reconnect telemetry batch, and no credential story for a client that connects
directly (outside Ingress, hence outside the supervisor-proxy identity of
invariant 7/25).

**The finding this elaboration surfaced (D5, human fork).** Intent 6 fact 10
("the item dict carries the file path") is **incomplete as implemented**: the
real `music/item_by_uri` serialization (music-assistant-models 1.1.205,
verified below — facts 1–2) has **no top-level `url` field**; the file path
lives at `provider_mappings[*].url` and MA's file-change token at
`provider_mappings[*].details`. `backend/app/subsonic/media_api.py` reads
`item.get("url")` — against a real MA 2.10.6 that is always `None`, so every
real `stream`/`download` answers the honest error 0 and intent 6's
offline-download half has never actually redirected. `backend/tests/ma_fixtures.py`
carries a top-level `"url"` key that no real serialization produces
(the AGENTS.md fixture-drift trap, realized). The merged code, its tests, and
the fixture all agree with each other and none of them agrees with MA. This
intent owns the fix (it is the offline-file problem domain); the fix is
unit-01 and it must be answered by the human before emission.

## Solution

- **`app/sync/` (new package)** — the REST sync surface for sonduit's own
  clients: `auth.py` (the credential gate — D1), `eligibility.py` (the
  file-eligibility rule, expressed ONCE and shared with the media_api fix —
  facts 1–4), `manifest.py` (playlist → manifest builder — D3),
  `file_meta.py` (stat/hash over the optional media map — D4),
  `scrobbles.py` (reconnect batch — D6), `api.py` (the router: three
  endpoints), assembled by one `include_router` line in `app/main.py`. All
  routes start `/api/sync`, so the Ingress middleware (invariants 10/14)
  gives bare+prefixed duality by construction.
- **Zero audio bytes through sonduit, unchanged (invariant 9, literal).**
  File bytes are fetched by the client from HA's own signed `/media` URL
  (inherited intent-6 fact 11 — `FileResponse`, Range-capable: **resume is
  HA's job**, and the redirect is not re-resolved mid-download). Reading a
  mapped file to compute a change hash (D4) is a server-side disk read that
  never serves bytes — the WHY that keeps invariant 9 intact is recorded in
  D4, not waved at.
- **Eligibility = what MA legitimately hands out AND what HA can serve**
  (invariant 12 / §6.4): the track's MA item has a `filesystem_local`-domain
  provider mapping (fact 3 — the local-disk provider; `filesystem_smb` /
  `filesystem_nfs` / `filesystem_google_drive` / `filesystem_onedrive` /
  `webdav` are separate domains and **excluded**) whose `item_id` is a
  non-empty relative path, with `available` true; the file path is the
  operator-declared scan root joined with `item_id` (fact 7) and must land
  in `/media/` (inherited intent-6 fact 11's namespace). A non-eligible
  member is not silently dropped: it appears in the manifest with
  `sync: false` + a reason, so the client UI can say "streaming — cannot
  sync" instead of inventing one.
- **Manifest = stateless, versioned, diffable (D3)** — the invariant-30
  lesson applied to sync: no server-side sync-state tables. The manifest
  carries per-file `{track_id, sync, path_token, mtime, size?, sha256?}` and
  a `version` (hash of membership + per-file tokens); `since_version`
  returns `changed: null` when unchanged. The client diffs against its
  stored manifest. Size budget is a deterministic prefix in playlist order.
- **Credentials are the identity (D1, human fork)** — direct clients are
  outside the proxy trust domain (invariant 25 generalizes: never read
  `X-Remote-User-Id` on `/api/sync`). Reuse the intent-6
  `subsonic_credentials` table (same user_id namespace as invariant 7):
  `Authorization: Bearer <apiKey>` or `Authorization: Basic user:password`.
- **Offline telemetry (D6, human fork):** `POST /api/sync/scrobbles` — a
  batch of `{event_id, track_id, event}` replayed on reconnect, idempotent
  per `event_id` (new schema v7 table), applying the existing
  `update_playback_stats` (counters are updates, never inserts — rows
  already exist via the playlist (a)-trigger; unknown rows answer per-item
  `track_not_found` and insert nothing).
- **Zero new dependencies** (stdlib `hashlib`/`hmac`/`os.stat`, httpx/
  FastAPI/Pydantic already present — AGENTS.md dependency rule satisfied).
- **One config.yaml change (U6): `map: media` (read-only)** — the D4 path —
  plus option `SONDUIT_SYNC_MEDIA_PATH`; container/Supervisor parse is
  manual (human) per the tests-only device policy.

## US/FR mapping

| Story / requirement | Unit(s) | How |
|---|---|---|
| §6.4 (LOCKED) manifest + checksum + mtime + delta + budget | U3, U4 | stateless versioned manifest; MA `details` mtime (fact 4) + mapped-disk size/sha256 (D4); `max_bytes` prefix budget |
| §6.4 resume, WiFi-only | — | resume = HA's Range-capable `FileResponse` (inherited fact 11) over the un-re-resolved signed URL; WiFi-only is the client's contract — documented in U6's docs, no server state |
| §6.4 / invariant 12 "local-library files only" | U1, U3 | eligibility = `filesystem_local` domain + declared-root join + `available` + `/media/` path, expressed once (facts 2/3/7); non-eligible members `sync: false` + reason |
| FR-3.1 (REST: offline file sync manifests) | U2–U5 | `/api/sync/manifest`, `/api/sync/file/{track_id}` (302 only) |
| FR-3.1 (background scrobble batch reconciliation) + US-10 | U5 | idempotent `POST /api/sync/scrobbles`; (c)-trigger counters via `update_playback_stats`; zero inserts |
| US-10 (secure connect) | U2 | bearer apiKey / basic over `subsonic_credentials`; constant-time compares; identity from the credential row only (invariant 7's namespace, 25's lesson) |
| Intent-6 offline download (fact 10 correction, D5) | U1 | declared-root + `item_id` composition + `details` source-of-truth fix in `media_api` + fixtures + shared eligibility helper; pin against the real serialization |
| US-05/06 + invariant 2 | U3, U5 | manifest/scrobble write zero `tracks` rows (byte-identity test); scrobble counters are UPDATEs |
| Invariant 6 | U5 | batch counters stay GLOBAL on tracks (per-user history is intent 9, not smuggled here) |
| Invariants 10/14 (Ingress) | U2–U5 | `/api/sync` rides the existing middleware; duality pinned |
| Invariant 8/18 | U1, U3 | item dicts come only from the existing `ma.get_item_by_uri` / `ma.providers` methods (extend-only at most) |
| Invariant 19 | — | manifest reads lazy-indexed rows; scope was enforced at index time (intent-6 D5's rationale, inherited) |
| Invariant 20 (options) | U6 | `SONDUIT_SYNC_MEDIA_PATH` + the B1 allowlist-comma widening (operator duty for LAN clients, D7) |
| Invariant 23 | U2–U5 | specific-class handlers only |

## Verified external facts

Verified 2026-11-24 against primary sources (raw GitHub at pinned versions;
docs-mcp `music-assistant` / `home-assistant` / `home-assistant-apps`
indexed — same pattern as intents 5–7). MA server = 2.10.6 (tag);
music-assistant-models = 1.1.205 (tag); HA core = 2025.10.2 (inherited
below); HA apps docs = current.

1. **`music/item_by_uri` is a plain model serialization.** The command is
   registered at `controllers/music/controller.py:1137` (`get_item_by_uri`,
   returns `MediaItemType | BrowseFolder`); the webserver serializes command
   results through `_localized_json_response`
   (`controllers/webserver/controller.py:812–819, 872–884`) — model fields
   with name-localization only, no field injection.
2. **The serialized item has no top-level `url`, and no file path in
   `url` at all.** `music_assistant_models/media_item.py` @1.1.205:
   `_MediaItemBase` fields are `{item_id, provider, name, version,
   sort_name, uri, external_ids, is_playable, media_type}`; `MediaItem`
   adds `{provider_mappings, metadata, favorite, position, date_added}`;
   `Track` adds `{duration, artists, last_played, album, disc_number,
   track_number, audio_metadata}`. `ProviderMapping`
   (`media_items/provider_mapping.py`) is `{item_id, provider_domain,
   provider_instance, available, in_library, is_unique, audio_format, url,
   details}` — documented "link to provider details page if exists".
   **For a track, MA never sets `url`** (`_parse_track_impl`,
   providers/filesystem_local/`__init__.py` @2.10.13:2437 builds the
   mapping with no `url=`; live-verified on the HA add-on 2.10.13 —
   `url: null` on the wire). The sites intent-6 fact 10 cited set url only
   on **folder-level** mappings — `url=artist_path` :2733, `url=album_dir`
   :3271 — and those are provider-RELATIVE directories, not servable
   paths. The track file identity is `item_id` = the provider-relative
   path (`item_id=file_item.relative_path`; live:
   `"SonduitTest/ForkTest/0Alpha.mp3"`), and MA's own reader of these
   mappings gates on `available` and resolves the path as scan-root +
   `item_id` (`_track_representative_path` :1429; `resolve` :1169 →
   `get_absolute_path` :1207). `ma_fixtures.py`'s top-level `"url"` keys
   (LOCAL_TRACK f-1, f-2) are fixture drift (AGENTS.md's named trap).
   (Re-anchored 2026-11-25 at 2.10.13 with a live HA add-on observation;
   supersedes the 2026-11-24 url-source reading.)
3. **`filesystem_local` is the local-disk music provider domain.**
   `providers/filesystem_local/manifest.json` @2.10.6: `{"domain":
   "filesystem_local", "type": "music", "description": "Play music and
   audiobooks stored on locally connected drives"}`. Network filesystems are
   DISTINCT provider domains — `filesystem_smb`, `filesystem_nfs`,
   `filesystem_google_drive`, `filesystem_onedrive`, `webdav`
   (`providers/*/manifest.json`) — so the domain check is also the
   invariant-12 scope guard. The `providers` command returns
   `ProviderInstance {type, domain, name, instance_id, supported_features,
   available, is_streaming_provider, lookup_key}` (models `provider.py`),
   and sonduit already normalizes `domain`
   (`app/ma/normalize.py:134–138` — `ProviderInfo.domain`) — the
   instance_id→domain mapping for eligibility already exists. (Drift note:
   `ma_fixtures.PROVIDERS` says `"domain": "filesystem"` — not a real
   domain.)
4. **`provider_mappings[*].details` is MA's file change token — the file
   mtime as an integer string.** `providers/filesystem_local/helpers.py:151–175`:
   `FileSystemItem.checksum` is documented "Checksum for this path (usually
   last modified time)"; `_create_item` sets
   `checksum=str(int(stat_info.st_mtime))`, `file_size=stat_info.st_size`
   (`__init__.py:1181–1192`); track import writes `details=file_item.checksum`
   (843) and library sync reads `details` back as `file_checksums`
   (515–535). **There is no content hash and no size in the serialized
   item** — §6.4's "checksum" is honestly available only as (i) MA's mtime
   token via `details`, and (ii) a sonduit-computed sha256 over the mapped
   media share (D4). `FileSystemItem.created_at` (174) is scan-internal.
5. **HA apps can bind-mount the media share read-only.**
   developers.home-assistant.io/docs/apps/configuration (current), `map`
   row: "List of Home Assistant directory types to bind mount into your
   container. Possible values: … **media** … Defaults to read-only, which
   you can change by adding the property `read_only: false`. By default, all
   paths map to `/` inside the app container, but an optional `path`
   property can also be supplied … must not be empty, unique … and not the
   root path." → sonduit adds `- type: media / path: /media` (matching the
   MA add-on's own view of the same share; D4).
6. **Inherited (not re-derived): HA serves `/media` and the signed-URL
   flow.** intent-6 fact 11, source-verified 2026-11-02 against HA core
   2025.10.2: `LocalMediaView` GET returns `aiohttp.web.FileResponse`
   (**Range-capable** — resume), auth is `Authorization: Bearer` or the
   signed `?sign=` request, WS `media_source/resolve_media` returns the
    absolute signed URL, expiry default 24 h. The redirect target of
    `/api/sync/file` and (after U1's fix) Subsonic `stream`/`download` is
    exactly that.
7. **The scan root is operator knowledge, not API output.** The provider's
   scan root is read from `setup_data` (`base_path =
   get_setup_value(CONF_PATH)`, `__init__.py` @2.10.13:234), and models
   `ProviderConfig.__post_serialize__` never serializes `setup_data` over
   the API; `config/providers/get`/`get_value` read only `values/…` — live
   on the add-on: the payload has no `setup_data`, `values` has no `path`,
   and `get_value key=path` errors. HA's media source serves only `/media`
   (MA docs, "only the /media folder can be accessed"; in the add-on the
   media share is mounted at `/media`). **Decision (human fork 2026-11-25):**
   sonduit takes one operator-declared option — `SONDUIT_MA_LOCAL_PATH` —
   and composes `path = join(SONDUIT_MA_LOCAL_PATH, mapping.item_id)`,
   gated `available` + `/media/` (unit-01 frozen contract). Unset ⇒ nothing
   is eligible (honest error 0 / `sync: false`), never a guessed root.

## Design decisions

Forks marked **(human fork)** need the human's explicit approval before
emission; recommended positions are argued, rejected alternatives recorded.

**D1 (human fork) — sync identity = the credential; reuse
`subsonic_credentials`.** `app/sync/auth.py`: `Authorization: Bearer
<apiKey>` (sha256-hex compare against `api_key_hash`, the existing
`get_by_api_key`) OR `Authorization: Basic base64(username:password)`
(clear or `enc:`-hex password, the existing `_check_password` family),
constant-time (`hmac.compare_digest`), 401 with the structured
`{"error": {"type": "sync_unauthorized"}}` body on any failure, and the row's
`user_id` is the identity — `X-Remote-User-Id` is NEVER consulted on
`/api/sync/*` (invariant 25's lesson generalized: a direct client is outside
the proxy trust domain, so any header identity would be forgeable). The same
user_id namespace as invariant 7 means a sync client on the bootstrapped
credential sees the SPA's `default` playlists/ratings. Rejected: (a) a new
`sync_credentials` table — a second credential store for one product, two
bootstrap stories to keep in sync, and no identity benefit; (b) HA long-lived
access tokens — sonduit cannot validate them without the auth API
(`auth_api: true` + admin token surface, far outside this intent's weight
class); (c) per-client device tokens — sync clients are few, per-user is the
identity that owns the playlists. Sub-decision: HTTP Basic carries the
recoverable password over the LAN in cleartext-encoding — accepted (same
trust model as Subsonic `p=` clear auth, fact-2's human-accepted home-server
threat model), with Bearer/apiKey documented as the preferred method.

**D2 — the surface: three routes under `/api/sync`, credential-gated,
Ingress-dual.** `GET /api/sync/manifest?playlist_id&since_version&max_bytes`,
`GET /api/sync/file/{track_id}`, `POST /api/sync/scrobbles`. No options gate
(the surface is credential-gated and answers 401 until credentials are
bootstrapped — the same "off until configured" shape as Subsonic's 40).
`playlist_id` is owner-scoped: foreign playlist → 404 `playlist_not_found`
(the repo's no-existence-leak semantics). Smart playlists are allowed and
their manifest carries the frozen `get_items` computed membership (intent-6
D7 precedent; staleness documented — same rule as the mirror). Zero new
error handlers beyond specific classes (invariant 23).

**D3 — stateless versioned manifest (no server sync-state).** Shape:
`{playlist_id, name, updated_at, version, items: [{track_id, sync: bool,
reason?: "not_local_file" | "not_media_served" | "file_missing",
provider, provider_item_id, title, artist, album, duration, path_token,
mtime, size?, sha256?}], total_bytes?}`. `path_token` is the MA mapping
`url` (the client never reads meaning from it — it is the file identity for
diffs); `mtime` = the mapping `details` (fact 4); `size`/`sha256` present
only in D4's mapped-disk mode. `version` = `sha1(sorted(
track_id|path_token|mtime-token|size|sha256-or-"-"))` — stable across
restarts, changes on membership or file change; `since_version` equal →
`{version, changed: null}` (the client keeps its copy). The client is the
diff engine (stateless server — invariant 30's cold-process lesson: a
server-side sync-state table would storm after restart). Budget:
`max_bytes` selects a deterministic prefix in playlist position order
(`items[].selected`, `selected_bytes`); no budget = all eligible items.
Rejected: per-(user,playlist) server cursors (sync-state to migrate, prune,
and invalidate; every restart a cold-start hazard); content-hash-only
versioning (hashing the whole library is D4's lazy path, not a per-request
duty).

**D4 (human fork) — checksum/size provenance = the read-only media map,
lazy.** Option `SONDUIT_SYNC_MEDIA_PATH` (default `""`): empty → manifest
carries `mtime` (MA `details`, fact 4) only; `size`/`sha256` absent, budget
unsupported (answers 400 `budget_unsupported` when `max_bytes` is supplied —
an honest no, not a lie). Set (the add-on ships `map: media` at that path —
fact 5) → `file_meta.py` stats the mapped path (`st_size`, `st_mtime`) and
computes `sha256` **lazily** — only for items a request actually asks for —
caching in new schema-v6 table `file_sync_meta (track_id INTEGER PRIMARY
KEY REFERENCES tracks(id) ON DELETE CASCADE, path TEXT NOT NULL, size
INTEGER NOT NULL, mtime INTEGER NOT NULL, sha256 TEXT NULL, updated_at
DATETIME NOT NULL)`, invalidated when `st_mtime` moves (the cache row keeps
the old `sha256` as NULL → recompute). `path_token` (the MA mapping url) is
joined to the mapped disk by the documented rule: under the map,
`{SONDUIT_SYNC_MEDIA_PATH}{url[len("/media"):]}`; a path that escapes the
mapped root or is missing on disk → `sync: false, reason: "file_missing"`.
The manifest's `mtime` stays the MA `details` token (the MA-side truth),
with the stat's `st_mtime` carried as `mtime_disk` only when they diverge
(the MA re-scan lag diagnostic).
WHY the hash-read does not breach invariant 9: the invariant's scope is
*re-streaming/buffering audio toward clients* (its WHY: don't become a media
server). A server-side `hashlib` read of a file the client will fetch from
HA anyway neither serves bytes nor caches them; the ONLY bytes paths to
clients remain HA's own `FileResponse` (fact 6). The read is budgeted,
lazy, and its results are metadata.
Rejected: (a) MA-only tokens — drops the spec's checksum and the size budget
entirely; (b) hashing through MA — impossible (no bytes source exists,
inherited fact-9-of-intent-6); (c) hashing at playlist-mutation time —
write-amplification for files that may never sync.

**D5 (human fork) — fold the fact-10 fix into this intent as U1 (TDD).**
New shared `app/sync/eligibility.py` owns the mapping extraction
(`file_mapping(item, scan_root) -> FileMapping | None`, per facts 2–4 and
7: qualify on domain + relative `item_id`, compose `scan_root + item_id`,
traversal-guard; `FileMapping{url(composed), details, domain, instance_id,
available}`), `media_api._stream_or_download` switches from the top-level
`item.get("url")` to `eligible(item, scan_root=option)`, `ma_fixtures.py`
moves the `url` keys into `provider_mappings` entries (track mappings
carry `url: null` — the wire shape; plus `details`, real
`filesystem_local` domain) — **the sanctioned exception to "existing
fixtures frozen"**, justified by fact 1–2 (the current shape does not exist
on the wire) and guarded: every existing test's *assertions* stay green,
only fixture construction and the `media_api` source line change. The
success criteria pin the fix against the real-shape serialization (a
fixture built from fact 2's exact field table redirects; a top-level-`url`
fixture must NOT). Alternative: a human hotfix branch outside the factory —
viable, but the fix's contract is exactly the eligibility rule U3 builds
on; splitting them risks the rule diverging in two places (the
"expressed ONCE" principle).

**D6 (human fork) — offline telemetry batch is in-scope here.**
`POST /api/sync/scrobbles` body `{items: [{event_id: str(≤64), track_id:
int, event: "played"|"skipped"}]}` (≤500 items, else 422 standard): for
each item, an existing `tracks` row + unseen `event_id` → the existing
`update_playback_stats` (counter UPDATE + timestamp stamp — no inserts,
invariant 2 byte-identity test); a seen `event_id` → counted `duplicated`
(applied-once per `event_id` per user, new schema-v7
`sync_scrobble_events (event_id TEXT NOT NULL, user_id TEXT NOT NULL,
track_id INTEGER NOT NULL, applied_at DATETIME NOT NULL, PRIMARY KEY
(user_id, event_id))`); missing row → per-item `track_not_found`, applied
to nothing; mixed results answered per item
`{applied, duplicated, rejected: [{event_id, error}]}`. Client-generated
`event_id` is the idempotency key (reconnect replay-safe). Rejected:
(c)-trigger insert for unknown rows — a sync client's tracks are by
construction already (a)-triggered (playlist membership); allowing inserts
would let a replayed batch mint unvalidated rows (invariant 2's philosophy);
(2) an opaque `X-Idempotency-Key` header (whole-batch atomicity would let
one bad item roll back applied siblings — per-item keys match the
reconnect story).
Counter attribution is GLOBAL (invariant 6: per-user history is intent 9 —
this intent must not smuggle it in).

**D7 — B1's allowlist widens to a list (operator duty).** With
`SONDUIT_INGRESS_ALLOWLIST` set (B1's resolution), a LAN sync client is a
foreign peer → 403. The option becomes comma-separated (single value keeps
working byte-identically); docs tell the operator to add the client subnet
when using sync clients. Rejected: exempting `/api/sync` from the guard —
that reopens B1 through a new door.

**D8 — unit decomposition (six serial backend units; U1 tdd).**
U1 `unit-01-file-source-of-truth` (facts 1–4 fix: eligibility module +
media_api + fixtures + real-shape pins) → U2 `unit-02-sync-auth` (D1/D2 +
401/duality) → U3 `unit-03-sync-manifest` (D3 + eligibility + reasons +
version/delta) → U4 `unit-04-file-meta` (D4: map/stat/hash/meta table/
budget) → U5 `unit-05-sync-file-redirect` (signed 302 via the same
listener seam + counters byte-identical) → U6 `unit-06-integration-surface`
(D6 batch + config.yaml `map: media` + option + B1 widening + docs +
full-sync journey through real `create_app`). U5 is placed after U4 because
the manifest's `sync: true` items are what U5 serves; the journey unit
builds LAST (intent-7 U5's precedent).
Strictly serial `depends_on` each predecessor; gates are the backend trio
per unit (no unit touches `frontend/` — the four frontend gates run as
untouched-code regressions at intent close).

## Domain model

- `backend/app/sync/` (new): `eligibility.py` (U1), `auth.py` (U2),
  `manifest.py` (U3), `file_meta.py` (U4), `api.py` (U2 router; U3/U5/U6 add
  routes), `scrobbles.py` (U6 — numbering per D8's unit list: scrobbles is
  unit-06's build).
- `backend/app/db/file_sync.py` (new, U4): `file_sync_meta` repo (get/put/
  invalidate over one `BEGIN IMMEDIATE` transaction — invariant 17).
- `backend/app/db/schema.py`: `MIGRATIONS` gains `(6, [CREATE TABLE
  file_sync_meta …])` (U4) and `(7, [CREATE TABLE sync_scrobble_events …])`
  (U6); `SCHEMA_VERSION` → 7; base STATEMENTS untouched (the R7 pin pattern).
- `backend/app/subsonic/media_api.py` (U1): the `url`-source line and the
  `item` dict → `file_mapping` call — nothing else; its docstring's fact-10
  citation updates to facts 2/4.
- `backend/tests/ma_fixtures.py` (U1, sanctioned shape correction): items
  carry `provider_mappings: [{item_id (relative path), provider_domain:
  "filesystem_local", provider_instance: <instance>, url: null (the track
  wire shape — fact 2), details, available: true, …}]` instead of
  top-level `url`; PROVIDERS fixture domain → `filesystem_local`; a
  top-level-`url`-only fixture item is added as the negative pin (must NOT
  redirect).
- `backend/app/main.py` (U2): one `include_router` for `app.sync.api`
  beside the existing surfaces.
- `app/config.yaml` (U6): `map: + {type: media, path: /media}` (read-only
  per fact 5's default), option `SONDUIT_SYNC_MEDIA_PATH: ""` + schema
  `str` (invariant 20 — the entrypoint needs no change).
- `backend/tests/conftest.py`: env scrub for `SONDUIT_SYNC_MEDIA_PATH`
  (leak-class pattern); tests map a temp dir as the media share.

## Success criteria

- [ ] U1 (two-claim discipline): an item built from fact 2's exact table
      (`provider_mappings[].url=/media/local/…`, `details="1730000000"`,
      `provider_domain="filesystem_local"`) makes `stream`/`download`
      redirect (one `music/item_by_uri`, one resolve — the existing cache
      pins hold); a legacy top-level-`url`-only item answers the honest
      error 0 (the drift guard). `ma_fixtures` no longer contains any
      top-level `url` key (grep pin), and the whole existing suite is green
      with the corrected fixtures (the regression criterion). (pytest)
- [ ] U2: Bearer apiKey + Basic user:password authenticate to the row's
      `user_id`; wrong/missing credential → 401 `sync_unauthorized`;
      `X-Remote-User-Id` sent by the test client changes NOTHING (pin);
      every `/api/sync` route answers identically bare and under
      `X-Ingress-Path` (invariants 10/14). (pytest)
- [ ] U3: manifest over a seeded playlist: eligible local rows `sync: true`
      with `path_token`/`mtime` = the fixture mapping's `url`/`details`;
      Spotify member → `sync: false, reason: not_local_file`;
      `/share/…`-path member → `not_media_served`; missing MA item →
      `file_missing`; `version` stable across two builds, changes on
      membership change and on `details` change; `since_version` hit →
      `changed: null`; foreign playlist → 404; byte-identical
      `tracks`/`playlists` before/after (invariant 2). (pytest)
- [ ] U4: with the media map (temp dir) + option set: `size` =
      `st_size`, `sha256` = the file's digest, cache row written once
      (second manifest issues no rehash — stat-only), touched file (mtime
      move) → rehash + fresh meta row, deleted file → `file_missing`;
      `max_bytes` selects the position-order prefix with exact
      `selected_bytes`; unmapped mode (option empty): no `size`/`sha256`,
      `max_bytes` → 400 `budget_unsupported`. Path escape attempts
      (symlink/target outside the map) → `file_missing`, never outside-the-
      map reads (pytest; invariant 9: no bytes served anywhere).
- [ ] U5: `/api/sync/file/{track_id}` for a manifest-eligible row → 302
      byte-equal to MockHA's signed URL (the U5-of-intent-6 assertions,
      reused shape); non-eligible/unknown → 404 with the structured error
      body; counters + all tables byte-identical (redirects are
      counter-free); exactly one resolve per (item, TTL window) (pytest).
- [ ] U6: the batch applies unseen events via `update_playback_stats`
      (`play_count`+1 / `skip_count`+1 + stamps), replays count `duplicated`
      with NO counter movement (byte-compare), unknown `track_id` →
      per-item reject with nothing applied (zero inserts — invariant 2),
      >500 items → 422; config.yaml parses `map: media` + option (schema
      addition; Supervisor parse = NOT VERIFIED manual (human)); the journey
      test runs manifest → per-file 302 → offline replay batch → counters
      moved exactly once through real `create_app`. (pytest)
- [ ] Gates: backend trio per unit; seven at intent close (frontend gates
      untouched-code regressions); B2 tripwire green (no unit composes a
      per-item stream URL); `test_ingress_guard.py` green except the
      documented comma-widening additions (U6).
- [ ] Container checks: the `map: media` addition makes the container
      check NON-N-A for the first time since intent 1 — `docker compose
      up` with a bind-mounted media dir is manual (human) per the tests-only
      device policy; recorded NOT VERIFIED with the exact checklist.

## Context

- Spec: §6.4 (LOCKED — this intent is its implementation; the
  checksum-provenance reading is D4, approved before emission), FR-3.1
  (manifest + background reconciliation), US-10, §6.7's boundary (third-party
  clients keep Subsonic; no `/rest` changes here).
- Invariants binding: 2, 6, 9 (+D4's WHY), 10/14, 12 (D3/D4's eligibility),
  16 (`updated_at`/`applied_at` via `now_utc()`), 17, 18/19 (client-only,
  index-time scope), 20, 23, 25 (D1), 30 (statelessness lesson — D3).
  Invariant 13 untouched (this is the client's OWN telemetry — the
  documented boundary intent-6 D6 established, cited, not re-litigated).
- Frozen reused seams: `subsonic_credentials` repo (`get_by_api_key` /
  `get_by_username`), `update_playback_stats`, `get_items` (smart
  membership), `HAEventListener.call` (the signed leg), `app/ma/client.py`
  (`get_item_by_uri`, `providers`), the Ingress middleware, `migrate()`'s
  MIGRATIONS runner, conftest's client fixture.
- Blockers: B1 — D7 touches its resolution surface (widening only, default
  unchanged; report as DEVIATIONS-adjacent per blockers.md rule), B2 —
  untouched (no per-item stream-URL assumption anywhere; tripwire pins).
- NOT VERIFIED (human): real HA signed-URL issuance + Range resume against
  `LocalMediaView`; media-share mount under the Supervisor; LAN reachability
  of the signed-URL host (`get_url(hass)` operator config — the intent-6
  caveat, inherited).

## Pipeline re-instantiation notes

- **Unit chain** (strict serial): `unit-01-file-source-of-truth` →
  `unit-02-sync-auth` → `unit-03-sync-manifest` → `unit-04-file-meta` →
  `unit-05-sync-file-redirect` → `unit-06-integration-surface`. Factory
  branches `factory/issue-<n>` off `develop` (gitflow since PR #36).
- **Gates**: three backend gates per unit; seven at intent close.
- **Review grounding**: docs-mcp `music-assistant`, `home-assistant`,
  `home-assistant-apps`, `subsonic-api` (indexed); facts above are the
  citation target — a test contradicting a cited fact is a finding.
- **Forks: ANSWERED 2026-11-24 (attended session) — all approved as
  specced.** D1 (sync identity = credential, reuse `subsonic_credentials`),
  D4 (read-only `map: media` + lazy sha256 + stat size), D5 (the fact-10
  fix rides as this intent's unit-01), D6 (offline telemetry batch in this
  intent). `status: approved`. Do not re-litigate the rejected
  alternatives without new evidence.
- **D5 amendment — B3 fork resolved 2026-11-25 (attended): option (a′)
  declared-root** (`SONDUIT_MA_LOCAL_PATH` + `item_id` composition,
  `available`-gated; the scan root is not API-observable — fact 7).
  Live-verified on the HA MA add-on 2.10.13 against a synthetic test
  library (real-library smoke remains operator duty). Full evidence and
  the exact contract: `.agent/reports/pr53-b3-fork-a-amendment-proposal.md`.
