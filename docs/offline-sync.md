# Offline sync: the `/api/sync` surface

Operator/client documentation for the offline-sync surface implemented by the
local-file-sync intent (units 02–06). Implementation lives in
`backend/app/sync/` (`auth.py`, `manifest.py`, `eligibility.py`,
`file_meta.py`, `api.py`, `scrobbles.py`); the frozen semantics are the unit
specs under `.ai-dlc/local-file-sync/`. Every request/response sample below
was emitted by the real routes under `MockMA`/`MockHA` and is byte-pinned by
`backend/tests/test_sync_scrobbles.py`, `test_sync_manifest.py`,
`test_sync_file_redirect.py`, and `test_sync_journey.py` — if a sample and
the code disagree, the tests are the arbiter and this page is the bug.

## What this is

A sync client (a phone, a car unit — anything on the LAN) mirrors selected
sonduit playlists for offline playback:

1. it asks the **manifest** what a playlist contains and which members can
   be synced (`GET /api/sync/manifest`);
2. it downloads each `sync: true` member through a **302 to Home Assistant's
   signed URL** (`GET /api/sync/file/{track_id}`) — sonduit never proxies
   the bytes (invariant 9);
3. when it comes back online it **replays** the playback telemetry it
   queued offline (`POST /api/sync/scrobbles`), replay-safe per event.

There is no server-side sync state: no queue, no job table, no per-client
cursor. The manifest is a stateless function of library + disk state, and
the scrobble table is an applied-once ledger, not a backlog. WiFi-only
scheduling, storage quotas, and queue persistence are the **client's** job.

All three routes live on one FastAPI router (`/api/sync`, tag `sync`) and
are reachable both bare (`http://<host>:8099/api/sync/...`) and through the
HA Ingress prefix (`.../api/sonduit/api/sync/...`) — byte-identical answers.
Every route runs the credential gate itself; there is no exempt endpoint.

## Credentials

`Authorization: Bearer <apiKey>` is the preferred mechanism — a 40-hex
character key from the `SUBSONIC_API_KEYS` credential row (bootstrap via the
add-on options, at-rest sha256). `Authorization: Basic base64(user:pass)`
also works (the `SUBSONIC_USERNAME`/`SUBSONIC_PASSWORD` row, clear or
`enc:`-hex), **but Basic carries the password in cleartext (base64 is
encoding, not encryption) over the LAN hop — use Bearer on any network the
operator does not fully control.**

Every refusal — missing header, unknown scheme, unknown key, wrong
password — is the same 401 body, so a probe cannot tell the arms apart:

```http
POST /api/sync/scrobbles HTTP/1.1

→ 401
{"error":{"type":"sync_unauthorized","detail":"Valid sync credentials are required"}}
```

Identity is the credential row (D1, invariant 25 generalized): no
`X-Remote-User-*` header is ever consulted — a LAN client sits outside the
supervisor proxy's trust domain, so header identity would be forgeable. The
authenticated `user_id` scopes the scrobble idempotency keys (see below)
and the manifest's ownership check.

**Ingress source-IP gate (B1, widened by U6/D7):** when
`SONDUIT_INGRESS_ALLOWLIST` is set, only the listed peer IPs — plus
in-container loopback for the image healthcheck — reach the app at all;
everything else is a bare `403` before routing or auth. The option is
comma-separated: a sync client on the LAN is a foreign peer under the
single-IP gate, so the operator duty is **add the client's address when
sync clients connect directly** (e.g. `172.30.32.2,192.168.1.50`). Each
entry is one exact IP — no CIDR or subnet matching (D7 rejects it); any
unparseable entry leaves the gate OFF with a logged error rather than
half-active.

## `GET /api/sync/ping` — the credential probe

```http
GET /api/sync/ping HTTP/1.1
Authorization: Bearer a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0

→ 200
{"ok":true,"user_id":"default"}
```

A passing request answers the authenticated row's `user_id`, so the client
can verify which credential it is talking as before syncing anything.

## `GET /api/sync/manifest` — the sync contract

Stateless, versioned, ownership-scoped:

```http
GET /api/sync/manifest?playlist_id=1 HTTP/1.1
Authorization: Bearer a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0

→ 200
{
  "playlist_id": 1,
  "name": "Offline Mix",
  "is_smart": false,
  "updated_at": "2026-12-01T04:55:57.661871Z",
  "version": "ad58de0b458e5b11723c25ee31409d7b2f965b4a",
  "changed": null,
  "items": [
    {
      "track_id": 1,
      "sync": true,
      "reason": null,
      "provider": "local--1",
      "provider_item_id": "f-1",
      "title": "Title f-1",
      "artist": null,
      "album": null,
      "duration": null,
      "path_token": "/media/local/Music/daft-punk/one.flac",
      "mtime": "1730000000",
      "size": 230,
      "sha256": "8180a5831236a72db0af12bfe91fcd7d22f19a1a10ac607da1b9dec6d0404991",
      "mtime_disk": 1764576000,
      "selected": true
    },
    {
      "track_id": 2,
      "sync": false,
      "reason": "not_local_file",
      "provider": "spotify--s",
      "provider_item_id": "T1",
      "title": "Title T1",
      "artist": null,
      "album": null,
      "duration": null,
      "path_token": null,
      "mtime": null,
      "size": null,
      "sha256": null,
      "selected": false
    }
  ],
  "total_bytes": 230,
  "selected_bytes": 230
}
```

(Every value above is the journey test's actual answer: the test freezes
the file bytes, the disk mtime (`os.utime`), and the playlist stamp, so the
sample is byte-pinned as a whole. `mtime` is MA's own `details` token for
the fixture track.)

### The client-diff contract (D3's stateless version)

- `version` is `sha1` over the sorted per-member identity tokens —
  `track_id|path_token|mtime|size|sha256` — so it is a pure function of
  library + disk state and stable across restarts. Display fields
  (title/artist/album/duration) deliberately do NOT participate: MA
  re-normalising a title must not force every client to re-download an
  unchanged file.
- The client stores the last `version` and re-asks with
  `?since_version=<it>`. On a hit the answer is `"changed": null` with
  `"items": null` — keep your copy, nothing to do. Otherwise `changed` is
  `null` and `items` is the full list — the hit is the arm where `items` is
  also `null` (the design has no per-item delta; it is full-or-nothing, so
  `changed` is `null` on both arms and clients should branch on `items`).
- A member is `sync: true` only when its MA mapping is `filesystem_local`,
  `available`, and composes inside the media share, AND (mapped mode) the
  file exists on the share. `path_token` is the `/media`-relative
  composition `join(SONDUIT_MA_LOCAL_PATH, item_id)` — display/identity
  only, never a fetch path (invariant 9).
- `size`/`sha256`/`selected` (and `mtime_disk` when it disagrees with MA's
  `mtime`) exist only in **mapped mode** — when `SONDUIT_SYNC_MEDIA_PATH`
  points at the mounted share. Unmapped (the empty default) omits them and
  refuses `max_bytes` with `{"error":{"type":"budget_unsupported"}}` (400):
  an honest no, never a silently ignored budget.
- **Budget:** `?max_bytes=N` (≥ 0) selects a prefix of the `sync: true`
  members in playlist position order — the prefix keeps taking members
  while the running total is still under the budget, so the member that
  crosses it rides along (a size *target*, not a hard fit). `total_bytes`
  sums every `sync: true` member; `selected_bytes` sums the selected
  prefix — two distinct aggregates. No budget selects every eligible
  member. WiFi-only scheduling is the client's.

### Non-eligible reasons

| `reason` | meaning | fix |
| --- | --- | --- |
| `not_local_file` | no `filesystem_local` `available: true` mapping on the MA item (a streaming-provider member) | not fixable — stream it |
| `not_media_served` | a `filesystem_local` mapping whose composed path lands outside the `/media` share (e.g. an NAS path) | re-scan the provider inside the share MA serves |
| `file_missing` | MA has no item for the member URI, or (mapped mode) the composed file is absent from the share, or its path escapes the map (a symlink out) | restore the file / re-scan |

One honest remainder has `sync: false` with `"reason": null`: a
`filesystem_local` mapping that IS `/media`-served but carries
`available: false` — the frozen contract names no token for that arm and
inventing a fourth reason would misattribute the refusal.

## `GET /api/sync/file/{track_id}` — the download leg

```http
GET /api/sync/file/1 HTTP/1.1
Authorization: Bearer a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0

→ 302
location: http://ha.local:8123/media/local/Music/daft-punk/one.flac?sign=<signature>&iss=x&exp=<ts>
```

The `Location` is Home Assistant's signed URL carried **verbatim** —
sonduit adds nothing to it (invariant 9: no sonduit parameter, no
credential anywhere on the redirect) and never proxies bytes. The answer
precedes any byte movement: the client follows the redirect to HA itself.

- Membership scoping is anti-enumeration: the row must exist AND the
  requester must hold it in one of **their own** playlists (smart included).
  An absent row, an un-parsable id, no-membership, and only-somebody-else-
  owns-it are byte-identical within their classes — a probe cannot learn
  more than "not yours".
- A non-syncable member answers ``{"error":{"type":"file_not_syncable","detail":"<reason>"}}` (404)`
  with the manifest's own reason; MA being down answers the app-wide MA
  error and every HA-side failure folds into one bare
  ``{"error":{"type":"ha_unreachable"}}` (503)`.

### Resume note (HA Range, do not re-resolve mid-file)

HA's `/media` response is a normal HTTP file response: it honours `Range`
and answers `206`, so a resumed download sends `Range: bytes=<n>-` **to the
same URL you were redirected to**. Do **not** call
`GET /api/sync/file/{track_id}` again mid-file to "refresh" the link:
each call can issue a **fresh signed URL** (HA's signing policy decides
validity), so a re-fetch mid-transfer risks invalidating the request in
flight and costs a needless round-trip through MA and HA. Re-resolve only
when a completed attempt actually failed with a signature/expiry error.

## `POST /api/sync/scrobbles` — the reconnect telemetry batch

A client that played offline posts its queued events when it reconnects.
The batch is **replay-safe**: the client-generated `event_id` is the
idempotency key, scoped per user.

```http
POST /api/sync/scrobbles HTTP/1.1
Authorization: Bearer a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0
Content-Type: application/json

{"items": [
  {"event_id": "cli-0001", "track_id": 1, "event": "played"},
  {"event_id": "cli-0002", "track_id": 2, "event": "skipped"}
]}

→ 200
{"applied":2,"duplicated":0,"rejected":[]}
```

Posting the same batch again (the classic crash-before-ack retry):

```http
→ 200
{"applied":0,"duplicated":2,"rejected":[]}
```

Semantics (frozen, U6/D6):

- items are processed **in request order**, one transaction per item, so a
  mixed batch reports exactly what happened:

  ```http
  POST /api/sync/scrobbles HTTP/1.1
  ...
  {"items": [
    {"event_id": "new-1",  "track_id": 1,      "event": "played"},
    {"event_id": "seen-1", "track_id": 1,      "event": "played"},
    {"event_id": "ghost",  "track_id": 424242, "event": "played"}
  ]}

  → 200
  {"applied":1,"duplicated":1,"rejected":[{"event_id":"ghost","error":"track_not_found"}]}
  ```

- `applied` — an unseen `(user_id, event_id)` with an existing `tracks`
  row: the play/skip counters and `last_played`/`last_skipped` move
  through the SAME writer the online telemetry pipeline uses (no second
  counter path exists), and the `(user_id, event_id)` is recorded in
  `sync_scrobble_events` with `applied_at = now_utc()`.
- `duplicated` — a seen `(user_id, event_id)`: counted, and NOTHING moves
  (no counter, no timestamp, no row). A client may resend any batch it has
  not received an ack for, any number of times.
- `rejected` — `track_not_found`: the id has no `tracks` row. Nothing is
  applied for that item and **no row is created** (D6's rejection: a
  replayed batch must not be able to mint library rows). The rejected
  `event_id` is not burned — if the track appears later, the same event id
  still applies.
- **Uniqueness is per user**: the same `event_id` under two different
  credentials applies twice — keys are namespaced by the credential row's
  `user_id`, so clients need not coordinate ids across users.
- Strict body (`StrictStr`/`StrictInt`): `track_id` must be a JSON number
  (a bool, float or quoted number is a `422` — `true` silently becoming
  `track_id 1` would scrobble the wrong row), `event` is exactly
  `"played"` or `"skipped"`, `event_id` is 1..64 characters. More than
  **500 items** in one batch is a `422`; an **empty** `items` list is the
  200 identity result `{"applied":0,"duplicated":0,"rejected":[]}`
  ("caught up"), which is a different answer from a 422 ("malformed").
- Counters are **global** on `tracks` (invariant 6): per-user play history
  is a later intent. The `user_id` here is the idempotency scope, not an
  attribution.

## Manual smoke checklist — NOT VERIFIED by the test suite

The automated suite (pytest + TestClient + mocked MA/HA) pins everything
above. These checks need the real container stack and are **human** work —
never mark one done from a green test run:

- [ ] **Real media-map mount.** Install the add-on with
      `SONDUIT_SYNC_MEDIA_PATH=/media` (or a subdir) and the `map:`
      `{type: media, path: /media}` entry active; confirm a
      `filesystem_local` member is `sync: true` with real `size`/`sha256`
      and that its file under `/media` matches the digest. (Supervisor's
      parse of the `map:` entry — the container check for U6's config
      change — rides this item.)
- [ ] **Signed-URL issuance + Range resume.** Follow a real
      `GET /api/sync/file/{track_id}` 302 to HA, interrupt the transfer,
      resume with `Range: bytes=<n>-` on the SAME URL, and confirm HA
      answers `206` and the reassembled file matches the manifest's
      `sha256`. Do not re-call the file route mid-file.
- [ ] **LAN reach of the signed host.** From the sync client's network,
      confirm the `Location` host is reachable (HA's advertised address,
      not `localhost`/internal docker names) — a 302 to an unroutable host
      fails only on real LAN clients, never in tests.
- [ ] **Ingress widening for LAN clients.** With
      `SONDUIT_INGRESS_ALLOWLIST=172.30.32.2,<client ip>` the sync client
      gets 401/200 (credential gate speaking), not 403; with its IP absent
      from the list, every `/api/sync/*` request is a bare 403.
- [ ] **Offline replay against real peers.** Play offline, queue several
      events including one crash-retry duplicate, reconnect, post the
      batch, and confirm the counters moved exactly once per event.
