---
status: completed
workflow: tdd
depends_on: [unit-01-ha-event-listener]
discipline: backend
---

# Unit 02: Playback Session Tracker (play/skip semantics)

The pure-logic core of US-09: a per-player state machine that turns raw
`media_player` state changes into **play** and **skip** transitions, plus
MA-URI item resolution. No I/O, no DB, no asyncio — fully deterministic
given the event stream, so its tests are exhaustive semantic tests (the
spec's D3/D4 semantics *are* the acceptance criteria, not a restatement of
an implementation).

## Scope

- `backend/app/telemetry/` module:
  - `resolve.py`:
    - `parse_ma_uri(content_id) -> MARef | None` where `MARef` carries
      `provider`, `media_type`, `item_id`. Accepts MA 2.x URIs
      `<provider>://<media_type>/<item_id>` (intent fact 4). Rejects (→
      `None`): missing/empty segments, no `://` scheme, anything that is not
      exactly three non-empty segments (`spotify://track/x` ok;
      `http://a/b/c`, `media-source://x`, `party`, `now_playing/p1`,
      `spotify://track`, `://track/x`, `spotify://track/x/extra` → None).
    - `track_fields_from_state(state) -> dict | None`: maps state
      attributes to `TRACK_FIELDS` keys — `media_title` → `title` (required:
      None/blank → whole result `None`), `media_artist` → `artist`,
      `media_album_name` → `album`, `media_duration` → `duration` (int
      seconds), `entity_picture` → `artwork_url` **only** when an absolute
      `http(s)://` URL (else omitted). No other keys (the repo validates
      against `TRACK_FIELDS`).
  - `sessions.py`:
    - `Transition` dataclass: `kind` (`"play"` | `"skip"`), `provider`,
      `item_id`, `fields: dict | None` (play only; skip is `None`).
    - `SessionTracker`:
      - `seed(entity_id, state)` — bootstrap from `get_states`: if the state
        is active (`playing`/`buffering`) and its `media_content_id`
        resolves to a track, emit exactly one `play`; never emit `skip` on
        seeding; re-seeding the same (entity, content) emits nothing.
      - `feed(entity_id, old_state, new_state) -> list[Transition]` — the
        state machine, per the semantics below.
      - `reset()` — clears all sessions (used on (re)connect bootstrap).
- The semantics (normative):
  - **Active** states: `playing`, `buffering`. Everything else
    (`paused`, `idle`, `off`, `unavailable`) is non-active.
  - A **session** is a run of one `media_content_id` on one entity. It ends
    when the player reaches `idle`/`off` (or `unavailable`), when the
    `media_content_id` changes, or on `reset()`.
  - **Play** (max one per session): the first event (or seed) in which the
    entity is active with a resolvable track. Attribute-only changes within
    an active session (`media_position` ticks, volume, `last_updated` churn
    — i.e. same `media_content_id`, no session break) emit nothing.
  - **Skip** (max one, for the session's track, only if its play was
    counted): the session ends by a content change to a *different,
    non-empty* `media_content_id` (the new content may itself be
    unresolvable — a radio stream still counts as "left the track"), **and**
    the interruption was early: let `pos` = `old_state.attributes.
    media_position` (seconds) and `dur` = `old_state.attributes.
    media_duration` (seconds) from the interrupting event — if both present:
    `pos / dur < 0.5`; if `dur` absent: `pos < 30`; if `pos` absent: **no
    skip**.
  - **Stop is not a skip**: content cleared (→ empty/absent
    `media_content_id`) or player → `idle`/`off` ends the session without a
    skip.
  - Pause/resume within a session: no new play, no skip.
  - A new session for the same URI after an `idle`/`off` gap counts a fresh
    play (repeat-one without a gap does not — intent D4).
  - Unresolvable content never yields a `play`; it can still *receive* a
    `skip` transition's "interruption" role (resolvable → radio = skip).
  - Transitions for the *new* content are emitted in the same `feed` call as
    the skip of the *old* content (skip first, then play).
- No changes to `app/ha/`, `app/main.py`, or the DB in this unit.

## Build steps

(The overnight pipeline builds one step per subagent, gates green after
each step; criteria numbers refer to Completion Criteria below.)

- **Step 1 — MA URI + state-field resolution**
  (`app/telemetry/__init__.py`, `app/telemetry/resolve.py`,
  `tests/test_resolve.py`): `parse_ma_uri` and `track_fields_from_state`
  exactly per Scope. Covers criteria 1–2 (table-driven accept/reject;
  full / missing-`media_title` / relative-picture attributes).
- **Step 2 — Session tracker: session model**
  (`app/telemetry/sessions.py`, `tests/test_sessions_core.py`): `Transition`
  + `SessionTracker` (`seed`/`feed`/`reset`) implementing the full
  normative semantics. Tests cover seeding, dedup (N ≥ 10 ticks), session
  lifecycle (idle gap / repeat-one / `unavailable`), `reset()`, and feed
  ordering `[skip(old), play(new)]`. Covers criteria 3, 4, 7, 8, 9.
- **Step 3 — Skip-rule matrix (exhaustive)**
  (`tests/test_sessions_skip.py`; `sessions.py` only if the matrix exposes
  a bug): the full table-driven skip matrix plus stop semantics (content
  cleared / `off` → no skip). Covers criteria 5, 6.

## Completion Criteria

- [ ] `parse_ma_uri` accepts valid MA 2.x track URIs and returns structured
      refs; every rejection shape listed in Scope → `None` (table-driven
      test).
- [ ] `track_fields_from_state`: full attributes → complete `TRACK_FIELDS`
      dict; missing `media_title` → `None`; relative/non-URL
      `entity_picture` omitted; unknown/extra attributes ignored (tests).
- [ ] Seed: active resolvable state → exactly one `play`; `paused` seed →
      none; unresolvable seed → none; double seed → still one (tests).
- [ ] Dedup: N repeated `state_changed` events for the same active content
      (simulated `media_position` ticks, play→buffering→play,
      pause→resume) → exactly one `play` total (test with N ≥ 10).
- [ ] Skip rule matrix (table-driven, each row a raw event stream):
      early exit (< 50 %) → `skip` + `play`(new); late exit (≥ 50 %) →
      `play`(new) only; `dur` absent with `pos` < 30 → `skip`; `dur` absent
      with `pos` ≥ 30 → no skip; `pos` absent → no skip; exit to an
      unresolvable item (radio) early → `skip`; exit after pause (play was
      counted, position early) → `skip` (tests).
- [ ] Stop semantics: active → content cleared → no skip; active → `off`
      → no skip (tests).
- [ ] Session lifecycle: same URI after an `idle` gap → second `play`;
      same URI re-fired without a gap → no second `play`; `unavailable`
      mid-session → no transition but the session ends, so the same content
      resuming later counts a fresh `play` (tests).
- [ ] `feed` ordering: a single interrupting event yields `[skip(old),
      play(new)]` in that order (test).
- [ ] `reset()` clears state: after `reset()`, the next active event emits a
      fresh `play` (test).
- [ ] Quality gates pass: pytest, ruff check, ruff format.
