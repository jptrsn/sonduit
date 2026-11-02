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
created: 2026-11-02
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

# Subsonic API: Full Subsonic/OpenSubsonic-compatible Layer over the Existing Repos

## Problem

Spec §6.7 (LOCKED) promises a "full Subsonic API layer (not just 'compatible
endpoints')" to unlock mature third-party clients (Symfonium, Ultrasonic,
DSub), and FR-3.1 names the Subsonic surface for playlist fetching, catalog
queries, and the offline-download flow. Today those clients have nothing to
speak to: `/rest/*` does not exist.

The backlog's elaboration mandate: ground Subsonic/OpenSubsonic endpoint
behaviour, auth semantics, and error envelopes in **primary sources** (facts
below — docs-mcp `subsonic-api` and `opensubsonic` are indexed for this),
settle auth, the `/rest/*` vs Ingress duality (invariant 14), and which
surfaces are read-only over the existing repos.

**The hard collision (decided in session, Q1).** Subsonic clients play by
GET-ing `/rest/stream` and pull full files via `/rest/download` — expecting
audio bytes. MA 2.10.x has no per-item full-track URL (facts 9–10; invariant
18; B2) and invariant 9 (LOCKED) forbids sonduit serving audio bytes. What
**is** achievable: local-file items whose MA `url` is a path under HA's
`/media` 302 to Home Assistant's own authenticated media view (fact 11) —
HA serves the bytes, sonduit never touches them (invariant 9 literally
intact, §6.4 local-files-only respected, §6.7's offline-download promise
delivered for the common MA-add-on layout). Everything else answers an
honest failed envelope. This is a deliberate scope decision, not an
oversight; the streaming-provider playback gap stays delegated to the MA
queue (intent 5's seam).

## Solution

- **`app/subsonic/`** (new package): envelope/param/error layer (`envelope.py`),
  the four-method auth dependency (`auth.py`), deterministic id scheme
  (`ids.py`), query-time album/artist catalog views over `tracks`
  (`catalog.py`), the now-playing ring (`nowplaying.py`), and per-domain
  route modules (`system.py`, `catalog_api.py`, `annotation_api.py`,
  `playlists_api.py`, `media_api.py`) assembled by `router.py` — one
  FastAPI router whose paths all start `/rest`, so the Ingress middleware
  (invariant 14) gives bare+prefixed duality **by construction**, and every
  answer is a `subsonic-response` envelope (never sonduit's
  `{"error": …}` JSON, never a bare FastAPI 404 for a `/rest/*` path).
- **Read-only by design**: catalog/search/albums/artists/playlists are
  SELECTs over the existing `tracks` / `user_ratings` / `playlists` /
  `playlist_items` tables and the frozen `app/db/playlists` repos — the
  backlog's "read-only over the existing repos" constraint. The only
  **writes** are the sanctioned ones: `user_ratings` (setRating/star —
  invariant 6), `playlists`/`playlist_items` (the D5 trigger-(a) path via
  the repos), and play-count/last-played (scrobble → `update_playback_stats`,
  invariant 2's (c)-trigger). Browsing never writes `tracks` (invariant 2).
- **Schema v4** `subsonic_credentials` (per-user Subsonic identity:
  username + recoverable password secret + hashed API keys) and **schema v5**
  `user_ratings.starred_at` — with the `migrate()` version-guarded
  `MIGRATIONS` mechanism the column-add requires.
- **Media retrieval** (the Q1 decision): `getCoverArt` 302 → the row's MA
  artwork URL; `stream`/`download` resolve `music/item_by_uri` **once** per
  item (invariant 8), and 302 `/media/…` paths to the **HA-signed URL**
  returned by the WS `media_source/resolve_media` command over the existing
  `ha_listener` connection (fact 11) — otherwise error 0 with a plain
  message. Zero audio bytes through sonduit
  (invariant 9), zero licensed-stream downloads (invariant 12).
- **No frontend** — Subsonic is a machine API; credentials are
  operator-provisioned via HA app options (invariant 20's existing consumer;
  per-user credential management is intent 9's user UI).
- **Zero new dependencies** (stdlib `hashlib` for md5/sha256; httpx,
  FastAPI, Pydantic already present).

## US/FR mapping

| Story / requirement | Unit(s) | How |
|---|---|---|
| §6.7 full Subsonic layer (LOCKED) | U1–U5 | `/rest/*` surface over both spec families (ID3 + legacy), OpenSubsonic fields + `getOpenSubsonicExtensions` declaring `formPost` + `apiKeyAuthentication` |
| FR-3.1 (Subsonic endpoints for playlist fetch / catalog queries) | U2–U4 | read-only catalog/search/playlist surfaces over the frozen repos |
| FR-3.1 / §6.7 (offline file sync manifests — Subsonic download half) | U5 | `stream`/`download` 302 to HA's media view for `/media` local files; licensed streams and non-`/media` paths answered honestly (invariants 9/12) |
| §6.3 seam | — | **not consumed here**: the plan seam returns `stream_url: null` (fact 9), so Subsonic media retrieval resolves file paths directly; the queue flow is not a per-item URL source (intent-5 fact 5 is inherited, not re-derived) |
| US-04 / invariant 6 (per-user ratings) | U3 | `setRating`/star are per-user against `user_ratings`; Subsonic 1–5 ⇄ stored 0–100 (`×20`, 0 = unrated) |
| US-05/06 + invariant 2 | U2–U4 | catalog reads never write `tracks`; playlist adds go through `get_or_insert_track`; scrobble is the (c)-trigger |
| US-09 (playback metrics) | U3 | `scrobble` → `update_playback_stats` + `getNowPlaying`; **not** invariant 13's parked Last.fm ingestion (own-client events, documented boundary) |
| US-01 (provider scope, invariant 19) | U2–U5 | the catalog is the lazy-indexed `tracks` rows — scope was enforced at indexing time; no MA browse/search is re-exposed under `/rest`, so 19 has nothing new to enforce |
| US-10 (mobile clients via dedicated APIs) | U1–U5 | third-party clients are US-10's audience; identity is the credential's `user_id` |
| NFR-1 (lightweight) | U2, U3 | catalog/search are pure SQLite reads (zero MA calls on the metadata paths) |
| Invariants 10/14 (Ingress) | U1 | `/rest` rides the existing prefix-stripping middleware; pinned by duality tests |

## Verified external facts

Verified 2026-11-02. The Subsonic/OpenSubsonic pages are indexed in docs-mcp
as `subsonic-api` and `opensubsonic` (review grounding — same pattern as
`music-assistant` for intent 5). Fixture-vs-spec drift is a finding; cite
the fact number.

1. **Endpoint model + common parameters** (subsonic.org/pages/api.jsp):
   methods at `/rest/{method}` (`.view` suffix accepted); required for every
   call `u`, `v` (client protocol version), `c` (client name); `p` XOR
   (`t`+`s`); `f` = `xml` (default) | `json` | `jsonp` (with `callback`).
   Errors: `status="failed"` + `{code, message}`; codes `0,10,20,30,40,41,
   50,60,70` defined; 5.3-era servers speak REST API **1.16.1** (6.1.4).
2. **Auth semantics** (same page + OpenSubsonic API Reference): `p` is
   clear text or hex-encoded `enc:<hex-of-utf8-bytes>`; token auth sends
   `t = md5(password + salt)` as **lowercase hex**, `s` = random salt
   (≥6 chars recommended — the server does not enforce length). UTF-8 over
   the concatenation. Token auth therefore **requires the server to hold
   the password recoverably** (the OS risk-model statement is explicit) —
   this is why `subsonic_credentials` stores the secret reversibly for the
   password path while API keys are stored hashed.
3. **OpenSubsonic envelope + errors** (opensubsonic `api-reference.md`,
   repo `opensubsonic/open-subsonic-api@master`, site `docs/api-reference/`):
   success payload
   `{"subsonic-response": {"status":"ok","version":"1.16.1","type":"sonduit",
   "serverVersion":…,"openSubsonic":true,"serverUrl":…}}` — `type`,
   `serverVersion`, `openSubsonic`, `serverUrl` are OS additions
   (`serverUrl` absolute with scheme+port, **no trailing slash**); failure
   adds `{"error": {"code","message","helpUrl"}}`; new codes `42` (auth
   method unsupported), `43` (multiple conflicting auth mechanisms), `44`
   (invalid API key); `41` means "token auth not supported" regardless of
   the LDAP wording.
4. **API key extension** (`Extensions/apiKeyAuth.md`, OS v1): `apiKey`
   query param **only** — `u` must not be present with it (else `43`);
   keys are server-generated, never user-supplied-as-password, do not
   expire, and must be revocable; the extension name returned by
   `getOpenSubsonicExtensions` is `apiKeyAuthentication`.
5. **formPost extension** (`Extensions/formPost.md`, OS v1):
   `application/x-www-form-urlencoded` POST bodies carry the method
   arguments; extension name `formPost`.
6. **Required payload fields** (opensubsonic `Responses/*.md` + the built
   `openapi.json`): `Child` requires `{id, isDir, title}`; `AlbumID3`
   requires `{id, name, songCount, duration, created}`; `ArtistID3`
   requires `{id, name}`; `playlist` requires `{id, name, songCount,
   duration, created, changed}`; `OpenSubsonicExtension` requires
   `{name, versions:[int]}`. Every OpenSubsonic-added field is optional,
   but a supported field **must** be returned with an empty/default value
   when the DB lacks it. `Child.mediaType` (`song|album|artist`) is
   required *if `musicBrainzId` is returned* — sonduit returns MB ids, so
   mediaType is emitted. `playlist.readonly` (OS) is the field smart
   playlists set.
7. **Media retrieval clarifications** (`Endpoints/stream.md`,
   `download.md`, `getcoverart.md`): `stream` returns binary on success
   (error documents are `text/xml`); **OS: accessing `stream` must not
   count as a play** — `scrobble` is the counter; `download` = original
   bytes, no transcoding; OS clarifies `getCoverArt.id` is a **coverArt
   id** (not an entity id).
8. **Annotation/list parameters** (subsonic.org + `Endpoints/scrobble.md`,
   `setrating.md`, `star.md`, `getstarred2.md`, `getalbumlist2.md`):
   `scrobble` takes repeated `id` (+`time` ms) and `submission` (default
   **true**; false = now-playing report); `setRating` takes `id` +
   `rating` **0–5 inclusive, 0 removes**; `star`/`unstar` take repeated
   `id`/`albumId`/`artistId`; `getAlbumList2` `type ∈ {random, newest,
   highest, frequent, recent, starred, alphabeticalByName,
   alphabeticalByArtist, byYear, byGenre}` with `size` (default 10, max
   500) + `offset`; `byYear` requires `fromYear`+`toYear`, `byGenre`
   requires `genre`; legacy vs ID3 families are distinct sets
   (`getIndexes`/`getMusicDirectory`/`getAlbumList`/`search`/`getStarred`
   vs `getArtists`/`getArtist`/`getAlbum`/`search3`/`getStarred2`).
9. **MA has no per-item full-track HTTP route** (MA 2.10.6 source, tag
   `2.10.6`): the webserver's complete route table is `GET /preview`,
   `POST /api`, `/api-docs*` (`controllers/webserver/controller.py:327–341`);
   the stream server's static routes are `/flow/…`, `/single/…`,
   `/source/…`, `/command/….mp3`, `/announcement/…` — every queue route
   404s unless the URL's `session_id` equals the queue's **live** session
   (`controllers/streams/controller.py:521–545`); `get_preview_stream`
   serves "a **30 seconds preview audioclip**" (docstring, same file
   line 1711; the webserver's `PREVIEW_TOKEN_TTL = 60` is the token TTL,
   `controllers/webserver/controller.py:109–113`). Command API: 0 of 186
   commands return a full-track URL per (provider, item); `StreamDetails.
   path`/`queue_session_id` are `serialize="omit"` (invariant 18, B2,
   intent-5 facts 4/5/7 — inherited, not re-derived).
10. **File-provider items carry a filesystem path, not a URL** (MA 2.10.6
    `providers/filesystem_local/__init__.py` — items are constructed with
    `url=<album_dir>`/track paths, e.g. `url=artist_path` at line 2733,
    `url=album_dir` at 3266): `music/item_by_uri` returns that raw dict
    (the U1-of-intent-5 client already passes it through unchanged), so
    sonduit can learn a local file's path — but a path is only fetchable
    by something that can read the filesystem.
11. **Home Assistant serves `/media` files itself, and the only external-
    client fetch path is a **signed URL** (core `2025.10.2`; **corrected
    2026-11-02 from the `?token=` query-auth claim in the original
    contract** — the orchestrator verified the source below before U5 was
    briefed):** `LocalMediaView` at `GET /media/{source_dir_id}/{location:
    .*}` (`media_source/local_source.py:277–334`, registered via
    `media_source/__init__.py` `_process_media_source_platform`;
    `LocalSource(hass, "media_source", "My media", hass.config.media_dirs,
    "/media")` at lines 47–52) is a `HomeAssistantView` with the default
    `requires_auth=True` (`helpers/http.py:60` gates on
    `KEY_AUTHENTICATED`), which `components/http/auth.py`'s
    `auth_middleware` (lines 211–244) sets **only** for `Authorization:
    Bearer` or a signed request (`async_validate_signed_request`,
    `?sign=` + `iss`/`exp` claims) — **there is no `?token=` query auth**;
    GET returns `aiohttp.web.FileResponse` (Range-capable); `source_dir_id`
    must be a key of `hass.config.media_dirs` (default `local`). The
    canonical way HA hands `/media/` files to third-party players is the
    WS command **`media_source/resolve_media`** (`media_source/http.py`):
    it resolves `media-source://media_source/<source_dir_id>/<location>`
    and returns `media_player.browse_media.async_process_play_media_url`'
    output — an **absolute signed URL** (`get_url(hass)` +
    `http.auth.async_sign_path`; `expires` defaults to
    `CONTENT_AUTH_EXPIRY_TIME = 3600 * 24`, `media_player/const.py:15`;
    the HA frontend caches resolved URLs for 23 h with the comment
    "Resolved URLs are signed and valid for 24 hours", `frontend/src/data/
    media_source.ts`). This is the Q1 redirect target — **HA** serves
    bytes, and sonduit obtains the URL through its existing
    `ha_listener` WS connection; sonduit never serves bytes (invariant 9).
12. **`getScanStatus`/`getLicense`/`getUser` shapes** (opensubsonic
    `Endpoints/getscanstatus.md`, `Responses/user.md`, subsonic.org
    `getLicense`): `scanStatus` = `{scanning: bool, count: int}`;
    `user` = role booleans (`scrobblingEnabled`, `adminRole`,
    `settingsRole`, `downloadRole`, `uploadRole`, `playlistRole`,
    `coverArtRole`, `commentRole`, `podcastRole`, `streamRole`,
    `jukeboxRole`, `shareRole`) + `username`/`email`/`folder[]`; clients
    gate features on these roles, and legacy clients (DSub-era) refuse to
    run against an unlicensed server, so `getLicense` answers a valid
    license unconditionally.

## Design decisions

Locked in the attended elaboration session of 2026-11-02 (the six question
forks were each decided by the human — Q1 audio, Q2 auth, Q3 stars, Q4
formats, Q5 legacy family, Q6 cover art; the mechanical consequences are
recorded as sub-decisions of those with their reasoning).

**D1 (human Q4) — JSON + JSONP only; envelope-only errors; HTTP 200.**
`f=json` and `f=jsonp` (with `callback=`) are served; `f=xml` answers error
code 0 `"XML output not supported"` (accepted deviation: every named client
— Symfonium, Ultrasonic, DSub, feishin — speaks JSON; XML doubles every
payload shape and test for zero named-client benefit). **Absent `f` is
treated as `json`** (the spec default is xml; no real client omits `f` —
recorded so the deviation is deliberate, not silent). Every `/rest/*`
failure — auth, validation, unknown method — is a `subsonic-response`
failed envelope at **HTTP 200** (Subsonic convention: clients read the
envelope, not the status; the sole exception is an unknown method, which
carries HTTP 404 + error-0 envelope). Implementation: `SubsonicError(code,
message)` raised by routes, answered by a handler registered for that
**specific class** (invariant 23); no app-level base-class handler;
`/rest` routes read the merged query+form params manually (repeated params
supported) and never rely on FastAPI query validation (a FastAPI 422 would
break the envelope contract — `router.py`'s catch-all guarantees no
`/rest/*` path escapes into the static mount or the sonduit JSON error
model). WHY: the spec's error model is envelope-semantic; client
compatibility is the intent's whole point.

**D2 (human Q2) — four-method auth over schema v4 `subsonic_credentials`;
operator-provisioned.** `subsonic_credentials(user_id TEXT NOT NULL,
username TEXT NOT NULL UNIQUE, password_secret TEXT NOT NULL, api_key_hash
TEXT NULL, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)` —
one row per user; verified per fact 2: `p` clear/`enc:`-hex, `t`/`s`
(`md5(password_secret + s)` compared case-insensitively against lowercase
hex), `apiKey` (sha256 hexdigest equality against `api_key_hash`; **`u`
with `apiKey` → 43**; bad key → **44**; token params unsupported never
happen here so 41 is unreachable-but-implemented for envelope honesty; any
other unsupported mechanism → 42, also defensive-only; **multiple
mechanisms in one request → 43**; none → 40). Missing `v`/`c`/`u` (or
`apiKey`) → 10. WHY the recoverable secret: token auth is
`md5(password+salt)` — verification is impossible from a hash alone (fact
2; the OS risk model says so) — accepted in-session with the home-server
threat model documented in the column docstring; API keys (the OS-preferred
path) are hashed. Credentials are bootstrapped **at startup from HA app
options** `SUBSONIC_USERNAME`/`SUBSONIC_PASSWORD`/`SUBSONIC_API_KEYS`
(comma-separated, operator-generated ≥32 chars, hashed at rest) applied as
env by the invariant-20 entrypoint — upserted for `user_id =
DEFAULT_USER_ID`; empty/absent options insert nothing and every `/rest` call
answers 40 (Subsonic is off until configured; never blocks app start, the
unit-03-criterion-6 resilience shape). `getOpenSubsonicExtensions` declares
`formPost` v1 and `apiKeyAuthentication` v1 (facts 4–5). Rejected: apiKey-
only (breaks DSub/Ultrasonic, contradicting §6.7's client list) and a
shared-options-only model (no per-user identity, dead-ends intent 9).

**D3 (human Q2 corollary) — identity is the credential, never a header.**
`/rest` resolves `user_id` from the authenticated credential row — the
*same* `user_id` namespace as invariant 7 (Ingress/SPA requests keep their
header→default resolution; `X-Remote-User-Id` is **never** consulted under
`/rest`). The bootstrapped credential maps to `DEFAULT_USER_ID` ("default"),
so a single-user install sees its SPA playlists/ratings in Subsonic clients
and vice versa. `getUser` returns fixed roles from fact 12's table —
`streamRole/downloadRole/playlistRole/commentRole/scrobblingEnabled/
settingsRole: true`, `adminRole/uploadRole/coverArtRole/podcastRole/
jukeboxRole/shareRole: false`, `folder: [1]` — matching what sonduit
actually serves. WHY: invariant 25's lesson (identity is proxy input, not
client input) generalises: for third-party clients the credential is the
identity, and reading a header here would make ownership forgeable.

**D4 — deterministic opaque ids + query-time collapse (invariant 4's
model, read-only).** `app/subsonic/ids.py` freezes: song
`tr-<tracks.id>`; album `al-<sha1(normalize(album) + "|" +
normalize(first_seen_artist))[:16]>`, or `al-mb-<mb_album_id>` when present;
artist `ar-…` over `(first_seen_artist, mb_artist_id)`. `normalize` =
strip, collapse internal whitespace, casefold (the same family as
intent-1's dedup key — album/artist collapse across providers by MB id
first, else normalized names; rows themselves are **never** merged).
coverArt ids `ca-al-…`, `ca-ar-…`, `ca-tr-…` map back to `artwork_url`
(album: its lowest-positioned member's row; artist: first album's) — and
`getCoverArt` takes **coverArt ids only** (fact 7). One static music folder
(`getMusicFolders` → `[{id: 1, name: "Sonduit"}]`; every `musicFolderId`
param is accepted and ignored). No storage changes for the model: albums/
artists are GROUP-BY views (D5's `catalog.py`). WHY: Subsonic ids are
opaque strings; determinism (stable across queries/restarts, no new
tables) is what keeps the read-only promise and stable client caches.
Rejected: storing album/artist entities (a fourth table family to migrate
and sync, for a purely derived projection).

**D5 — the catalog is the lazy-indexed `tracks` rows; honest field
emptiness.** `catalog.py` (raw SQL over `app.db.Database`, the
`providers/scope.py` precedent — no new `app/db` module) exposes album /
artist / indexes / directory / list-type queries. Fields with no `tracks`
column (year, genre, track/disc number, size, bitrate, suffix) are
**omitted** (all optional per fact 6) rather than fabricated; `created` =
`MIN(date_added)` over the album's rows (lexicographic order = chronological
per invariant 16 — an album's "added" is when its first row was lazy-
inserted); `userRating` = per-user `round(rating/20)` where non-zero;
`starred`/`played` from the new `starred_at` / existing `last_played`.
`getAlbumList`/`getAlbumList2` serve `alphabeticalByName`,
`alphabeticalByArtist`, `newest` (album `created` DESC, id DESC),
`frequent` (Σ `play_count` DESC), `highest` (Σ `userRating` DESC over the
user's rated rows), `random` (`ORDER BY RANDOM()`, stable within one
call's rows); `starred`/`recent`/`byYear`/`byGenre` answer **error 0**
(the data does not exist — `recent` would need per-item last-played at
album level, `byYear`/`byGenre` need columns we lack; empty-but-wrong was
rejected as the worse lie). `getGenres` → `{genre: []}`,
`getSongsByGenre` → `{song: []}` (fact 6's empty-value rule),
`getRandomSongs` filters what it can (genre/year → error 0 when supplied).
`size` clamps to [1, 500] (fact 8's max); `size=0` → empty list + total.
WHY: invariant 2 — browsing never writes; lazy indexing means Subsonic
sees the curated subset, which is the product's stated philosophy (US-05).
The catalog answers are **zero-MA-call paths** (NFR-1), asserted in tests.

**D6 (human Q3) — stars are real state: schema v5 `user_ratings.
starred_at`.** `star` stamps `starred_at = now_utc()` (invariant 16) on
song ids; `unstar` clears it; album/artist star → error 0 (no storage —
partial support beats false data); `getStarred2` → `{starred2: {song:
[…starred_at NOT NULL…], album: [], artist: []}}`, legacy `getStarred`
the same rows in Child shape. `setRating(id, 0–5)` writes
`user_ratings.rating = rating × 20` (0 clears to 0 — the same stored value
the SPA's PUT writes; **not** the star column — star and rating stay
separate per fact 8 and the human's decision). `scrobble`: repeated
`id` (+`time` ms, accepted but ignored — the stamp is `now_utc()` per
invariant 16's single-stamper rule, recorded as a deviation);
`submission` default true → `update_playback_stats(db, id, "played")` —
**invariant 2's (c)-trigger** (own-client playback events; invariant 13's
park is *external* Last.fm ingestion — this is the documented boundary
raised in this session, and the test suite cites it); unknown id → 70.
`submission=false` → a module-level bounded ring (`maxlen 100`,
`username` + Child + minutesAgo) feeding `getNowPlaying`. Stream/download
access never touches counters (fact 7's OS rule — structurally true: they
are redirects/errors). WHY: the lossy alternatives (star=rating-100) would
silently break the frozen 0–100 contract (invariant 28's mapping) — the
human chose honesty.

**D7 — playlist endpoints over the frozen repos, smart = `readonly`.**
`app/subsonic/playlists_api.py` calls **only** the `app/db/playlists`
public surface (`list_playlists`/`get_playlist`/`create_playlist`/
`add_items`/`remove_item`/`delete_playlist`) — zero rule-compiler or
trigger-(a) duplication (the invariant-23/frozen-D7 discipline):
`getPlaylists` (owner-scoped; `username` param for another user → 50,
nobody has `adminRole`), `getPlaylist` → playlistWithSongs (entries from
`get_items`, positions preserved; **smart rows set `readonly: true`**
(fact 6) and `entry` is the compiler's result — membership flows through
the frozen path), `createPlaylist(name, songId*)` → static via
`create_playlist(items=[row projections…])` (trigger (a)), returns
playlistWithSongs (1.14 behaviour); `updatePlaylist(playlistId, name?,
songIdToAdd*, songIndexToRemove*)` — static only: removals applied
**descending by index** then additions (the spec leaves order
unconstrained; documented choice), `comment`/`public` accepted-and-ignored
(no columns — honest no-op, recorded), smart → error 0 (the `readonly`
truth); `deletePlaylist(id)` both kinds (owner-scoped; memberships cascade
— matching the existing API's semantics). `PlaylistNotFound` → 70; repo
`ValueError`/`PlaylistKindError` → 0 with the repo's message. `duration` =
Σ member `duration` (NULL→0); `created`/`changed` = stored ISO TEXT. WHY:
every invariant the playlist engine locked (5/17's transactions, (a)-
trigger, owner scoping with no existence leak) transfers for free.

**D8 (human Q1+Q6) — media retrieval is redirects, never bytes.**
`getCoverArt(coverArtId, size? ignored)` → 302 to the row's `artwork_url`
(fact 7's id semantics); missing/unresolvable → 70.
`stream`/`download(id)`: id must be a `tr-` song whose row exists (else
70); resolve `ma.get_item_by_uri(uri)` **once** (invariant 8; the
existing typed method, 404→None → 70), cached in-process (bounded dict,
≤256 entries — paths don't churn within a session; a documented cache so
client seeking storms don't hit MA per request). If the item dict's `url`
(fact 10) starts with `/media/` → derive the media-source id
(`media-source://media_source/<everything after /media/>` — the path
split is HA's own `{source_dir_id}/{location}` convention, fact 11) and
call the WS command `media_source/resolve_media` with it over the
**existing** `app.state.ha_listener` connection (fact 11 — the same
authenticated WS `HAEventListener` already built for invariant-15's
state tracking; no new connection, no token in any URL) → **302** to the
returned signed `url` verbatim. The resolved signed URLs are cached
alongside the item (TTL well under HA's 24 h default expiry — an hour
is the pinned default; the HA frontend itself caches 23 h — so no
re-resolve per seeking request). If `ha_listener` is `None` (no
resolvable HA token, invariant 21) → the error-0 path with
`"Home Assistant is not connected — file playback requires it"` plus
`helpUrl`. **Anything else** (other local paths, `smb://`/`nfs://` URIs,
streaming-provider items with no path) →
error 0: `"this file is not served by Home Assistant — playback of this
item is delegated to Music Assistant"` plus `helpUrl` (fact 3's field) —
never a silent 200, never proxied bytes (invariant 9 literal, invariants
12/§6.4: no licensed-stream serving). Reaching the signed URL's host is
HA's own `get_url(hass)` resolution (the instance's configured URL) —
**no new `HAConfig.base_url` field and no `HA_BASE_URL` config option**
(the original contract's token-in-URL design was verified broken against
HA core 2025.10.2 before briefing — see fact 11; the human re-approved
this signed-URL flow 2026-11-02). MockMA gains `"url"` keys on the
file-provider fixture items (`/media/local/…` for the happy path, a
non-`/media` path + a streaming-provider item for the honest paths) —
existing fixtures' behaviour otherwise frozen (the whole suite green is
the regression criterion). `HAEventListener` gains a public
request/response `call(message)` (the existing private `_call` generalized
for concurrent request-path use — id-correlated pending table, safe
while the subscribe loop runs); `backend/tests/ha_ws_mock.py` answers
`media_source/resolve_media`. Rejected in-session: MA serving files
(physically impossible for full tracks — facts 9/10, recorded so no
future session re-litigates it), byte-proxying by sonduit (invariant 9 +
D8-scope), redirect to the 30s preview (a lie), and `?token=` query auth
on `/media/` (does not exist in HA core 2025.10.2 — verified from
`http/auth.py` before U5 briefing, recorded so no future session
re-litigates it).

**D9 — excluded surfaces: registered-unknown answers error 0.** Not
implemented (explicit non-goals): the last.fm-backed info endpoints
(`getArtistInfo*`, `getAlbumInfo*`, `getSimilarSongs*`, `getTopSongs`),
podcasts, jukebox, chat, shares, user management (`createUser` etc. —
`adminRole:false` and no user CRUD until intent 9), bookmarks/playqueues,
videos/`hls`/captions, lyrics (a parked item), transcoding extensions,
`startScan` (error 0 — scanning is MA's), `getAvatar` (error 70 — no
avatars), `changePassword`. `router.py`'s catch-all (registered **last**
in the parent router so concrete routes win) answers every unmatched
`/rest/*` path — excluded or typo'd — with HTTP 404 + error-0 envelope
`"Unknown OpenSubsonic API call"`. Tests pin representative exclusions
(`jukeboxControl`, `getPodcasts`, `createUser`, `getLyrics`, `startScan`)
and the two-claim rule applies: the negative tests share the harness
that observes a registered route on the same router.

**D10 — versioning.** Server always answers `version: "1.16.1"` (fact 1:
the newest 1.x; Subsonic compatibility = same major, client minor ≤
server's, so every 1.x client is accepted); the client's `v` is required
(10 when missing) but otherwise not gated (a 2.0 client would be out of
protocol entirely). `type: "sonduit"`, `serverVersion` = the FastAPI
app version (`1.0.0`), `openSubsonic: true`, `serverUrl` composed per
fact 3 from the **request**: `{scheme}://{host}{ingress_path}` (scheme
from `X-Forwarded-Proto` else the request URL's; host from `X-Forwarded-
Host` else `Host`; ingress prefix from `request.state.ingress_path` —
invariant 14's single source) with no trailing slash. WHY: clients build
media URLs from `serverUrl`; composing it wrong under an Ingress prefix
reproduces the exact bug class invariants 10/14 exist for.

**D11 — unit decomposition (five serial backend units; U1 tdd).**
U1 `unit-01-rest-envelope-auth` (envelope/error/params/auth/credentials/
schema v4/`migrate()` MIGRATIONS/system routes/duality/JSONP/formPost) →
U2 `unit-02-rest-catalog` (ids + catalog views + both browse families +
album lists) → U3 `unit-03-rest-annotation` (search family + star/rating/
scrobble/now-playing + schema v5) → U4 `unit-04-rest-playlists` (the five
playlist endpoints) → U5 `unit-05-rest-media` (coverArt + stream/download
redirects + `HAEventListener.call` + signed-URL resolve via
`media_source/resolve_media` + MockMA url keys + ha_ws_mock extension). Each
unit owns its route module + its test file + one `include_router` line in
`router.py`; build steps are the sub-agent granularity (frozen contracts
quoted verbatim, small file-ownership lists, gates after every step).
U1 is tdd: its envelope/auth tests are the contract U2–U5 build against
(the intent-4-U6 / intent-5-U1 precedent).

**D12 — scope guards (accepted in session).** (1) No new dependencies
backend or frontend (AGENTS.md ask rule — none to ask while this holds;
`hashlib`/`json` are stdlib). (2) No frontend work; credential **UI**
management is intent 9. (3) No XML (human Q4). (4) No last.fm, no podcast/
jukebox/chat/share/user-admin/bookmark/playqueue/video/lyrics/transcode
surfaces (D9). (5) No audio bytes through sonduit, ever (invariant 9);
no licensed-stream serving (invariant 12). (6) No container verification
expected (no Dockerfile change; `app/config.yaml` option additions are
Supervisor-parsed config — container smoke stays manual (human) per the
tests-only policy). (7) The backlog's carried items (the `shuffle:false`
spec question, B2's open status) are untouched here.

## Domain model

### `app/subsonic/` (new)

- `envelope.py` — `SubsonicError(code, message, help_url=None)`,
  `ok(request, payload)` → JSONResponse (JSONP-wrapped when `f=jsonp`),
  `params(request)` → merged query+form dict (last-value-wins for scalars,
  `getlist` for repeated), `require(params, *names)` → 10.
- `auth.py` — `authenticate(request, db) -> Credential` (the four-method
  resolution + error codes of D2; constant-time compare for the token/hash
  checks via `hmac.compare_digest`).
- `ids.py` — `normalize`, `album_id`/`artist_id`, `song_id`, coverArt id
  builders/resolvers, `parse_song_id` (→ int or raise 70).
- `catalog.py` — `album_rows`, `artist_rows`, `albums_of_artist`,
  `songs_of_album`, `artists_index`, `list_type(...)` (the D5 read set;
  raw SQL with the user's rating/star joins parameterised by `user_id`).
- `nowplaying.py` — the bounded ring (`report(user, child)`,
  `entries(now)`).
- `system.py`, `catalog_api.py`, `annotation_api.py`, `playlists_api.py`,
  `media_api.py` — route modules, each exposing `router`; every handler
  starts with `cred = authenticate(...)` (except `getOpenSubsonic
  Extensions`/`ping` semantics per fact 1 — auth is **not** exempt:
  even `ping` validates, matching how real servers answer 40).
- `router.py` — parent `APIRouter`; each unit adds exactly one
  `include_router` line **before** the catch-all; `register_subsonic_error
  _handlers(application)` for the specific `SubsonicError` class.

### `app/db/subsonic_credentials.py` (new, U1)

`upsert_bootstrap(user_id, username, password, api_keys)`,
`get_by_username` (case-insensitive), `get_by_api_key(key)` (sha256
lookup), row shape `{user_id, username, password_secret, api_key_hash, …}`.
`app/db/schema.py`: `MIGRATIONS` tuple `((4, [CREATE TABLE
subsonic_credentials…]), (5, [PRAGMA-guarded ALTER user_ratings ADD
starred_at]))`; `Database.migrate()` applies each migration whose version
row is absent, then the base statements (idempotent as today;
`test_db_migrate.py` extended for both versions + the second-run no-op).

### Data gaps (rendered, not hidden)

- Albums: no year/genre/track numbers → fields omitted (D5); byYear/
  byGenre/recent/starred album-list types error 0.
- Subsonic sees only lazy-indexed rows (the curated subset) — browsing a
  provider from a Subsonic client is out of scope (the SPA owns MA browse).
- `stream`/`download` serve only files under HA's `/media`; SMB/NFS
  layouts and streaming providers honestly error (D8; a mounted-share
  variant is the spec-change-adjacent future, not this intent).
- Token-auth secrets are stored recoverably (fact 2's consequence, human-
  accepted for the home-server model); API keys are the hashed path.
- The `serverUrl` host is only as good as the client's `Host` header;
  behind proxies the operator's Ingress/proxy shape decides
  reachability (NOT-VERIFIED against a real reverse proxy). Likewise the
  signed media URLs' host is HA's own `get_url(hass)` resolution — its
  reachability from a client on the LAN is operator config, not sonduit's
  (NOT-VERIFIED in tests).

## Success criteria

- [ ] `GET /api/../rest/ping` style — every new `/rest` endpoint answers
      identically **bare and under `X-Ingress-Path: /api/sonduit`**
      (prefix-stripped path + `serverUrl` composition per D10 pinned)
      (pytest, invariants 10/14).
- [ ] Auth matrix observed: `p` clear, `p=enc:<hex>`, `t=md5(secret+s)`
      (lowercase hex compare), `apiKey` (43 when `u` also present, 44
      unknown key, 43 multi-method, 40 none, 10 missing `v`/`c`/`u`);
      wrong password/token → 40 (pytest; D2/facts 2–4).
- [ ] Envelope contract: success carries the fact-3 OS fields; failure
      carries `{code,message}` at HTTP 200 (unknown method: HTTP 404);
      `f=xml` → error 0; `f=jsonp&callback=x` wraps; **every** `/rest/*`
      path — including typos and D9 exclusions — yields a subsonic
      envelope, never FastAPI JSON/HTML (pytest, D1/D9 + two-claim
      negative controls).
- [ ] `getOpenSubsonicExtensions` lists `formPost` and
      `apiKeyAuthentication` (each `{name, versions:[1]}`, fact 6);
      `POST` urlencoded body carries args (formPost observed);
      `getUser` returns the D3 role table; `getScanStatus` →
      `{scanning:false, count:<tracks total>}`; `getLicense` valid (facts
      1–5, 12) (pytest).
- [ ] Credentials bootstrap from env options (upsert idempotent, absent →
      nothing inserted → all `/rest` 40s, never blocks start); schema v4
      lands via `MIGRATIONS`, second `migrate()` is a no-op
      (`test_db_migrate.py`) (pytest).
- [ ] Catalog (U2): `getArtists/getArtist/getAlbum` (ID3) and
      `getIndexes/getMusicDirectory/getAlbumList` (legacy) over seeded
      rows agree on ids (D4 determinism pinned: same inputs → same
      `al-`/`ar-` ids across calls, MB-id-preferred collapse per invariant
      4); `getAlbumList2` alphabetical/newest/frequent/highest/random
      orders verified against fixture data; unsupported list types +
      `getGenres`/`getSongsByGenre` follow D5; zero-MA-call assertion on
      every catalog path (tests/ma_fixtures command log empty); reads
      never write `tracks` (byte-identical row dumps pre/post) (pytest,
      invariants 2/4/16).
- [ ] Annotation (U3): `search3`/`search2`/`search` return the wrapper
      shapes with artist/album/song partitions + paging counts; `setRating`
      0–5 → stored `×20` observed at `user_ratings` (and SPA parity: the
      same row reads back through `GET /api/tracks`); `star/unstar/
      getStarred2` flip `starred_at` (schema v5) and never touch `rating`;
      `scrobble` (submission default true) increments `play_count` +
      stamps `last_played` via the (c)-trigger — cited invariant 2/13
      boundary; `submission=false` feeds `getNowPlaying` minutesAgo
      ordering (pytest).
- [ ] Playlists (U4): `getPlaylists` owner-scoped (foreign → not listed,
      no existence leak); `getPlaylist` smart entry == the frozen
      `get_items` output and sets `readonly: true`; `createPlaylist` +
      `songId` triggers lazy insertion (row + `date_added` stamped exactly
      once, invariant 3); `updatePlaylist` add/remove positions correct
      (removals-then-additions); smart mutation → error 0;
      `deletePlaylist` cascades memberships, rows survive (pytest,
      invariants 2/6/17 via the repos).
- [ ] Media (U5): `getCoverArt(ca-tr-…)` → 302 to the row's `artwork_url`,
      unknown → 70; `stream`/`download` for a `/media/local/…` file item →
      the WS `media_source/resolve_media` request carries
      `media_content_id == media-source://media_source/local/<fixture
      path>` and the 302 `Location` is byte-identical to MockHA's returned
      signed `url` (no token/query of sonduit's own; exactly one
      `music/item_by_uri` AND one resolve call per item — both cached on
      the second request, TTL observed before re-resolve); `ha_listener`
      `None` → error 0 "not connected" message; non-`/media` path,
      `smb://`-style URI, streaming-provider item, unknown id → error 0/70
      per D8; **no byte bodies anywhere**; counters unchanged by stream
      access (fact 7) (pytest, MockMA + ha_ws_mock + invariants 8/9/12).
- [ ] `HAEventListener.call(message)` public: id-correlated request/
      response observed alongside the running subscribe loop (state_
      changed events still delivered during a call), error replies raise
      `HACommandError` (`test_ha_listener.py`); `HAConfig`/`app/config.yaml`
      gain **only** the `SUBSONIC_*` options — `HAConfig` untouched
      (`test_ha_config.py` green unmodified; container/Supervisor parse
      remains manual (human)).
- [ ] All quality gates green on the builder's own runs: the three
      backend gates for every unit (no frontend change in any unit —
      `frontend/` untouched, so the four frontend gates are N/A per unit
      and the full seven run once at intent close).
- [ ] Container checks: none expected (no Dockerfile change); any
      appearance is manual (human) per the tests-only device policy,
      recorded in the report.

## Context

- Spec: §6.7 (LOCKED — this intent is its implementation, with the audio
  honesty of D8 recorded against §6.7's offline-download clause), FR-3.1,
  §6.1 (user_id namespace shared with invariant 7), §6.4 (local-only
  downloads), US-10.
- Invariants binding this intent: 2 (reads never write; scrobble = (c)), 4
  (query-time collapse via ids.py; rows pinned to provider), 5 (raw SQL),
  6/7 (per-user ratings; the credential/user_id identity of D3), 8 (the
  one `item_by_uri` call path), 9 (redirects only), 10/14 (Ingress duality
  of `/rest`), 12 (no licensed streams), 16 (every stored/returned
  timestamp from `now_utc()`/stored ISO), 17 (repo transactions), 20
  (options→env consumer bootstraps credentials), 21 (HAConfig token
  resolution reused), 23 (specific-class handler only — the
  `SubsonicError` handler must not become a base-class handler), 25 (no
  header identity under `/rest`).
- Frozen upstream (do not re-derive): `app/db/playlists` (D7), the rule
  compiler via `get_items`, `repositories.py` primitives
  (`get_or_insert_track`/`update_playback_stats`/`list_tracks` LIKE
  pattern), `app/ma/client.py` (`get_item_by_uri`), `ma_fixtures`/
  `MockMA` (extend-only), `conftest.client` (temp DB + mocked MA + HA
  scrub), the Ingress middleware, `database.migrate()` (extend with
  `MIGRATIONS`), `app/config.yaml` option style.
- Verification policy: tests-only; real-client conformance (Symfonium/
  Ultrasonic/DSub against a live sonduit) is optional manual (human)
  follow-up — belongs in each unit report's NOT VERIFIED, never claimed.
- B2 / shuffle:false: untouched (D12.7); this intent adds no MA queue
  assumption anywhere.

## Pipeline re-instantiation notes

(For the session that re-instantiates `.agent/overnight-pipeline.md`'s Run
configuration from this intent; the config file itself is not touched by
elaboration.)

- **Unit chain** (strict serial): `unit-01-rest-envelope-auth` →
  `unit-02-rest-catalog` → `unit-03-rest-annotation` →
  `unit-04-rest-playlists` → `unit-05-rest-media`. Branches
  `ai-dlc/subsonic-api/<unit slug>`; specs
  `.ai-dlc/subsonic-api/<unit slug>.md`.
- **Gates**: the seven frontmatter commands, but **every unit is
  backend-only** — run the three backend gates per unit; the four
  frontend gates are N/A per unit (no `frontend/` file is in any
  ownership list) and the full seven run once at intent close as the
  regression pass.
- **Build-agent sizing rule (standing, flash-class build models):** one
  build step = one fresh sub-agent session; each step names its files,
  quotes the frozen contracts verbatim (param tables, envelope shapes,
  wrapper keys, error codes), lists the gates to re-run. A step needing
  two modules' design decisions at once was mis-specified — stop, re-spec.
- **External deps**: none. No live MA/HA: catalog/search are SQLite
  paths; the only MA touch is `get_item_by_uri` (MockMA); stream/download
  assertions are on the composed redirect URL, not a live HA fetch
  (manual (human) option: HA-served smoke when a real instance is up —
  read-only per AGENTS.md).
- **Review grounding**: docs-mcp `subsonic-api` + `opensubsonic` (indexed
  2026-11-02 — spec claims are cited to the fact numbers above; a
  fixture/test that contradicts a cited fact is a finding), `fastapi`,
  `pydantic`, `httpx`, `aiosqlite`, `pytest`, `music-assistant`
  pre-indexed; `home-assistant` (for the media-source view) pre-indexed.
- **Prior state**: intents 1–5 merged (PRs #1–#23); main green at 660
  backend tests / 3 skip (2026-11-01); frontend 305 unit + 38 e2e
  (unchanged by this intent); carried: B2 open by design, `shuffle:false`
  spec question with the human.
