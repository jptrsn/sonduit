---
status: completed
workflow: default
depends_on: [unit-05-sync-file-redirect]
discipline: backend
---

# Unit 06: Integration Surface — Scrobble Batch, Media Map, Docs, Journey

Closes the intent: the reconnect telemetry batch (D6, human fork —
FR-3.1's "background scrobble batch reconciliation", US-10's "push
background playback telemetry upon reconnection"), the container/config
surface (fact 5's `map: media`, the `SONDUIT_SYNC_MEDIA_PATH` option, D7's
B1 allowlist widening), user-facing docs, and the full-sync journey through
real `create_app`.

## Frozen contract

- `POST /api/sync/scrobbles` (`app/sync/scrobbles.py` + route):
  `authenticate_sync` first; body
  `{"items": [{"event_id": str 1..64, "track_id": int, "event":
  "played"|"skipped"}]}` — pydantic StrictInt/StrictStr (bools/floats/
  strings are 422; >500 items → 422; empty list → 200 `{applied: 0,
  duplicated: 0, rejected: []}`). Per item, in request order, ONE
  transaction: unseen `(user_id, event_id)` + existing row →
  `update_playback_stats(db, track_id, event)` (imported, not re-implemented)
  + insert `sync_scrobble_events` row (`applied_at` = `now_utc()` —
  invariant 16) → `applied += 1`; seen `(user_id, event_id)` →
  `duplicated += 1` (counter NOT moved — byte-compare pin); missing row →
  `rejected: [{"event_id", "error": "track_not_found"}]`, nothing applied
  for that item (NO (c)-trigger insert — D6's rejection).
  Response: `{"applied": int, "duplicated": int, "rejected": [...]}`.
  Uniqueness is PER USER: the same `event_id` under a second credential
  applies independently (pin).
- `backend/app/db/schema.py`: MIGRATIONS version 7 —
  ```sql
  CREATE TABLE IF NOT EXISTS sync_scrobble_events (
      event_id TEXT NOT NULL,
      user_id TEXT NOT NULL,
      track_id INTEGER NOT NULL,
      applied_at DATETIME NOT NULL,
      PRIMARY KEY (user_id, event_id)
  )
  ```
  `SCHEMA_VERSION = 7`; the `test_db_migrate` second-run-no-op pattern
  extends (both tuples).
- `app/config.yaml`: `map:` gains `- type: media` / `path: /media`
  (read-only per fact 5's default — no `read_only` key present); the
  options/schema already carry `SONDUIT_SYNC_MEDIA_PATH` (U4).
- B1 widening (D7): `app/ingress_guard.py`'s option parse becomes
  comma-separated (whitespace-trimmed, empty entries dropped; single value
  byte-identical to today — the existing `test_ingress_guard.py` pins stay
  green UNMODIFIED, plus new multi-value pins). Docs record the operator
  duty: add the client subnet when sync clients connect directly.
- `docs/offline-sync.md` (new): the three endpoints as copy-paste request/
  response samples (auth headers included), the manifest semantics (stateless
  version, client-diff contract, budget, WiFi-only is the client's), the
  resume note (HA Range, the signed URL must not be re-fetched mid-file),
  the credential story (Bearer preferred; Basic's cleartext-over-LAN caveat),
  the non-eligible reasons table, and the NOT-VERIFIED manual checklist
  (real media-map mount, signed-URL issuance + Range resume, LAN reach of
  the signed host).
- `backend/tests/test_sync_journey.py`: through real `create_app`
  (MockMA + MockHA + temp media dir + env exact to the container shape):
  seed → playlist → manifest (eligible + budget) → per-file 302 → offline
  replay batch (apply, then REPLAY: counters byte-identical) → counters
  moved exactly the expected amounts → tables beyond `tracks`-counters +
  the two sync tables unchanged (invariant 2/6).

## Scope

`scrobbles.py` + route + schema v7, `config.yaml` map addition,
`ingress_guard.py` parse widening + its test additions,
`docs/offline-sync.md`, `test_sync_scrobbles.py`, `test_sync_journey.py`.

## Build steps

1. `test_sync_scrobbles.py`: apply / replay-duplicate (byte-compare
   counters AND `last_played`) / unknown-track reject / per-user
   independence / >500 422 / type strictness / empty-list 200.
2. Implement batch + v7 tuple + migrate tests.
3. `ingress_guard.py` comma parse + new pins (multi-IP, spaces, empty
   entries, single-value regression).
4. `config.yaml` map addition + `test_app_packaging.py` option/parse pins
   (the invariant-20 surface; Supervisor parse of `map: media` is the
   container check — NOT VERIFIED, checklist only).
5. `docs/offline-sync.md` + the journey test (fix nothing to make it
   pass — report the first red as evidence).

## Completion Criteria

- Batch semantics exact: per-item applied/duplicated/rejected with
  `update_playback_stats` the ONLY counter writer (monkeypatch pin: the
  batch never executes raw UPDATEs of its own); replay after the first
  response moved NOTHING (full-table byte-compare); per-user `event_id`
  independence pinned.
- Zero inserts into `tracks` (invariant 2) — the D6 rejection holds under
  mutation (allow-insert probe fails the reject test).
- v7 migration: applies once, second `migrate()` no-op; PRAGMA shape pin.
- `ingress_guard`: the pre-existing pin file green UNMODIFIED + the new
  multi-value arms observed; a foreign peer 403s, each allowlisted peer
  passes.
- config.yaml: `map` includes the media entry; option + schema lines
  present (packaging tests green); the entrypoint CMD pinning untouched.
- Journey: one test through `create_app` covering manifest→302→replay→
  counters with the zero-extra-writes dump; the docs checklist matches
  observable behavior (every sample response byte-matches a test pin).
- Seven gates green at intent close (frontend quartet untouched-code
  regressions); full backend suite green; ruff clean; B1 note (widening)
  and B2 tripwire recorded in the report.
