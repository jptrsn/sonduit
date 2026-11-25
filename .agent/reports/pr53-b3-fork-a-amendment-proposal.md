# PR #53 / B3 fork amendment — Option (a), declared-root variant

**Status: DRAFT — awaiting human approval.** The spec chain, `blockers.md`, and
`invariants.md` are human-owned; nothing here is applied until the maintainer
approves (approval asks numbered in §6). Context: PR #53 (issue #39, U01
local-file-sync), review F1 blocker, `needs-human` on the PR. Written
2026-11-25 (attended session; MA bootstrap performed with operator consent).

## 1. The fork and the recommendation

B3 (.agent/blockers.md) left three options for where the HA-servable file path
comes from. This session settles the facts for all three:

- **(a) compose scan-root + `item_id` — RECOMMENDED.** The scan root is NOT
  obtainable from the MA API (E3 below, live-confirmed), so (a) lands as
  **(a′) declared-root**: one operator-configured option supplies the scan
  root; eligibility composes `scan_root + mapping.item_id`. The composition
  reproduces exactly what MA itself does when it streams the file (E5), and
  the `item_id`/`available` semantics are MA's own (E1/E2/E6).
- **(b) another MA field or command — empirically dead.** The serialized track
  mapping carries `{item_id, provider_domain, provider_instance, available,
  in_library, is_unique, audio_format, url: null, details}` and nothing else;
  `config/providers/get`/`get_value` cannot surface the scan root (E3).
- **(c) won't-fix — effectively rejected.** It regresses spec §6.4 (LOCKED) /
  §6.7's offline-download promise to Subsonic clients; the honest error 0
  would become the permanent answer for every local file.

## 2. Verified facts (re-anchored to 2.10.13 — the version that actually ships)

The HA add-on ships **MA 2.10.13**, not 2.10.6 (the tag intent-8 verified
against). All cited hunks were re-pinned at `2.10.13` (raw GitHub) **and**
observed live on the running add-on (Home Assistant 2026-10.4, add-on
`d5369777_music_assistant`, webserver `:8095`, JSON-RPC `POST /api`).

| # | Fact | Source | Live observation (2026-11-25) |
|---|---|---|---|
| E1 | `url` is never set on a **track** mapping | `providers/filesystem_local/__init__.py` @2.10.13 — `_parse_track_impl` @2437 builds `ProviderMapping(item_id=file_item.relative_path … details=file_item.checksum …)` with no `url=` (file-wide, only :2733/:3271 set url) | `music/item_by_uri library://track/1` → mapping `"url": null`; no top-level `url` key |
| E2 | Track mapping `item_id` IS the provider-relative path | same — `item_id=file_item.relative_path` | `"item_id": "SonduitTest/ForkTest/0Alpha.mp3"` |
| E3 | The scan root is NOT API-observable: it lives in `setup_data`, which never crosses the wire | `__init__.py:234` `base_path = get_setup_value(CONF_PATH)`; `controllers/config/providers.py` `get_provider_setup_value` reads `setup_data` (no `@api_command`); models 1.1.205 `ProviderConfig.__post_serialize__` — setup_data "NEVER serialized over the API"; `config/providers/get_value` reads only `values/…` | `config/providers/get` payload keys `[default_name, domain, enabled, instance_id, last_error, name, status, type, values]` — **no** `setup_data`; `values` has no `path` key; `get_value key=path` → error |
| E4 | Folder-level mappings carry **provider-relative** dir urls (the sites intent-6 fact 10 cited) | `url=artist_path` @2733, `url=album_dir` @3271 (drift from 2.10.6's :3266) | album mapping `"url": "SonduitTest/ForkTest"`, `details: null` |
| E5 | MA's own file path = scan root joined with `item_id` | `resolve()` @1169 → `get_absolute_path(self.base_path, file_path)` @1207 (helpers.py) | provider streams the test files from `/media/sonduit-fork-test/<item_id>` (library synced 2/2) |
| E6 | MA's own reader gates on `available` + reads `item_id` | `_track_representative_path` @1429: skips `not prov_mapping.available` ("an unavailable mapping is a stale library row, not a resolvable path"), returns `prov_mapping.item_id` | mapping observed `"available": true` alongside relative item_id |
| E7 | `details` = MA's file-change token | `details=file_item.checksum` @2462 (`str(int(st_mtime))`) — fact 4 unchanged | `"details": "1795628474"` |

Models citation (models 1.1.205 `config_entries.py`) predates the add-on bump;
the setup_data-strip behavior it documents was observed live on the add-on's
own serialization (E3), so the conclusion holds at 2.10.13 regardless of which
models tag the add-on pins.

## 3. Design decisions this amendment makes (each approvable/rejected
individually)

- **D-A1 — new option `SONDUIT_MA_LOCAL_PATH: ""`** (str; `app/config.py`
  option + schema, invariant 20; conftest env-scrub, leak-class pattern; the
  `app/config.yaml` entry rides U6, same as `SONDUIT_SYNC_MEDIA_PATH`).
  Empty/non-absolute ⇒ eligibility returns None everywhere — the "off until
  configured" honest shape (D2/D4 precedent), never a guess.
  *(IMPLEMENTATION NOTE, added at execution 2026-11-25: `app/config.py` is a
  provisionally-named file that does not exist in this repository — verified
  against `backend/app/`. The option placement was therefore FORCED, not
  chosen: the reader lives in `app/sync/eligibility.py::ma_local_scan_root`,
  following the codebase's module-local pure-env option convention
  (`main.py::_playback_events_enabled`). The approved content of D-A1 is its
  semantics (option name, `""` default, honest-0 when unset, env-scrub),
  which are unchanged.)*
- **D-A2 — the rule reads `item_id` + `available`, never track `url`.**
  `file_mapping(item, scan_root)` qualifies on `provider_domain ==
  "filesystem_local"` + `provider_instance` str + non-empty str `item_id`
  (url is no longer an input at all); the returned `FileMapping.url` is the
  COMPOSED path `posixpath.join(scan_root, item_id)`. `eligible()` additionally
  requires `available is True` and the `/media/` gate — MA's own reader
  semantics (E6) moved into the one place allowed to express them.
- **D-A3 — traversal guard (defense in depth).** `item_id` is MA-computed, but
  it is untrusted input joined into a path: `item_id` that is absolute,
  contains `..` as a path segment, or whose composed path does not start with
  `scan_root + "/"` ⇒ `file_mapping` returns None. Never raises.
- **D-A4 — deterministic pick key becomes total: `(instance_id, item_id,
  details or "")`.** This resolves review **F2**: the frozen `(instance_id,
  item_id)` pair could exact-tie (two mappings, same instance, same relative
  path — reachable via the DB `JSON_GROUP_ARRAY` projection), leaving
  `min()`'s first-minimum to settle the winner by MA's list order. `details`
  refines without changing any pair-determined decision. The PR's
  `(instance_id, item_id, url)` refinement is superseded (url is now derived).
- **D-A5 — `media_api` switches from `file_mapping`+`is_ha_served` to
  `eligible(item, scan_root=option)`.** A redirect is exactly the conjunction
  (its current docstring already says `eligible` is what a redirect needs);
  `file_mapping`/`is_ha_served` stay separate for U3's reason attribution.
- **D-A6 — U4 interaction unchanged.** U4's join rule
  `{SONDUIT_SYNC_MEDIA_PATH}{path[len("/media"):]}` (D4) consumes the
  composed `/media/…` path verbatim; both operator paths (scan root, media
  map) must describe the same host share — documented as an operator duty in
  U6, not validated in U01.

## 4. Spec-chain amendments (exact text, to apply on approval)

### 4.1 `.ai-dlc/local-file-sync/intent.md`

**Fact 2 — replace** (lines 149–164) **with:**

> 2. **The serialized item has no top-level `url`, and no file path in
>    `url` at all.** `music_assistant_models/media_item.py` @1.1.205:
>    `_MediaItemBase` fields are `{item_id, provider, name, version,
>    sort_name, uri, external_ids, is_playable, media_type}`; `MediaItem`
>    adds `{provider_mappings, metadata, favorite, position, date_added}`;
>    `Track` adds `{duration, artists, last_played, album, disc_number,
>    track_number, audio_metadata}`. `ProviderMapping`
>    (`media_items/provider_mapping.py`) is `{item_id, provider_domain,
>    provider_instance, available, in_library, is_unique, audio_format, url,
>    details}` — documented "link to provider details page if exists".
>    **For a track, MA never sets `url`** (`_parse_track_impl`,
>    providers/filesystem_local/`__init__.py` @2.10.13:2437 builds the
>    mapping with no `url=`; live-verified on the HA add-on 2.10.13 —
>    `url: null` on the wire). The sites intent-6 fact 10 cited set url only
>    on **folder-level** mappings — `url=artist_path` :2733, `url=album_dir`
>    :3271 — and those are provider-RELATIVE directories, not servable
>    paths. The track file identity is `item_id` = the provider-relative
>    path (`item_id=file_item.relative_path`; live:
>    `"SonduitTest/ForkTest/0Alpha.mp3"`), and MA's own reader of these
>    mappings gates on `available` and resolves the path as scan-root +
>    `item_id` (`_track_representative_path` :1429; `resolve` :1169 →
>    `get_absolute_path` :1207). `ma_fixtures.py`'s top-level `"url"` keys
>    (LOCAL_TRACK f-1, f-2) are fixture drift (AGENTS.md's named trap).
>    (Re-anchored 2026-11-25 at 2.10.13 with a live HA add-on observation;
>    supersedes the 2.10.6 url-source reading.)

**Add fact 7** (after fact 6):

> 7. **The scan root is operator knowledge, not API output.** The provider's
>    scan root is read from `setup_data` (`base_path =
>    get_setup_value(CONF_PATH)`, `__init__.py` @2.10.13:234), and models
>    `ProviderConfig.__post_serialize__` never serializes `setup_data` over
>    the API; `config/providers/get`/`get_value` read only `values/…` — live
>    on the add-on: the payload has no `setup_data`, `values` has no `path`,
>    and `get_value key=path` errors. HA's media source serves only `/media`
>    (MA docs, "only the /media folder can be accessed"; in the add-on the
>    media share is mounted at `/media`). **Decision (human fork 2026-11-25):**
>    sonduit takes one operator-declared option — `SONDUIT_MA_LOCAL_PATH`
>    (D-A1) — and composes `path = join(SONDUIT_MA_LOCAL_PATH,
>    mapping.item_id)`, gated `available` + `/media/` (D-A2). Unset ⇒ nothing
>    is eligible (honest error 0 / `sync: false`), never a guessed root.

**Solution bullet — replace** (lines 84–92, the "Eligibility = …" bullet):

> - **Eligibility = what MA legitimately hands out AND what HA can serve**
>   (invariant 12 / §6.4): the track's MA item has a `filesystem_local`-domain
>   provider mapping (fact 3 — the local-disk provider; `filesystem_smb` /
>   `filesystem_nfs` / `filesystem_google_drive` / `filesystem_onedrive` /
>   `webdav` are separate domains and **excluded**) whose `item_id` is a
>   non-empty relative path, with `available` true; the file path is the
>   operator-declared scan root joined with `item_id` (fact 7) and must land
>   in `/media/` (inherited intent-6 fact 11's namespace). A non-eligible
>   member is not silently dropped: it appears in the manifest with
>   `sync: false` + a reason, so the client UI can say "streaming — cannot
>   sync" instead of inventing one.

**D5 — replace the first sentence of the extraction description**
(`file_mapping(item) -> FileMapping(url, details, domain, instance_id)` line):

> New shared `app/sync/eligibility.py` owns the mapping extraction
> (`file_mapping(item, scan_root) -> FileMapping | None` per facts 2–4 and 7:
> qualify on domain + relative `item_id`, compose `scan_root + item_id`,
> traversal-guard; `FileMapping{url(composed), details, domain, instance_id,
> available}`), …

(rest of D5 unchanged; the sanctioned fixture exception now includes moving
to `url: null` on track mappings — that IS the wire shape.)

**US/FR table row** (§6.4/invariant 12): "eligibility = `filesystem_local`
domain + `/media/` path" → "eligibility = `filesystem_local` domain +
declared-root join + `available` + `/media/` path, expressed once (facts
2/3/7)".

**Forks footer**: append to the "Forks: ANSWERED" block:

> D5 amendment — B3 fork resolved **2026-11-25 (attended): option (a′)
> declared-root** (`SONDUIT_MA_LOCAL_PATH` + `item_id` composition,
> `available`-gated; scan root not API-observable — fact 7). Live-verified on
> the HA MA add-on 2.10.13 (test library only; real-library smoke remains
> operator duty).

### 4.2 `.ai-dlc/local-file-sync/unit-01-file-source-of-truth.md` — frozen contract replacement

> ## Frozen contract
>
> - `backend/app/sync/__init__.py` (new, empty) + `backend/app/sync/eligibility.py` (new):
>   ```python
>   @dataclass(frozen=True)
>   class FileMapping:
>       url: str           # COMPOSED: posixpath.join(scan_root, mapping.item_id)
>       details: str | None  # MA's change token (fact 4: str(int(st_mtime)))
>       domain: str        # provider_mappings[*].provider_domain
>       instance_id: str   # provider_mappings[*].provider_instance
>       available: bool    # provider_mappings[*].available (E6 gate lives here)
>
>   FILESYSTEM_LOCAL_DOMAIN = "filesystem_local"   # fact 3, verbatim
>
>   def file_mapping(item: dict, scan_root: str = "") -> FileMapping | None:
>       """The FIRST qualifying mapping (deterministic: sort by
>       (instance_id, item_id, details or "") — the pair is refined to a TOTAL
>       key so an exact (instance_id, item_id) tie is not settled by MA's list
>       order) over provider_mappings whose domain == FILESYSTEM_LOCAL_DOMAIN,
>       whose provider_instance is a str, and whose item_id is a non-empty str
>       that is relative, contains no ".." segment, and composes inside
>       scan_root; returns the FileMapping with url = posixpath.join(scan_root,
>       item_id). None when scan_root is not a non-empty str, or
>       provider_mappings is missing/not-a-list, or no mapping qualifies.
>       NEVER reads mapping["url"] as a path source (fact 2) and never raises.
>       'available' does NOT qualify or disqualify here: unit 03 must be able
>       to distinguish 'a local file whose provider is offline' from 'not a
>       local file'."""
>
>   def is_ha_served(mapping: FileMapping) -> bool:
>       """mapping.url.startswith('/media/')  (inherited intent-6 fact 11)."""
>
>   def eligible(item: dict, scan_root: str = "") -> FileMapping | None:
>       """file_mapping(item, scan_root) if it exists, mapping.available is
>       True, and is_ha_served(mapping) — MA's own reader refuses an
>       unavailable mapping (_track_representative_path @2.10.13:1429); this
>       is the once-and-only place that gate is expressed (invariant 32)."""
>   ```
> - `backend/app/config.py`: option `SONDUIT_MA_LOCAL_PATH: ""` (str;
>   invariant 20; conftest env-scrub for it — leak-class pattern). The
>   `app/config.yaml` entry rides U6 (D-A1).
> - `backend/app/subsonic/media_api.py` (extend): `_stream_or_download`'s
>   branch gate becomes `mapping = eligible(item, scan_root=option)` …
>   `if mapping is None: honest error 0`; `_media_content_id(mapping.url)`
>   (composed path) replaces `_media_content_id(url)`. The frozen order (auth →
>   parse id → row → item cache → branch) and every message/code/cache
>   behavior are UNCHANGED; only the url source moves. Its docstring's
>   "fact 10" citation updates to intent-8 facts 2/4/7.
> - `backend/tests/ma_fixtures.py` (sanctioned shape correction, D5):
>   `LOCAL_TRACK` (f-1) and `LOCAL_TRACK_OUTSIDE` (f-2) lose their top-level
>   `url` keys; each gains
>   `"provider_mappings": [{"item_id": <relative path whose join with the
>   test's scan_root yields the old top-level url>, "provider_domain":
>   "filesystem_local", "provider_instance": <its provider>, "available":
>   True, "in_library": True, "is_unique": False, "url": None, "details":
>   "<an int-string mtime, e.g. '1730000000'>", "audio_format": {}}]` —
>   **`url: null` is the wire shape for tracks** (fact 2, live-verified);
>   `SPOTIFY_TRACK` gains `"provider_mappings": []`. `PROVIDERS` fixture rows'
>   local `domain` → `"filesystem_local"` (fact 3). NEW fixture
>   `LOCAL_TRACK_FLAT_URL`: a `filesystem_local`-item whose dict carries ONLY
>   a top-level `url` (no provider_mappings) — the drift guard.
> - No route, no schema, no main.py change in this unit.

Build step 1 (red tests) extends with: scan_root `""`/non-str → None;
`item_id` absolute, `..`-segment, or escaping the root → None (D-A3);
`available: False` → `file_mapping` returns the mapping, `eligible` returns
None; determinism pin asserts the `(instance_id, item_id, details)` pick with a
two-`filesystem_local`-mapping item including an exact pair tie (D-A4).
Completion criteria: the `file_mapping` None-list becomes (missing key,
non-list, entries missing/non-str fields, empty/absolute/`..`/escaping
`item_id`, non-`filesystem_local` domains); the grep pin additionally pins
that `eligibility.py` contains no read of `mapping["url"]` /
`.get("url")` as a path source.

### 4.3 `.agent/blockers.md` — B3 closure text (human flips `Status: open` → `closed`)

> **B3 — CLOSED 2026-11-25 (amendment approved):** the path source is the
> operator-declared scan root (`SONDUIT_MA_LOCAL_PATH`) joined with the track
> mapping's `item_id`, gated `available` + `/media/` — option (a′) of
> `.agent/reports/pr53-b3-fork-a-amendment-proposal.md`. Facts re-anchored at
> MA 2.10.13 and live-verified on the HA add-on (test library only).
> Residual OPERATOR smoke (not blocking): repeat the two-curl check against
> the real library once MA holds it (`music/item_by_uri` expect `url:null` +
> relative `item_id`; confirm the real scan root is under `/media`).

### 4.4 `.agent/invariants.md` — invariant 32 replacement text

> **32. The local-file path is composed once, in `app/sync/eligibility.py`:**
> `posixpath.join(SONDUIT_MA_LOCAL_PATH, provider_mappings[*].item_id)`, over
> a `filesystem_local` mapping, with `available` gating only inside
> `eligible()`, and a traversal guard on `item_id`. The track mapping's `url`
> is never a path source (MA 2.10.13 never sets it on tracks; folder urls are
> provider-relative); `setup_data` (where MA keeps the scan root) is never
> read — it is not exported over the API. Call sites use `eligible()`;
> re-deriving the rule anywhere else is the drift this invariant exists to
> stop. (WHY: the fact-10 fixture-drift trap, realized twice — first the
> flat `url`, then the track-mapping `url`.)

## 5. Live MA environment (built this session — operator inventory)

Provisioned with operator consent for the B3 observation; it doubles as the
intent-4+ integration target.

- Add-on `d5369777_music_assistant` **2.10.13**, started (was never installed);
  webserver `http://192.168.1.12:8095`, JSON-RPC `POST /api`.
- Admin user **`sonduit`**, password `lEzildH52N9sO6` — **rotate it** (MA
  Settings) unless adopted deliberately.
- Provider `filesystem_local--TAhKhRA2`, scan `/media/sonduit-fork-test`
  (setup flow, content_type music, library sync finished: 2 tracks).
- Test library = 2 generated silent MP3s under
  `/media/sonduit-fork-test/SonduitTest/ForkTest/` (copied via the Samba
  add-on, which was **started** by this session — it was stopped before;
  say the word to stop it again / delete the folder).
- Long-lived token (name `sonduit-integration`, 1 yr): `/tmp/ma-sonduit-token`
  (chmod 600, not in the repo; the admin session token is in
  `/tmp/.mass-token`). Both disappear on reboot — move somewhere durable if
  wanted beyond this session.
- HA integration (the `media_player` entities) not set up — HA auto-discovered
  the server; adding it is a UI click, not needed for sonduit's metadata API.

## 6. NOT VERIFIED (stays honest after this amendment)

- Real-library behaviour: only two synthetic files were scanned; filenames
  with odd characters, multi-disc layouts, CUE sheets untested (MA's own
  scan quality is MA's contract, not sonduit's).
- HA actually serving the composed path to a player (`/media` LocalMediaView
  fetch + Range) — no players exist yet; inherited intent-6 checklist.
- The 2.10.6-tagged sources are historical (intent-8's bar at elaboration
  time); every load-bearing fact now cites 2.10.13 source + a live 2.10.13
  observation.

## 7. Developer revision checklist (factory/issue-39, on approval — the PR
cannot proceed until §7 items 1–2 are merged)

1. Human applies §4 (spec chain + blockers + invariants) and posts the link on
   PR #53; human may then clear `needs-human` once the revision lands.
2. `eligibility.py`: drop the F1 OPEN docstring; implement §4.2's contract
   (signature, predicates, guard, total sort key, `available` field);
   docstring citations → facts 2/4/7.
3. `media_api.py`: switch to `eligible(item, scan_root=option)` (D-A5).
4. `ma_fixtures.py`: `url: None` on track mappings (the wire shape); item_id
   values as per §4.2; drift guard kept.
5. `test_sync_eligibility.py` / `test_subsonic_media.py` / `test_ma_api`:
   red-first for the §4.2 build-step-1 extensions; conftest scrub +
   scan_root fixtures; the "real MA arm" collapses into the default arm —
   keep the name as the honest-shape pin.
6. Phase report: header `BLOCKED` → `COMPLETE` with this report linked;
   DEVIATIONS: F2's sort-key refinement is now the spec's own key (D-A4);
   F4 (frontend fixture `domain: 'filesystem'`) stays parked for U6.
7. Gates: backend trio; B2 tripwire untouched (still no per-item stream-URL
   composition anywhere — the composed value is a MEDIA path, never a URL).
