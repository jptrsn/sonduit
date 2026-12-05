# Blockers — sonduit

Open defects deliberately left unfixed, and known open questions. Reviewers
must not re-report an entry below as new. Builders must not silently "fix"
one — if a build touches a listed defect, say so in the report's DEVIATIONS
section.

Format for new entries (append at the bottom, keep numbers):

```
## B<n> — <one-line title> (<date opened>)
- Status: open
- What/why:
- Where it hurts:
- Disposition (who/which unit addresses it, or "parked until <event>"):
```

## B1 — Ingress port 8099 not restricted to the HA host IP (2026-10-13)
- Status: resolved (mechanism shipped 2026-11-04, human decision; see note)
- What/why: The HA app security docs require an ingress app to accept
  connections only from 172.30.32.2 (the HA host as seen from the
  container) and deny all others. The U1 FastAPI shell did not enforce
  source-IP filtering — the unit spec did not call for it, and an
  in-app restriction would break the local dev/curl loop (requests from
  the host or compose network) that the unit's completion criteria
  rely on.
- Where it hurts: Only if the container network is ever exposed beyond
  the Supervisor's isolation; in a normal Supervisor install the app
  network is isolated, and the dev workflow needs the port open.
- Disposition (who/which unit addresses it, or "parked until <event>"):
  address in a security pass before store submission (or
  when the first real deploy happens) — e.g. an optional env flag that
  enables the 172.30.32.2 allowlist when running under the Supervisor.
  Do not re-report as new in reviews.
- RESOLUTION NOTE (2026-11-04): shipped as the optional env-gated
  allowlist the disposition proposed — `app/ingress_guard.py` +
  outermost middleware in `create_app` (`SONDUIT_INGRESS_ALLOWLIST`,
  config.yaml option via the invariant-20 bridge; `ingress_allow_ip`
  test override). Off by default (dev/compose unaffected); a Supervisor
  install sets the option to the HA host IP; loopback always allowed
  for the image HEALTHCHECK. Foreign peers get a plain 403 before any
  routing/auth/protocol handling. Tests: `tests/test_ingress_guard.py`
  (real connection peers via ASGITransport, never forwarded headers).
  The OPERATOR duty transfers here: store submission / first real
  deploy must ship with the option set — an empty option reopens B1.
- Operator duty tracked in the runbook: set the option to `172.30.32.2`
  plus the sync client's exact LAN IP (D7 comma-separated, no CIDR) —
  step 4.4 of `docs/install-ha.md`.

## B2 — Full-track stream URLs require the queue flow in MA 2.10.x (2026-10-13)
- Status: open
- What/why: The unit-03 premise ("get_stream_url returns the URL MA provides
  for the item, including the token flow the API docs prescribe") is stale
  for current MA. Verified against the MA 2.10.6 source (2026-10-13): the
  command API has no stream-URL command — 0 of 186 API commands, and
  `StreamDetails.path` is omitted from client serialization (music-assistant
  models 1.1.205). Full-track stream URLs are queue-session URLs
  (`{MA_STREAM_BASE_URL}/single/{session_id}/{queue_id}/{queue_item_id}/
  {player_id}.{quality}`) minted when playback starts on a player's queue;
  the stream server is unauthenticated (the session token in the URL is the
  per-request credential, validated against MA's in-memory session store).
  The client's `get_stream_url` therefore returns the item-keyed preview
  token URL (`music/tracks/preview`, 60s TTL) — the only stream-URL-like
  response MA gives for a (provider, item) pair.
- Where it hurts: Intent 5 (playback-plan API) — a playback plan's
  `stream_url` field cannot be filled by the unit-03 seam; full playback
  needs the queue flow (`player_queues/play_media` + queue item + session)
  or handing the item URI to HA's `media_player` entities.
- Disposition: design the queue-based playback plan in intent 5 (spec §6.3
  "resolved through Music Assistant per request" still holds — the URL is
  resolved, via a queue, per request). Do not re-report the missing
  per-item stream-URL command as new in reviews; do not "fix" it by
  reintroducing a per-item stream-URL assumption (invariant 18).

### B2 disposition execution note (2026-10-31, U2 merge — pipeline)
- Executed as directed: intent-5 U2 (PR #20, merged to main as fae41d6) ships
  the queue-based playback — `POST /api/playback-plan/play` → one
  `player_queues/play_media` (`option: "replace"`) + queue readback
  (`app/playback/session.start_playback`, the seam intent 7 reuses); the
  plan's `stream_url` is type-`None` (MA never exposes the session URL —
  fact 5), previews stay the lazily-resolved 60 s route. No per-item
  full-track stream-URL assumption was reintroduced anywhere (invariant 18
  held under review). Status stays **open**: the limitation is upstream in
  MA 2.10.x; U4/U5 ship the UI over the same seam.
- Tripwire (2026-11-04, human decision): `tests/test_ma_queue_client.py::
  test_b2_tripwire_mockma_has_no_stream_url_command` pins that MockMA —
  our proxy for the MA command surface — answers 400 "unknown command"
  for every stream-URL-shaped command name. If MA ships the command API,
  the mock drift will fail this test; then re-open B2 and revisit
  invariant 18 rather than deleting the pin.

## B3 — Subsonic stream/download reads a top-level item `url` that the real serialization never produces (2026-11-24)
- Status: closed (2026-11-25 — option (a′) declared-root, human-approved; closure record at the bottom of this entry)
- What/why: `app/subsonic/media_api.py` gates its signed-URL redirect on
  `item.get("url")` from `music/item_by_uri`. Verified 2026-11-24 against
  primary sources (music-assistant-models 1.1.205 `media_item.py` /
  `provider_mapping.py`; MA server 2.10.6 `controllers/music/controller.py:1137`
  + `controllers/webserver/controller.py` serialization — `.ai-dlc/local-file-sync/intent.md`
  facts 1–2): **the serialized item has no top-level `url` field**; the
  local-file path lives at `provider_mappings[*].url` and MA's
  mtime-as-checksum change token at `provider_mappings[*].details`.
  `backend/tests/ma_fixtures.py` invented the top-level `url` key — code,
  tests, and fixture are self-consistent and none matches MA. Consequence
  against a real MA 2.10.6: every `stream`/`download` answers the honest
  error 0 — intent 6's offline-download half (§6.7/D8) has never actually
  redirected. The same dict is intent 8's eligibility input, so U1 carries
  the fix (TDD, pinned against the real serialization).
- Where it hurts: Subsonic clients (Symfonium et al.) downloading
  `/media` local files on a real install; intent 8's manifest/redirect
  units before U1 lands (U1 is the first unit — by design).
- Disposition: fixed by `.ai-dlc/local-file-sync/unit-01-file-source-of-truth`
  (a second fix route — hotfix branch — was considered and rejected 2026-11-24).
  Do not re-report as new; do not "fix" it twice.
- Update (2026-11-25, PR #53 review F1): unit-01 lands the READ correctly
  (`file_mapping` now reads `provider_mappings[*].url`, the flat read is gone,
  the drift guard is pinned) but does NOT close this blocker, because facts
  1–2 are only half verified. What is verified: there is no top-level `url`.
  What is not: that a *track* mapping carries the path. Against MA 2.10.6
  source, `_parse_track_impl` (`providers/filesystem_local/__init__.py:
  2450-2464`) passes no `url=` at all — only the Artist (`:2733`) and Album
  (`:3266`) mappings get one, and those are provider-relative DIRECTORY paths
  (`str(file_item.relative_path)`), never `/media/...`. The library-track
  projection (`controllers/music/media/base.py:1683-1696`) emits
  `'url', pm.url`, i.e. `null` on the wire; models 1.1.205
  `provider_mapping.py:34` documents the field as "link to provider details
  page if exists", and streaming providers use it as exactly that
  (`url=f"https://tidal.com/track/{id}"`, providers/tidal/parsers.py:205).
  A grep of all of MA 2.10.6 finds NO provider that writes a `/media/` path
  into any mapping `url`. So the value the frozen contract mandates on the
  track fixtures is one MA does not produce, and against a real MA the gate
  still answers the honest error 0 — same symptom as before the fix, now for
  a different reason. `LOCAL_TRACK_MA_REAL` / `_real_track_mapping()` are the
  arms that pin this. BLOCKED ON A MAINTAINER FORK (see PR #53): where does
  the HA-servable path actually come from — (a) compose `base_path` (the
  provider's configured `CONF_PATH`, not observable in the item) with
  `item_id`, (b) a different MA command/field not yet identified, or (c) B3
  closes as won't-fix and Subsonic download delegates to MA.
  SIZING WARNING (PR #53 round-2 design note): option (a) is NOT a one-line
  edit to `file_mapping`. `file_mapping` requires a non-empty `str` `url`,
  while MA's own reader requires `available` and then reads `item_id`, never
  `url` (`_track_representative_path` :1431-1442, `_get_stream_details_for_track`
  :3427-3441 → `resolve(item_id)`) — opposite field priorities. Adopting (a)
  replaces which mapping field carries the path AND which qualifier gates it,
  on top of the unreachable `CONF_PATH` operand.
  The reviewer's anchor for (a): MA's own stream path is
  `_get_stream_details_for_track` (`__init__.py:3413-3444`) →
  `resolve(item_id)` + `get_absolute_path(base_path, path)`
  (`helpers.py:519-530`), i.e. `item_id` IS the file-relative path and
  `base_path` is the missing operand — but `get_absolute_path` joins `path`
  onto `base_path` and rejects anything that escapes it, so MA never produces
  a `/media/...` string and a naive prefix would not match MA's own semantics.
  Options (a)/(b)
  are new external facts and need a live-MA observation; the unit's own
  verification protocol forbids the agent inventing them.
- CLOSED (2026-11-25, amendment approved —
  `.agent/reports/pr53-b3-fork-a-amendment-proposal.md`): the path source is
  the operator-declared scan root (`SONDUIT_MA_LOCAL_PATH`, intent-8 fact 7)
  joined with the track mapping's `item_id`, gated `available` + `/media/` —
  option (a′). Facts re-anchored at MA **2.10.13** (the version the HA add-on
  ships) and live-verified on that add-on against a synthetic test library:
  `music/item_by_uri` shows track mapping `url: null` + relative `item_id`;
  `config/providers/get` carries no `setup_data` and `values` no `path`, and
  `config/providers/get_value key=path` errors — the pure-API variant of (a)
  is dead; the album mapping's provider-relative `url` was the last (b)
  candidate and it is a directory, not a servable path.
  Residual OPERATOR smoke (non-blocking): re-run the two-curl check against
  the real library once MA holds it; confirm the real scan root is under
  `/media`.
- Operator duty tracked in the runbook: step 5.8 of `docs/install-ha.md`
  carries the two curl commands (`music/item_by_uri` expect `url: null` +
  relative `item_id`; `config/providers/get` expect no `setup_data`/`values.path`)
  with `SONDUIT_MA_LOCAL_PATH` set to the real scan root.
