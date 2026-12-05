"""Reconnect scrobble batch (local-file-sync unit-06, intent-8 D6 / FR-3.1 / US-10).

Pins the frozen contract of ``.ai-dlc/local-file-sync/unit-06-integration-surface.md``:
``POST /api/sync/scrobbles`` behind ``authenticate_sync``, answering
``{applied, duplicated, rejected}`` with per-item, per-user idempotency over the
schema-v7 ``sync_scrobble_events`` table.

Invariant / requirement each group guards:

- **batch semantics exact (D6)** — unseen ``(user_id, event_id)`` + an existing
  row applies through the IMPORTED ``update_playback_stats``; a seen pair
  counts ``duplicated`` and moves NOTHING (a full-table byte-compare, counters
  AND ``last_played``/``last_skipped``, not a play_count delta); a missing row
  answers ``{"event_id", "error": "track_not_found"}`` and applies nothing;
- **``update_playback_stats`` is the ONLY counter writer** — monkeypatched on
  the module ``scrobbles.py`` IMPORTED it from (the name the batch actually
  resolves), with two claim pins: the wrapper really runs when the batch
  applies (the harness sees a known-present thing — AGENTS.md's negative-test
  rule), and swapping it for an INSERTING implementation leaves the tracks
  table EMPTY (a re-implementation of the counter write, or a (c)-trigger
  smuggled in, fails that pin even though it "works");
- **invariant 2** — zero inserts into ``tracks`` (the D6 rejection holds under
  mutation: the allow-insert probe below fails the reject test when the batch
  grows a lazy insert); every table dumps byte-identical across every refusal
  arm;
- **per-user uniqueness (D6)** — the same ``event_id`` under a second
  credential applies independently, and the PRIMARY KEY shape is pinned via
  PRAGMA plus a live duplicate-key refusal;
- **invariant 16** — ``applied_at`` arrives from ``now_utc()`` (the fixed-width
  UTC ISO-8601 shape), stamped at apply time;
- **invariants 25/33** — the route calls the gate itself, FIRST: a spoofed
  ``X-Remote-User-*`` header unlocks nothing, and an unauthenticated batch
  writes nothing (byte-identity);
- **strictness (the frozen body)** — bools/floats/quoted numbers are 422s
  (a ``True`` silently becoming ``track_id == 1`` would scrobble the wrong
  row), >500 items is a 422, an empty list is the 200 identity result, and a
  body without ``items`` is a 422 (the frozen body names the key);
- **R7 / schema v7** — the table arrives through MIGRATIONS only, the PRAGMA
  shape is the frozen DDL, and a second ``migrate()`` is a no-op (the
  ``test_db_migrate`` pattern).
"""

import asyncio
import re
from contextlib import contextmanager

import httpx
import pytest
from fastapi.testclient import TestClient

from app.db import add_items, create_playlist, get_or_insert_track, upsert_bootstrap
from app.db.database import Database, now_utc
from app.db.schema import MIGRATIONS, SCHEMA_VERSION, STATEMENTS
from app.main import create_app
from app.subsonic.ids import MAX_SQLITE_INT
from app.sync import scrobbles as scrobbles_module
from tests.ma_fixtures import MockMA

USER_A = "usr-scrob-a"
USER_B = "usr-scrob-b"
KEY_A = "a1" * 20
KEY_B = "b2" * 20

SCROBBLES = "/api/sync/scrobbles"
INGRESS = {"X-Ingress-Path": "/api/sonduit"}

UNAUTHORIZED = {
    "error": {
        "type": "sync_unauthorized",
        "detail": "Valid sync credentials are required",
    }
}

# Byte-compare scope (invariants 2/6): everything the batch could conceivably
# touch, plus the tables that must never move. ``playback_history`` joined the
# set with multi-user-ui-stats U2 (intent 9 D2's sync writer): the applied arm
# writes a row there, so the duplicated/rejected arms' byte-compare only means
# "wrote nothing" once the new table is actually being compared.
_TABLES = (
    "tracks",
    "playlists",
    "playlist_items",
    "user_ratings",
    "provider_config",
    "user_provider_priority",
    "subsonic_credentials",
    "file_sync_meta",
    "sync_scrobble_events",
    "playback_history",
)

_NOW_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")


# --------------------------------------------------------------------- harness


@contextmanager
def _built_app(tmp_path):
    """One app + TestClient (MockMA, no HA — the batch touches neither)."""
    mock = MockMA()
    app = create_app(db_path=tmp_path / "scrob.db", ma_client=mock.client())
    with TestClient(app) as client:
        yield client, mock


@pytest.fixture()
def app_pair(tmp_path):
    with _built_app(tmp_path) as bundle:
        yield bundle


async def _seed(db):
    """Two sync identities (the per-user independence pin needs a second)."""
    await upsert_bootstrap(db, USER_A, "scrob-a", "sesame-a", [KEY_A])
    await upsert_bootstrap(db, USER_B, "scrob-b", "sesame-b", [KEY_B])


async def _index(db, provider, provider_item_id, **fields):
    """One ``tracks`` row through invariant 2's only write path."""
    row, _ = await get_or_insert_track(
        db, provider, provider_item_id, {"title": f"Title {provider_item_id}", **fields}
    )
    return row["id"]


async def _member(db, user_id, provider, provider_item_id):
    """A track held in one of the user's playlists — the (a)-trigger shape a
    sync client's tracks arrive by (D6: no (c)-trigger on this path)."""
    track_id = await _index(db, provider, provider_item_id)
    playlist = await create_playlist(db, user_id, f"PL-{provider_item_id}")
    await add_items(
        db,
        user_id,
        playlist["id"],
        [{"provider": provider, "provider_item_id": provider_item_id, "title": "seeded"}],
    )
    return track_id


async def _dump(db):
    return {table: await db.query(f"SELECT * FROM {table} ORDER BY rowid") for table in _TABLES}


def _bearer(key):
    return {"Authorization": f"Bearer {key}"}


def _post(client, items, *, key=KEY_A, headers=None):
    return client.post(
        SCROBBLES, json={"items": items}, headers=_bearer(key) if headers is None else headers
    )


def _item(event_id, track_id, event="played"):
    return {"event_id": event_id, "track_id": track_id, "event": event}


# ------------------------------------------------------------------ the gate


async def test_batch_requires_credentials_and_writes_nothing(app_pair):
    """Invariants 25/33: the route authenticates before applying — a refused
    batch leaves every table byte-identical (the 401 is the gate speaking, and
    the no-write dump makes "before auth" observable rather than assumed)."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "g-1")
    before = await _dump(db)

    client._transport.raise_server_exceptions = False
    # Missing header, unknown key, wrong scheme — one refusal shape each.
    for headers in (
        {},
        _bearer("no" * 20),
        {"Authorization": "Token " + KEY_A},
    ):
        response = client.post(SCROBBLES, json={"items": [_item("g-e", track_id)]}, headers=headers)
        assert response.status_code == 401, (headers, response.status_code, response.text)
        assert response.json() == UNAUTHORIZED
    # The two-claim control: with valid credentials the SAME request applies.
    good = _post(client, [_item("g-e", track_id)])
    assert good.status_code == 200
    assert good.json() == {"applied": 1, "duplicated": 0, "rejected": []}

    after_ok = await _dump(db)
    # And the refused ones wrote nothing: re-run a refusal, compare against the
    # post-success dump (the applied row above is the only legitimate write).
    refused = client.post(SCROBBLES, json={"items": [_item("g-e2", track_id)]}, headers={})
    assert refused.status_code == 401
    assert await _dump(db) == after_ok
    assert before["tracks"] != after_ok["tracks"]  # the success really moved counters


async def test_spoofed_remote_user_header_changes_nothing(app_pair):
    """Invariant 25 generalized (D1): identity is the credential row. A
    spoofed ``X-Remote-User-Id`` cannot redirect the batch's per-user
    idempotency scope or its rejection behaviour."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "h-1")
    await _member(db, USER_B, "local", "h-2")

    spoofed = {**_bearer(KEY_A), "X-Remote-User-Id": USER_B, "X-Remote-User-Name": "scrob-b"}
    first = client.post(SCROBBLES, json={"items": [_item("h-e", track_id)]}, headers=spoofed)
    assert first.json() == {"applied": 1, "duplicated": 0, "rejected": []}
    # The row landed under the CREDENTIAL's user, not the header's.
    rows = await db.query("SELECT user_id FROM sync_scrobble_events WHERE event_id = 'h-e'")
    assert [row["user_id"] for row in rows] == [USER_A]
    # And USER_B's scope is untouched: the same key under B still applies.
    second = _post(client, [_item("h-e", track_id)], key=KEY_B)
    assert second.json() == {"applied": 1, "duplicated": 0, "rejected": []}


# ------------------------------------------------------- the applied/duplicate arms


async def test_apply_moves_counters_through_the_imported_writer_only(app_pair, monkeypatch):
    """AC 1: per-item applied, the imported ``update_playback_stats`` the ONLY
    counter writer. Two claim pins around the monkeypatch (AGENTS.md's
    negative-test rule): the wrapper really runs when the batch applies, and
    counters move exactly once per applied item."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-a")
    calls: list[tuple] = []
    real = scrobbles_module.update_playback_stats

    async def spy(database, tid, event):
        calls.append((tid, event))
        return await real(database, tid, event)

    # Patch the name the batch RESOLVES (its module global), not the repo's.
    monkeypatch.setattr(scrobbles_module, "update_playback_stats", spy)

    response = _post(
        client,
        [_item("a-play", track_id, "played"), _item("a-skip", track_id, "skipped")],
    )
    assert response.status_code == 200
    assert response.json() == {"applied": 2, "duplicated": 0, "rejected": []}
    assert calls == [(track_id, "played"), (track_id, "skipped")]  # request order, one each
    row = (await db.query("SELECT play_count, skip_count FROM tracks WHERE id = ?", (track_id,)))[0]
    assert (row["play_count"], row["skip_count"]) == (1, 1)


async def test_counters_move_only_through_the_wrapper(app_pair, monkeypatch):
    """AC 1's "never executes raw UPDATEs of its own": with the wrapper
    replaced by a NO-OP, an applied item must move NO counter and mint NO
    row — if the batch carried its own UPDATE or lazy INSERT (the
    D6-rejected (c)-trigger), this is red while the response still claims
    applied:1."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-b")
    observed: list[tuple] = []

    async def no_op_writer(database, tid, event):
        observed.append((tid, event))

    monkeypatch.setattr(scrobbles_module, "update_playback_stats", no_op_writer)
    response = _post(client, [_item("b-e", track_id)])
    assert response.json() == {"applied": 1, "duplicated": 0, "rejected": []}
    assert observed == [(track_id, "played")]  # the batch really called the wrapper
    row = (
        await db.query(
            "SELECT play_count, skip_count, last_played, last_skipped FROM tracks WHERE id = ?",
            (track_id,),
        )
    )[0]
    assert (row["play_count"], row["skip_count"]) == (0, 0)
    assert row["last_played"] is None and row["last_skipped"] is None
    # Nothing else entered the table either (the no-op wrote nothing, and the
    # batch has no second write path).
    total = await db.scalar("SELECT COUNT(*) FROM tracks")
    assert total == 1  # only the seeded member


async def test_dump_can_see_a_minted_row(app_pair, monkeypatch):
    """Claim pin for the negative test above (AGENTS.md: confirm the harness
    can see a known-present thing): an injected writer that INSERTS is
    visible in the same dumps, so "no row appeared" in the no-op test is a
    claim about the batch, not about blind assertions."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-b2")

    async def inserting_writer(database, tid, event):
        await database.execute(
            "INSERT INTO tracks (provider, provider_item_id, title, date_added)"
            " VALUES ('probe', ?, 'minted', '2026-01-01T00:00:00.000000Z')",
            (f"probe-{tid}-{event}",),
        )

    monkeypatch.setattr(scrobbles_module, "update_playback_stats", inserting_writer)
    response = _post(client, [_item("b2-e", track_id)])
    assert response.json()["applied"] == 1
    minted = await db.query("SELECT id FROM tracks WHERE provider = 'probe'")
    assert len(minted) == 1, "the dump cannot see a row written through the wrapper"


async def test_replay_moves_nothing_byte_compare(app_pair):
    """AC 1 (byte-compare pin): the REPLAY after the first response moved
    NOTHING — every table (counters, ``last_played``/``last_skipped``, the
    event rows, everything else) dumps byte-identical, and the replay reports
    the identical per-item shape."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-c")
    items = [
        _item("c-1", track_id, "played"),
        _item("c-2", track_id, "skipped"),
        _item("c-3", 999_999, "played"),  # rejected both times, identically
    ]
    first = _post(client, items)
    assert first.json() == {
        "applied": 2,
        "duplicated": 0,
        "rejected": [{"event_id": "c-3", "error": "track_not_found"}],
    }
    stable = await _dump(db)

    replay = _post(client, items)
    assert replay.status_code == 200
    assert replay.json() == {
        "applied": 0,
        "duplicated": 2,
        "rejected": [{"event_id": "c-3", "error": "track_not_found"}],
    }
    # The byte-compare: the full dump — counters AND last_played/last_skipped
    # AND the scrobble rows — unchanged by the replay.
    assert await _dump(db) == stable

    # A replay with the items REORDERED and duplicates inside one batch still
    # moves nothing: the second copy of c-1 is a seen key inside the same run.
    shuffled = _post(client, [_item("c-2", track_id, "played"), _item("c-1", track_id, "played")])
    assert shuffled.json() == {"applied": 0, "duplicated": 2, "rejected": []}
    assert await _dump(db) == stable


async def test_unknown_track_rejects_without_any_write(app_pair):
    """D6: missing row → per-item ``track_not_found``, nothing applied, and
    — the D6 rejection — NO (c)-trigger insert (invariant 2)."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    before = await _dump(db)

    response = _post(client, [_item("x-1", 123_456), _item("x-2", 123_457, "skipped")])
    assert response.status_code == 200
    assert response.json() == {
        "applied": 0,
        "duplicated": 0,
        "rejected": [
            {"event_id": "x-1", "error": "track_not_found"},
            {"event_id": "x-2", "error": "track_not_found"},
        ],
    }
    assert await _dump(db) == before
    # The rejected event_ids are NOT recorded as applied: a later real row
    # with those ids still applies (the rejection is not a burn).
    track_id = await _member(db, USER_A, "local", "u6-x")
    late = _post(client, [_item("x-1", track_id)])
    assert late.json() == {"applied": 1, "duplicated": 0, "rejected": []}


async def test_reject_holds_under_insert_probe(app_pair, monkeypatch):
    """AC 2 (mutation): the D6 rejection holds under an allow-insert probe.
    Lying to the batch's own existence check — claiming a missing row EXISTS —
    must still not produce a tracks row: the batch contains no insert path of
    its own, and the imported writer's own ``_require_track`` refuses, inside
    the item's transaction, leaving zero writes behind (per-item atomicity: no
    applied record without its counters)."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    before = await _dump(db)

    # Un-probed: reject, zero writes (belt on braces for the previous test).
    rejected = _post(client, [_item("m-1", 654_321)])
    assert rejected.json()["rejected"] == [{"event_id": "m-1", "error": "track_not_found"}]
    assert rejected.json()["applied"] == 0
    assert await _dump(db) == before

    # Probed: the check lies -> the batch reaches the writer with a
    # nonexistent id. The writer's own membership check raises (the impossible
    # arm, a 500 observed via raise_server_exceptions=False), and NOTHING was
    # written: no minted track, no scrobble record. If the batch carried its
    # own lazy insert (the D6-rejected (c)-trigger), this is exactly where a
    # row would appear.
    async def allow_all(database, track_id):
        return True

    monkeypatch.setattr(scrobbles_module, "_track_exists", allow_all)
    client._transport.raise_server_exceptions = False
    probed = _post(client, [_item("m-1", 654_321)])
    assert probed.status_code == 500, (probed.status_code, probed.text)
    after = await _dump(db)
    assert after["tracks"] == before["tracks"], "the batch inserted a tracks row of its own"
    assert after["sync_scrobble_events"] == before["sync_scrobble_events"], (
        "a scrobble record was written without its counter update"
    )


async def test_event_id_unique_per_user(app_pair):
    """D6's frozen pin: uniqueness is PER USER — the same ``event_id`` under a
    second credential applies independently."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    shared = await _member(db, USER_A, "local", "u6-shared")

    first = _post(client, [_item("same-key", shared)])
    assert first.json() == {"applied": 1, "duplicated": 0, "rejected": []}
    second = _post(client, [_item("same-key", shared)], key=KEY_B)
    assert second.json() == {"applied": 1, "duplicated": 0, "rejected": []}
    # And each user's own replay is a duplicate again.
    assert _post(client, [_item("same-key", shared)]).json()["duplicated"] == 1
    assert _post(client, [_item("same-key", shared)], key=KEY_B).json()["duplicated"] == 1
    rows = await db.query(
        "SELECT user_id FROM sync_scrobble_events WHERE event_id = 'same-key' ORDER BY user_id"
    )
    assert [row["user_id"] for row in rows] == [USER_A, USER_B]


async def test_applied_at_is_a_now_utc_stamp(app_pair):
    """Invariant 16: ``applied_at`` arrives from ``now_utc()`` at apply time —
    the fixed-width UTC ISO-8601 shape, stamped per applied item."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-stamp")
    _post(client, [_item("s-1", track_id)])
    rows = await db.query("SELECT applied_at FROM sync_scrobble_events WHERE event_id = 's-1'")
    assert len(rows) == 1
    assert _NOW_UTC.match(rows[0]["applied_at"]), rows[0]["applied_at"]


async def test_empty_batch_is_the_identity_200(app_pair):
    """Frozen: empty list → 200 ``{applied: 0, duplicated: 0, rejected: []}`` —
    and writes nothing."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    before = await _dump(db)
    response = _post(client, [])
    assert response.status_code == 200
    assert response.json() == {"applied": 0, "duplicated": 0, "rejected": []}
    assert await _dump(db) == before


# ------------------------------------------------------------- request strictness


@pytest.mark.parametrize(
    ("mutate", "label"),
    [
        (lambda tid: {"event_id": "t", "track_id": True, "event": "played"}, "bool track_id"),
        (lambda tid: {"event_id": "t", "track_id": 1.0, "event": "played"}, "float track_id"),
        (lambda tid: {"event_id": "t", "track_id": str(tid), "event": "played"}, "str track_id"),
        (
            lambda tid: {"event_id": "t", "track_id": 2**63, "event": "played"},
            "over-ceiling track_id (2**63)",
        ),
        (
            lambda tid: {"event_id": "t", "track_id": 2**70, "event": "played"},
            "over-ceiling track_id (2**70)",
        ),
        (lambda tid: {"event_id": "t", "track_id": -1, "event": "played"}, "negative track_id"),
        (lambda tid: {"event_id": "t", "track_id": tid, "event": True}, "bool event"),
        (lambda tid: {"event_id": "t", "track_id": tid, "event": "PLAYED"}, "wrong-case event"),
        (lambda tid: {"event_id": "t", "track_id": tid, "event": "finished"}, "unknown event"),
        (lambda tid: {"event_id": "t", "track_id": tid}, "missing event"),
        (lambda tid: {"track_id": tid, "event": "played"}, "missing event_id"),
        (lambda tid: {"event_id": "", "track_id": tid, "event": "played"}, "empty event_id"),
        (
            lambda tid: {"event_id": "x" * 65, "track_id": tid, "event": "played"},
            "65-char event_id",
        ),
        (lambda tid: {"event_id": 5, "track_id": tid, "event": "played"}, "int event_id"),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
async def test_strict_body_arms_are_422(app_pair, mutate, label):
    """Frozen strictness: bools/floats/strings are 422s — a 422 that costs no
    DB work (the whole dump stays byte-identical)."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-strict")
    before = await _dump(db)
    response = _post(client, [mutate(track_id)])
    assert response.status_code == 422, (label, response.status_code, response.text)
    assert await _dump(db) == before


async def test_64_char_event_id_is_accepted(app_pair):
    """The 1..64 bound's inside edge (the 65-char arm above pins the outside)."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-64")
    response = _post(client, [_item("y" * 64, track_id)])
    assert response.json() == {"applied": 1, "duplicated": 0, "rejected": []}


async def test_501_items_is_422_500_is_not(app_pair):
    """D6's ceiling: >500 items is a 422, 500 is a normal batch (both refusals
    are shape-level: the dump proves nothing ran for the 501)."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-big")
    before = await _dump(db)

    big = _post(client, [_item(f"big-{i}", track_id) for i in range(501)])
    assert big.status_code == 422
    assert await _dump(db) == before

    exact = _post(client, [_item(f"ex-{i}", track_id) for i in range(500)])
    assert exact.status_code == 200
    assert exact.json() == {"applied": 500, "duplicated": 0, "rejected": []}


async def test_missing_items_key_is_422(app_pair):
    """The frozen body names the key: a body without ``items`` is the client's
    shape error, not a silent no-op."""
    client, _ = app_pair
    await _seed(client.app.state.db)
    response = client.post(SCROBBLES, json={}, headers=_bearer(KEY_A))
    assert response.status_code == 422


# ------------------------------------------------------ ingress duality & mixing


async def test_batch_is_ingress_dual(app_pair):
    """Invariants 10/14: the route rides the X-Ingress-Path middleware — bare
    and prefixed answers are byte-identical (per-user counters make the two
    calls distinct events, so compare the SHAPE and effects)."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-dual")

    bare = _post(client, [_item("d-1", track_id)])
    prefixed = client.post(
        SCROBBLES,
        json={"items": [_item("d-2", track_id)]},
        headers={**_bearer(KEY_A), **INGRESS},
    )
    assert bare.status_code == prefixed.status_code == 200
    assert bare.json() == prefixed.json() == {"applied": 1, "duplicated": 0, "rejected": []}
    row = (await db.query("SELECT play_count FROM tracks WHERE id = ?", (track_id,)))[0]
    assert row["play_count"] == 2


async def test_mixed_batch_reports_per_item(app_pair):
    """D6's mixed answer: applied, duplicated and rejected in ONE batch, each
    counted per item (no whole-batch atomicity — the applied siblings stayed
    applied beside the rejected item)."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-mix")
    _post(client, [_item("mix-seen", track_id)])

    response = _post(
        client,
        [
            _item("mix-new", track_id),
            _item("mix-seen", track_id),
            _item("mix-ghost", 424_242),
            _item("mix-new-2", track_id, "skipped"),
        ],
    )
    assert response.json() == {
        "applied": 2,
        "duplicated": 1,
        "rejected": [{"event_id": "mix-ghost", "error": "track_not_found"}],
    }
    row = (await db.query("SELECT play_count, skip_count FROM tracks WHERE id = ?", (track_id,)))[0]
    assert (row["play_count"], row["skip_count"]) == (2, 1)


# ----------------------------------------------- cross-request overlap (F1)
#
# Invariant 17's CAVEAT: ``transaction()`` is a connection-state reentrancy,
# so a per-item frame that straddles awaits absorbs another in-flight
# request's writes, and a rollback there erases writes whose caller already
# saw a 200. The batch's own ``(user_id, event_id)`` PRIMARY KEY is exactly
# such a mid-batch failure source: two overlapping copies of one event_id (a
# crash-before-ack resend, which docs/offline-sync.md explicitly allows) mean
# one insert necessarily loses. The pre-review code raised IntegrityError and
# its ROLLBACK ate the winner's committed-so-far counter + ledger row, so the
# loser's caller saw applied:1 while NOTHING was written. The fix makes
# rollback unreachable (every refusal decided before the frame; the ledger
# insert is conflict-safe and FIRST), so the end state is deterministic no
# matter which request wins.
#
# The adversarial schedule is forced, not waited for: the loser's seen-check
# is monkeypatched to MISS — that IS the overlap window (the winner had not
# committed when the loser checked), which a timing-based test would hit only
# intermittently. Then the ledger insert meets the winner's committed row
# head-on, and the ONLY thing that decides the outcome is whether that insert
# is conflict-safe.


async def _overlap_loses_via_conflict_safe_insert(app_pair, monkeypatch):
    """Shared driver for the two overlap pins: seed one member, then run the
    batch TWICE for the same event_id with the second run's seen-check forced
    to MISS (the overlap window). Return the second run's outcome."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-overlap")
    event_id = "ov-1"

    first = _post(client, [_item(event_id, track_id)])
    assert first.json() == {"applied": 1, "duplicated": 0, "rejected": []}

    # Force the loser's seen-check to miss: this is precisely the interleaving
    # where it started before the winner committed.
    monkeypatch.setattr(
        scrobbles_module,
        "_SEEN_EVENT",
        "SELECT 1 FROM sync_scrobble_events WHERE user_id = ? AND event_id = ? AND 0",
    )
    outcome = await scrobbles_module.apply_scrobble_batch(
        db, USER_A, [scrobbles_module.ScrobbleItem(event_id, track_id, "played")]
    )
    return client, db, track_id, event_id, outcome


async def test_forced_overlap_reports_duplicated_and_keeps_the_write(app_pair, monkeypatch):
    """F1: under the adversarial schedule the loser reports ``duplicated`` and
    the winner's ledger row + counter survive — applied exactly once overall.
    (The counter is NOT re-moved for the loser: ``rowcount == 0`` short-circuits
    before ``update_playback_stats``.)"""
    _client, db, track_id, event_id, outcome = await _overlap_loses_via_conflict_safe_insert(
        app_pair, monkeypatch
    )
    assert outcome.applied == 0, outcome
    assert outcome.duplicated == 1, outcome  # the honest answer, not a 500, not applied:1
    assert outcome.rejected == [], outcome
    ledger = await db.query(
        "SELECT applied_at FROM sync_scrobble_events WHERE user_id = ? AND event_id = ?",
        (USER_A, event_id),
    )
    assert len(ledger) == 1, ledger  # the winner's acked write is NOT rolled back
    row = (await db.query("SELECT play_count FROM tracks WHERE id = ?", (track_id,)))[0]
    assert row["play_count"] == 1, row  # applied EXACTLY once across winner + loser


async def test_overlap_reproduces_the_bug_without_the_fix(app_pair, monkeypatch):
    """Claim pin for the test above (AGENTS.md's negative-test rule): swap the
    conflict-safe insert for the RAW one the pre-review code used and the same
    forced overlap must fail — ``IntegrityError`` instead of a clean
    ``duplicated``. Green here means the pin really sees the collision."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-overlap-pin")
    event_id = "ov-pin"
    assert _post(client, [_item(event_id, track_id)]).json()["applied"] == 1

    monkeypatch.setattr(
        scrobbles_module,
        "_SEEN_EVENT",
        "SELECT 1 FROM sync_scrobble_events WHERE user_id = ? AND event_id = ? AND 0",
    )
    monkeypatch.setattr(
        scrobbles_module,
        "_INSERT_EVENT_IF_ABSENT",
        "INSERT INTO sync_scrobble_events (event_id, user_id, track_id, applied_at)"
        " VALUES (?, ?, ?, ?)",
    )
    with pytest.raises(Exception) as raised:  # sqlite3.IntegrityError escapes
        await scrobbles_module.apply_scrobble_batch(
            db, USER_A, [scrobbles_module.ScrobbleItem(event_id, track_id, "played")]
        )
    assert "UNIQUE" in str(raised.value).upper(), raised.value


async def test_concurrent_identical_posts_converge(app_pair):
    """F1 at the wire: two REAL concurrent copies of one batch (the shape the
    single-request suite structurally cannot reach) — no 500, applied exactly
    once across both callers, ledger row and counter intact. Repeated several
    times because the interleaving is scheduling-dependent; the fix's whole
    point is that every interleaving lands in the same place. ``test_ha_listener``
    is the precedent for ``asyncio.gather`` + ``httpx.ASGITransport``."""
    client, _ = app_pair
    app = client.app
    db = app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-concurrent")
    items = [_item("ov-c", track_id)]
    headers = _bearer(KEY_A)

    for attempt in range(8):
        await db.execute("DELETE FROM sync_scrobble_events")
        await db.execute(
            "UPDATE tracks SET play_count = 0, last_played = NULL WHERE id = ?", (track_id,)
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as ac:
            pair = await asyncio.gather(
                ac.post(SCROBBLES, json={"items": items}, headers=headers),
                ac.post(SCROBBLES, json={"items": items}, headers=headers),
                return_exceptions=True,
            )
        for response in pair:
            assert not isinstance(response, BaseException), (attempt, response)
            assert response.status_code == 200, (attempt, response.status_code, response.text)
        bodies = [pair[0].json(), pair[1].json()]
        assert sum(b["applied"] for b in bodies) == 1, (attempt, bodies)
        assert sum(b["duplicated"] for b in bodies) == 1, (attempt, bodies)
        assert all(b["rejected"] == [] for b in bodies), (attempt, bodies)
        assert await db.scalar("SELECT COUNT(*) FROM sync_scrobble_events") == 1, attempt
        row = (await db.query("SELECT play_count FROM tracks WHERE id = ?", (track_id,)))[0]
        assert row["play_count"] == 1, (attempt, row)


# ----------------------------------------------- track_id SQLite-INTEGER bound (F2)
#
# The carried-(d) rule, spelled out for the sibling route at
# ``api._parse_track_id``: an id outside the SQLite INTEGER domain
# ``[0, MAX_SQLITE_INT]`` cannot be a ``tracks.id`` AND cannot bind — an
# unbound ``StrictInt`` let ``2**63`` reach ``_track_exists`` → ``Database
# .scalar`` and raise ``OverflowError`` INSIDE the handler, surfacing as a 500
# that killed the whole batch (its applied siblings already committed, so the
# per-item report the client needed was gone). The fix is at the request model
# (``api.ScrobbleItemIn``), beside the existing strictness arms: a malformed id
# is a whole-batch 422 with NOTHING run, exactly like bool/float/str track_id
# and the >500-items ceiling. A 422 — never a 500 — is this route's posture for
# a malformed field.


@pytest.mark.parametrize(
    ("track_id", "label"),
    [
        (2**63, "one past the INTEGER ceiling"),
        (2**64, "far past the ceiling"),
        (2**70, "2**70"),
        (10**30, "10**30"),
        (10**300, "10**300"),
        (-(2**63) - 1, "one below the INTEGER floor"),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
async def test_out_of_range_track_id_is_a_422_never_a_500(app_pair, track_id, label):
    """F2: an id outside ``[0, MAX_SQLITE_INT]`` is a shape error — FastAPI's
    own 422 (the ``ge``/``le`` bound), and a 422 that costs no DB work (the
    whole dump stays byte-identical, the applied siblings are NOT half-written).
    The pre-review code answered these three with a bare 500."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    before = await _dump(db)
    response = _post(client, [_item("f2-ceiling", track_id)])
    assert response.status_code == 422, (label, response.status_code, response.text)
    assert await _dump(db) == before


async def test_huge_digit_track_id_is_422_before_it_can_be_a_500(app_pair):
    """F2's far edge, sent as a RAW digit literal (not a Python int, which
    3.11+ caps at 4300 digits). 4300 nines parses as JSON, then hits the
    ``le=MAX_SQLITE_INT`` bound → 422. Past 4300 digits the JSON body itself
    does not parse → FastAPI's 400. Both are structured refusals at the
    boundary; neither is the OverflowError 500, and neither runs any SQL."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    before = await _dump(db)
    within_parse = client.post(
        SCROBBLES,
        content='{"items":[{"event_id":"g","track_id":' + "9" * 4300 + ',"event":"played"}]}',
        headers={**_bearer(KEY_A), "Content-Type": "application/json"},
    )
    assert within_parse.status_code == 422, (within_parse.status_code, within_parse.text[:80])
    past_parse = client.post(
        SCROBBLES,
        content='{"items":[{"event_id":"g","track_id":' + "9" * 4301 + ',"event":"played"}]}',
        headers={**_bearer(KEY_A), "Content-Type": "application/json"},
    )
    assert past_parse.status_code == 400, (past_parse.status_code, past_parse.text[:80])
    assert await _dump(db) == before  # neither arm ran any SQL


async def test_in_range_edge_track_ids_reach_the_no_row_answer(app_pair):
    """The inside edges of the bound: the ceiling value itself and ``0`` are
    in range, so they are NOT shape errors — they bind, reach ``_track_exists``,
    and get the per-item ``track_not_found`` D6 gives a track with no row. The
    bound is a bindability bound, not a positive-id policy: ``0`` is a legal id
    that simply has no ``tracks`` row."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    for track_id in (0, MAX_SQLITE_INT):
        response = _post(client, [_item(f"edge-{track_id}", track_id)])
        assert response.status_code == 200, (track_id, response.status_code, response.text)
        assert response.json() == {
            "applied": 0,
            "duplicated": 0,
            "rejected": [{"event_id": f"edge-{track_id}", "error": "track_not_found"}],
        }


async def test_one_out_of_range_id_refuses_the_whole_batch(app_pair):
    """F2's blast radius — and the improvement over the pre-review 500. The
    bound lives on the request model, so ONE over-ceiling id is a whole-batch
    422 with NOTHING run: unlike the old 500, whose applied siblings had
    already committed (losing the report the client needed), the good siblings
    here do NOT half-apply — the dump is byte-identical and the client gets a
    single clean shape error to fix before retrying. This is the same shape-level
    posture as ``test_501_items_is_422_500_is_not``."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u6-abort")
    before = await _dump(db)
    response = _post(
        client,
        [
            _item("ok-1", track_id),
            _item("bad", 2**63),
            _item("ok-2", track_id, "skipped"),
        ],
    )
    assert response.status_code == 422, response.text
    assert await _dump(db) == before  # nothing ran — no half-applied siblings


# ------------------------------------------- sync history (multi-user-ui-stats U2)
#
# Intent 9 D2's third writer: the APPLIED arm records the per-user sibling of
# the global counter move — one ``playback_history`` row per applied item,
# ``source='sync'``, attributed to the credential row's ``user_id`` (invariant
# 33 — never a header), inside the SAME per-item transaction (invariant 36's
# sync arm: no swallowing, counter + ledger row + history row commit together
# or not at all). The duplicated/rejected arms write nothing — the byte-compare
# above now covers ``playback_history`` for exactly that claim.


async def _history_rows(db):
    return await db.query(
        "SELECT user_id, track_id, kind, source, occurred_at FROM playback_history ORDER BY rowid"
    )


async def test_applied_items_land_one_history_row_each(app_pair):
    """AC 1: a batch of one ``played`` and one ``skipped`` item leaves exactly
    two rows — the credential's user, kinds ``play``/``skip`` mapped from the
    event keyword, ``source='sync'``, ``occurred_at`` an invariant-16
    ``now_utc()`` stamp taken at apply time (bracketed, not just shaped)."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u9-a")
    before = await db.query("SELECT * FROM playback_history")
    stamp_start = now_utc()

    response = _post(
        client,
        [_item("h-play", track_id, "played"), _item("h-skip", track_id, "skipped")],
    )
    assert response.status_code == 200
    assert response.json() == {"applied": 2, "duplicated": 0, "rejected": []}

    rows = await _history_rows(db)
    assert [(r["user_id"], r["track_id"], r["kind"], r["source"]) for r in rows] == [
        (USER_A, track_id, "play", "sync"),
        (USER_A, track_id, "skip", "sync"),
    ]  # one row per applied item, request order, credential-row attribution
    assert before == []
    for row in rows:
        assert _NOW_UTC.match(row["occurred_at"]), row["occurred_at"]
        assert stamp_start <= row["occurred_at"] <= now_utc(), row["occurred_at"]


async def test_replay_and_rejection_write_no_history_rows(app_pair):
    """AC 2 (byte-compare): the replay that reports ``duplicated`` leaves the
    history table byte-identical (now part of ``_TABLES``), and a
    ``track_not_found`` refusal adds no row — the duplicated/rejected arms of
    intent 8 stay write-free with the new table inside the compared set."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u9-b")
    items = [
        _item("hb-play", track_id, "played"),
        _item("hb-skip", track_id, "skipped"),
        _item("hb-ghost", 999_999),  # rejected both times, identically
    ]
    first = _post(client, items)
    assert first.json() == {
        "applied": 2,
        "duplicated": 0,
        "rejected": [{"event_id": "hb-ghost", "error": "track_not_found"}],
    }
    assert len(await _history_rows(db)) == 2
    stable = await _dump(db)

    replay = _post(client, items)
    assert replay.json() == {
        "applied": 0,
        "duplicated": 2,
        "rejected": [{"event_id": "hb-ghost", "error": "track_not_found"}],
    }
    assert await _dump(db) == stable  # playback_history included: zero new rows

    # A fresh rejection is a refusal, not a burn: no row for a never-applied key.
    refused = _post(client, [_item("hb-late-ghost", 888_888, "skipped")])
    assert refused.json()["rejected"] == [{"event_id": "hb-late-ghost", "error": "track_not_found"}]
    assert await _dump(db) == stable


async def test_history_row_rolls_back_with_its_item(app_pair, monkeypatch):
    """AC 3 (crash probe): forcing ``history.record`` to raise on item #2 means
    item #2 moved NO counter and minted NO ledger row — its three writes are
    one all-or-nothing unit — while item #1 stays fully applied (per-item, not
    per-batch, atomicity). Driven at the wire: this surface does not swallow
    (invariant 36's sync arm), so the batch dies as a 500.
    """
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u9-c")
    calls: list[str] = []
    real_record = scrobbles_module.history.record

    async def boom(database, user_id, track_id_, kind, source):
        calls.append(kind)
        if len(calls) == 2:
            raise RuntimeError("history crash point")
        return await real_record(database, user_id, track_id_, kind, source)

    monkeypatch.setattr(scrobbles_module.history, "record", boom)
    client._transport.raise_server_exceptions = False
    response = _post(
        client,
        [
            _item("c-1", track_id, "played"),
            _item("c-2", track_id, "skipped"),
            _item("c-3", track_id, "played"),
        ],
    )
    assert response.status_code == 500, (response.status_code, response.text)
    assert calls == ["play", "skip"]  # the fault really fired at item #2

    # Item #1: fully applied — counter, ledger row AND history row all present.
    row = (await db.query("SELECT play_count, skip_count FROM tracks WHERE id = ?", (track_id,)))[0]
    assert (row["play_count"], row["skip_count"]) == (1, 0), row
    ledger = await db.query(
        "SELECT event_id FROM sync_scrobble_events WHERE user_id = ? ORDER BY event_id", (USER_A,)
    )
    assert [entry["event_id"] for entry in ledger] == ["c-1"]
    assert [(r["kind"], r["source"]) for r in await _history_rows(db)] == [("play", "sync")]
    # Item #3 never ran — the batch died at #2 (no whole-batch atomicity claim:
    # #1's writes survived the sibling's failure).


async def test_history_statement_sits_inside_the_item_frame(app_pair, monkeypatch):
    """The structural complement to the crash probe (invariant 36 (d)): a
    read-only ledger on the shared connection shows the applied item's
    ``BEGIN``, ledger INSERT, counter UPDATE, history INSERT and ``COMMIT`` as
    ONE frame in that order. Hoisting the ``history.record`` call out of the
    ``async with db.transaction():`` — which the crash probe alone cannot see,
    because the hoisted writer still runs inside a transaction of its own —
    reads ``BEGIN LEDGER COUNTER COMMIT ROW`` and fails here."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u9-d")

    def classify(sql: object) -> str | None:
        if not isinstance(sql, str):
            return None
        text = " ".join(sql.split()).upper()
        head = text.split(" ", 1)[0]
        if head in ("BEGIN", "COMMIT", "ROLLBACK"):
            return head
        if text.startswith("INSERT INTO SYNC_SCROBBLE_EVENTS"):
            return "LEDGER"
        if text.startswith("UPDATE TRACKS"):
            return "COUNTER"
        if text.startswith("INSERT INTO PLAYBACK_HISTORY"):
            return "ROW"
        return None

    ledger: list[str] = []
    real_execute = db.conn.execute

    async def spy(sql, params=()):
        label = classify(sql)
        if label is not None:
            ledger.append(label)
        return await real_execute(sql, params)

    monkeypatch.setattr(db.conn, "execute", spy)
    response = _post(client, [_item("d-1", track_id, "played")])
    assert response.json() == {"applied": 1, "duplicated": 0, "rejected": []}
    assert ledger == ["BEGIN", "LEDGER", "COUNTER", "ROW", "COMMIT"], (
        "the sync history INSERT did not sit inside its item's frame: " + " ".join(ledger)
    )
    rows = await _history_rows(db)
    assert [(r["user_id"], r["kind"], r["source"]) for r in rows] == [(USER_A, "play", "sync")], (
        "the ledger would be vacuous if nothing had been written"
    )


async def test_history_attribution_follows_the_credential(app_pair):
    """AC 4: intent 8's per-user-uniqueness pin extended to history — the same
    ``event_id`` under a second credential applies independently and each row
    names its OWN credential's user (invariants 33/36: attribution is the
    credential row, never a header)."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    shared = await _member(db, USER_A, "local", "u9-e")

    assert _post(client, [_item("same-key", shared, "played")]).json()["applied"] == 1
    assert _post(client, [_item("same-key", shared, "skipped")], key=KEY_B).json()["applied"] == 1
    rows = await _history_rows(db)
    assert [(r["user_id"], r["kind"], r["source"]) for r in rows] == [
        (USER_A, "play", "sync"),
        (USER_B, "skip", "sync"),
    ]
    # Each user's own replay stays a duplicate and writes nothing new.
    _post(client, [_item("same-key", shared)])
    _post(client, [_item("same-key", shared)], key=KEY_B)
    assert await _history_rows(db) == rows


async def test_history_is_the_counters_sibling_not_a_second_counter(app_pair, monkeypatch):
    """AC 5 (the (c)-trigger boundary): with the sanctioned writer swapped for
    a no-op, the history row STILL lands but NO counter moves — history is the
    per-user sibling of ``update_playback_stats``, never a second counter path
    (invariants 6/36)."""
    client, _ = app_pair
    db = client.app.state.db
    await _seed(db)
    track_id = await _member(db, USER_A, "local", "u9-f")
    observed: list[tuple] = []

    async def no_op_writer(database, tid, event):
        observed.append((tid, event))

    monkeypatch.setattr(scrobbles_module, "update_playback_stats", no_op_writer)
    response = _post(client, [_item("f-1", track_id, "played")])
    assert response.json() == {"applied": 1, "duplicated": 0, "rejected": []}
    assert observed == [(track_id, "played")]  # the batch still called the wrapper

    row = (
        await db.query(
            "SELECT play_count, skip_count, last_played, last_skipped FROM tracks WHERE id = ?",
            (track_id,),
        )
    )[0]
    assert (row["play_count"], row["skip_count"]) == (0, 0), row
    assert row["last_played"] is None and row["last_skipped"] is None
    # ...while the per-user row landed anyway: the two writes are independent
    # paths that merely share the commit, not one driving the other.
    assert [(r["user_id"], r["kind"], r["source"]) for r in await _history_rows(db)] == [
        (USER_A, "play", "sync")
    ]


# ------------------------------------------------------------- schema v7 (R7)


def test_migrations_ship_the_v7_tuple():
    """v7 arrives through MIGRATIONS (R7): the version list is exactly the six
    tuples (v8 — playback_history — added by multi-user-ui-stats unit 01, v9 —
    ma_credentials — by app-distribution unit 05) and SCHEMA_VERSION tracks
    it."""
    assert [version for version, _ in MIGRATIONS] == [4, 5, 6, 7, 8, 9]
    assert SCHEMA_VERSION == 9


async def test_base_statements_alone_never_create_sync_scrobble_events(tmp_path):
    """The pre-MIGRATIONS pin (v4/v6 precedent, ``test_db_migrate``'s pattern):
    base STATEMENTS do not carry the v7 table, only ``migrate()`` adds it, and
    a second ``migrate()`` is a no-op."""
    database = Database(tmp_path / "v6-shape.db")
    await database.open()
    try:
        for statement in STATEMENTS:
            await database.execute(statement)
        for version in (3, 4, 5, 6):
            await database.execute(
                "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                (version, "2026-01-01T00:00:00Z"),
            )
        assert (
            await database.query(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='sync_scrobble_events'"
            )
            == []
        ), "base STATEMENTS must not carry the v7 table (R7)"

        await database.migrate()

        async def versions():
            rows = await database.query("SELECT version FROM schema_version ORDER BY version")
            return [row["version"] for row in rows]

        assert await versions() == [3, 4, 5, 6, 7, 8, 9]
        before = await database.query(
            "SELECT type, name, sql FROM sqlite_master WHERE name = 'sync_scrobble_events'"
        )
        assert before, "migrate() must create the v7 table"

        await database.migrate()
        assert (
            await database.query(
                "SELECT type, name, sql FROM sqlite_master WHERE name = 'sync_scrobble_events'"
            )
            == before
        ), "a second migrate() must not change the v7 table"
        assert await versions() == [3, 4, 5, 6, 7, 8, 9]
    finally:
        await database.close()


async def test_sync_scrobble_events_pragma_shape(db):
    """The frozen DDL's PRAGMA shape: four NOT NULL columns in the frozen
    order and the composite PRIMARY KEY (user_id, event_id) — the per-user
    idempotency scope, structurally. ``pk`` is the position WITHIN the PK
    declaration, so the table order and the PK order are both pinned here."""
    rows = await db.query("PRAGMA table_info(sync_scrobble_events)")
    assert [(row["name"], row["type"], row["notnull"], row["pk"]) for row in rows] == [
        ("event_id", "TEXT", 1, 2),
        ("user_id", "TEXT", 1, 1),
        ("track_id", "INTEGER", 1, 0),
        ("applied_at", "DATETIME", 1, 0),
    ]


async def test_duplicate_key_is_refused_per_user(db):
    """The PRIMARY KEY is live, not decorative: the same (user_id, event_id)
    is refused, the same event_id under another user is not."""
    await db.execute(
        "INSERT INTO sync_scrobble_events (event_id, user_id, track_id, applied_at)"
        " VALUES ('dup', 'u-a', 1, '2026-01-01T00:00:00.000000Z')"
    )
    with pytest.raises(Exception) as raised:
        await db.execute(
            "INSERT INTO sync_scrobble_events (event_id, user_id, track_id, applied_at)"
            " VALUES ('dup', 'u-a', 2, '2026-01-01T00:00:00.000000Z')"
        )
    assert "UNIQUE" in str(raised.value).upper()
    await db.execute(
        "INSERT INTO sync_scrobble_events (event_id, user_id, track_id, applied_at)"
        " VALUES ('dup', 'u-b', 1, '2026-01-01T00:00:00.000000Z')"
    )
    assert await db.scalar("SELECT COUNT(*) FROM sync_scrobble_events WHERE event_id = 'dup'") == 2
