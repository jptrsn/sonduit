---
status: completed
workflow: tdd
depends_on: []
discipline: backend
---

# Unit 01: MA Queue/Player Seam (client methods + behavioural MockMA)

Intent D1/D6/D7 + "Verified external facts" 2–7/11–12 are normative here.
This unit extends the **only** MA seam (invariant 8) with the queue/player
commands U2–U5 build against, and upgrades `MockMA` to the minimal
behavioural state machine (D7) that makes later criteria observable. Its
tests are the contract for the whole intent — hence `workflow: tdd`: the
red run is recorded in the unit report before any implementation.

Frozen interfaces (quote verbatim in sub-agent briefs; U2 imports them):

```python
# app/ma/models.py additions
class PlayerInfo(BaseModel):
    player_id: str; name: str; available: bool; powered: bool | None = None

class QueueItemInfo(BaseModel):
    queue_item_id: str; uri: str; title: str | None; artist: str | None
    artwork_url: str | None; duration: int | None

class QueueSnapshot(BaseModel):
    queue_id: str; state: str            # raw MA PlaybackState value
    current_index: int | None
    current_item: QueueItemInfo | None
    next_item: QueueItemInfo | None
    elapsed_time: float | None

# app/ma/client.py additions (all via self._command, invariant 18)
async def list_players(self) -> list[PlayerInfo]                    # players/all
async def get_item_by_uri(self, uri: str) -> dict | None            # music/item_by_uri (raw JSON)
async def queue_play_media(self, queue_id: str, media_uris: list[str],
                           option: str = "replace") -> None          # player_queues/play_media
async def get_active_queue(self, player_id: str) -> QueueSnapshot | None
async def queue_items(self, queue_id: str, limit: int = 500) -> list[QueueItemInfo]
async def player_cmd(self, player_id: str,
                     action: Literal["play_pause", "next", "previous"]) -> None
```

Command names/args are exactly the 2.10.6-verified ones (facts 2–3):
`player_queues/play_media` args `{"queue_id", "media": [...], "option"}`,
`player_queues/items` args `{"queue_id", "limit", "offset": 0}`,
`players/cmd/{action}`, `music/item_by_uri` args `{"uri"}`.

## Scope

- `backend/app/ma/models.py` — the three models above (nothing else).
- `backend/app/ma/client.py` — the six methods (thin, per the existing
  pattern; `get_item_by_uri` returns raw JSON — U2's enrichment normalizes).
- `backend/app/ma/normalize.py` — `normalize_player(raw)`,
  `normalize_queue_item(raw, base_url)` (title/artist from `media_item`
  when present, artwork via `artwork_url()`), `normalize_queue_snapshot(raw)`.
- `backend/tests/ma_fixtures.py` — fixture players `kitchen-speaker`
  (available) and `bedroom-speaker` (`available: False`); `MockMA` grows the
  D7 state machine: `players/all`, `music/item_by_uri` (fixture tracks by
  URI), `player_queues/play_media` (unknown queue → 400 plain text like MA;
  success stamps items from the **received** URIs joined to the existing
  track fixtures when known, `queue_item_id` `qi-1..n`, fixed
  `session_id = "sess-mock-1"`, `state: "playing"`, `current_index: 0`),
  `player_queues/get_active_queue`, `player_queues/items`, and
  `players/cmd/play_pause|next|previous` (mutate `state`/`current_index`;
  `previous` clamps at 0, `next` clamps at last). Deterministic — no
  timers/randomness. Docstring cites MA 2.10.6 (file paths from the intent's
  facts section), mirroring the fixtures' existing provenance style.
- `backend/tests/mock_ma_server.py` — mount the same `MockMA` command
  handler (the standalone e2e server must answer the new commands; U4/U5
  e2e depend on this parity).
- `backend/tests/test_ma_queue_client.py` — new file: client-method tests
  (httpx `MockTransport` raw payloads mirroring the 2.10.6 model shapes) +
  `MockMA` state-machine tests.
- No changes to `app/api/`, `app/db/`, `app/playback/` (does not exist yet),
  existing client methods, or `pyproject.toml`. No schema change. No new
  dependencies.

## Build steps

(One fresh sub-agent session per step; gates after each. File ownership is
exclusive per step.)

- **Step 1 — red contract tests** (`tests/test_ma_queue_client.py` only):
  failing tests for all six client methods (transport-level payload
  assertions: exact `command` + `args` per fact 2–3) and for the MockMA
  state machine (play → snapshot → next → play_pause; unknown queue 400).
  Record the red run.
- **Step 2 — client + normalize** (`app/ma/models.py`, `app/ma/client.py`,
  `app/ma/normalize.py`): make the client-method tests green.
- **Step 3 — MockMA state machine + server parity**
  (`tests/ma_fixtures.py`, `tests/mock_ma_server.py`): make the
  state-machine tests green; add a smoke test posting each new command
  through the standalone ASGI app. Full backend trio must be clean with
  the pre-existing 549-state suite unregressed.

## Completion Criteria

- [ ] `list_players()` POSTs `{"command": "players/all"}` and returns the
      two fixture players typed; `powered` absent → `None` (tests).
- [ ] `queue_play_media` sends exactly one `player_queues/play_media` with
      `args = {"queue_id": …, "media": [<uris in order>], "option":
      "replace"}`; MA answering 400 (unknown queue) raises `MAAPIError`
      (tests — payload captured via `MockTransport`).
- [ ] `get_active_queue(known)` → `QueueSnapshot` with `state: "playing"`,
      `current_index: 0`, `current_item.title` from the joined track
      fixture, `next_item` set for multi-item queues; unknown → `None`
      (tests).
- [ ] `player_cmd(...,"next")` advances `current_index` (clamped at last);
      `"play_pause"` toggles `playing↔paused`; `"previous"` clamps at 0;
      the signature admits only the three actions (`Literal`, asserted by
      a type-level test) (tests).
- [ ] `queue_items` passes `limit` through and never exceeds 500; items
      carry `queue_item_id`/`uri`/`title` (tests).
- [ ] `get_item_by_uri` returns MA's raw item for a fixture URI and `None`
      on MA's not-found error (tests).
- [ ] `MockMA` determinism: same input URIs → same `queue_item_id`s
      (`qi-1..n`) and `session_id`; unknown queue → 400 plain text (tests).
- [ ] `mock_ma_server` answers all six new commands identically to `MockMA`
      (ASGI smoke test) — the e2e device for U4/U5 (tests).
- [ ] Pre-existing MA commands/fixtures untouched: the full pre-existing
      suite passes unmodified (pytest).
- [ ] Quality gates pass: `cd backend && uv run pytest -q`, `uv run ruff
      check .`, `uv run ruff format --check .`.
