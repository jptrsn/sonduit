"""Offline-sync journey (local-file-sync unit-06): the whole surface in one walk.

One test, through the real ``create_app`` — MockMA + CONNECTED MockHA + a
temp media dir — with the environment set EXACTLY to the container shape:
the credential row arrives through the lifespan's options bootstrap
(SUBSONIC_USERNAME/PASSWORD/API_KEYS, as the Supervisor's options bridge
would export them), never through a direct ``upsert_bootstrap``; the two
sync options are set the way ``app/config.yaml``'s options would set them.
The harness mirrors ``test_sync_file_redirect.py``'s ``_built_app`` (the
MockHA-on-its-own-thread pattern that thread note explains).

The walk (issue #44's frozen sequence): seed → playlist → manifest
(eligible + budget) → per-file 302 → offline replay batch (apply, then
REPLAY: counters byte-identical) → counters moved EXACTLY the expected
amounts → every table beyond the ``tracks`` counters and the two sync
tables unchanged (invariants 2/6).

The docs pin: ``docs/offline-sync.md``'s sample responses for ping, the
manifest, and the three scrobble arms are asserted here — the acceptance
criterion "every sample response byte-matches a test pin". The ``DOC_*``
constants are the values the docs print; the journey freezes what it can
(file content, disk mtime via ``os.utime``, the playlist stamp via a
scoped ``playlists.now_utc`` patch, insertion order for the 1/2 ids) and
pins the rest by shape (the run-dependent ``now_utc()`` stamps of the
applied events and counters).
"""

import asyncio
import hashlib
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app.db import add_items, create_playlist, get_or_insert_track
from app.db import playlists as playlists_module
from app.db.database import now_utc
from app.ha import media_signing
from app.ha.config import HAConfig
from app.main import create_app
from tests.ha_ws_mock import DEFAULT_RESOLVE_MEDIA_RESULT, RESOLVE_MEDIA, MockHAServer
from tests.ma_fixtures import LOCAL, SPOTIFY, MockMA

USER_ID = "default"  # main._bootstrap_subsonic_credentials' DEFAULT_USER_ID
KEY = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0"  # the docs' sample key
USERNAME = "journey"
PASSWORD = "sesame-journey"

# The container-shape environment (app/config.yaml's options, as invariant
# 20's bridge exports them). MEDIA_ROOT is the MA scan root; the temp share
# stands in for the ``map: {type: media, path: /media}`` mount, which the
# tests cannot ask the Supervisor for (NOT VERIFIED checklist in the docs).
MEDIA_ROOT = "/media"

ELIGIBLE = (LOCAL, "f-1")  # ma_fixtures.LOCAL_TRACK -> /media/local/.../one.flac
STREAMING = (SPOTIFY, "T1")  # mapping-less -> not_local_file

_NOW_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")
_SHA1 = re.compile(r"^[0-9a-f]{40}$")

HA_SIGNED_URL = DEFAULT_RESOLVE_MEDIA_RESULT["url"]

# ------------------------------------------------------------- docs byte-pin
# The values docs/offline-sync.md prints. The journey's file is exactly
# DOC_MEMBER_SIZE bytes of _file_bytes() (its sha256 is DOC_MEMBER_SHA256),
# the disk mtime is frozen to DOC_MTIME_DISK (os.utime), the playlist stamp
# is frozen through a scoped playlists.now_utc patch, and the seeded rows
# are ids 1 and 2 — so the manifest body is reproducible and the docs'
# sample IS the response. Only the batch's own now_utc() stamps (counters,
# applied_at) stay run-dependent and are pinned by shape (_NOW_UTC).
DOC_MEMBER_SIZE = 230
DOC_MEMBER_SHA256 = "8180a5831236a72db0af12bfe91fcd7d22f19a1a10ac607da1b9dec6d0404991"
DOC_MTIME_DISK = 1764576000  # 2025-12-01T00:00:00Z
DOC_PLAYLIST_UPDATED_AT = "2026-12-01T04:55:57.661871Z"
DOC_VERSION = "ad58de0b458e5b11723c25ee31409d7b2f965b4a"  # the sample's sha1
DOC_PING_BODY = b'{"ok":true,"user_id":"default"}'
DOC_SCROBBLE_FIRST_BODY = b'{"applied":2,"duplicated":0,"rejected":[]}'
DOC_SCROBBLE_REPLAY_BODY = b'{"applied":0,"duplicated":2,"rejected":[]}'
DOC_SCROBBLE_EMPTY_BODY = b'{"applied":0,"duplicated":0,"rejected":[]}'
DOC_SCROBBLE_MIXED = {
    "applied": 1,
    "duplicated": 1,
    "rejected": [{"event_id": "ghost", "error": "track_not_found"}],
}

# The docs' manifest sample, as parsed JSON (key order is serialization;
# content equality is what "the sample is true" means).
DOC_MANIFEST = {
    "playlist_id": 1,
    "name": "Offline Mix",
    "is_smart": False,
    "updated_at": DOC_PLAYLIST_UPDATED_AT,
    "version": DOC_VERSION,
    "changed": None,
    "items": [
        {
            "track_id": 1,
            "sync": True,
            "reason": None,
            "provider": LOCAL,
            "provider_item_id": "f-1",
            "title": "Title f-1",
            "artist": None,
            "album": None,
            "duration": None,
            "path_token": "/media/local/Music/daft-punk/one.flac",
            "mtime": "1730000000",
            "size": DOC_MEMBER_SIZE,
            "sha256": DOC_MEMBER_SHA256,
            # mtime_disk rides only when it DISAGREES with MA's details
            # token; the frozen disk says otherwise, so the arm is live.
            "mtime_disk": DOC_MTIME_DISK,
            "selected": True,
        },
        {
            "track_id": 2,
            "sync": False,
            "reason": "not_local_file",
            "provider": SPOTIFY,
            "provider_item_id": "T1",
            "title": "Title T1",
            "artist": None,
            "album": None,
            "duration": None,
            "path_token": None,
            "mtime": None,
            "size": None,
            "sha256": None,
            "selected": False,
        },
    ],
    "total_bytes": DOC_MEMBER_SIZE,
    "selected_bytes": DOC_MEMBER_SIZE,
}


# ------------------------------------------------------------------ harness
# (the test_sync_file_redirect.py precedents; kept local so this file can
# not drift with a helper change in another unit's pins)


class _HAServerThread:
    """MockHAServer on a dedicated event-loop thread (the starved-loop
    reason is spelled out in ``test_sync_file_redirect.py``)."""

    def __init__(self, **kwargs) -> None:
        self.server = MockHAServer(**kwargs)
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)

    def start(self) -> None:
        self._thread.start()
        asyncio.run_coroutine_threadsafe(self.server.start(), self._loop).result(timeout=5)

    def stop(self) -> None:
        try:
            asyncio.run_coroutine_threadsafe(self.server.stop(), self._loop).result(timeout=5)
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)
            self._loop.close()


@contextmanager
def _container(tmp_path, monkeypatch, *, share):
    """The app as the Supervisor would run it: options exported to the
    environment, lifespan bootstraps the credential, MockMA + connected
    MockHA behind it."""
    media_signing._ITEM_CACHE.clear()
    media_signing._SIGNED_CACHE.clear()
    # The options bridge's output, exactly (conftest scrubbed all of these).
    monkeypatch.setenv("SUBSONIC_USERNAME", USERNAME)
    monkeypatch.setenv("SUBSONIC_PASSWORD", PASSWORD)
    monkeypatch.setenv("SUBSONIC_API_KEYS", KEY)
    monkeypatch.setenv("SONDUIT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    monkeypatch.setenv("SONDUIT_SYNC_MEDIA_PATH", str(share))
    mock_ma = MockMA()
    thread = _HAServerThread(token="tok")
    thread.start()
    try:
        app = create_app(
            db_path=tmp_path / "sonduit.db",
            ma_client=mock_ma.client(),
            ha_config=HAConfig(ws_url=thread.server.uri, token="tok", enabled=True),
        )
        with TestClient(app, follow_redirects=False) as client:
            listener = app.state.ha_listener
            deadline = time.monotonic() + 10.0
            while not listener.connected:
                if time.monotonic() > deadline:
                    raise AssertionError("HA listener never connected")
                time.sleep(0.02)
            # The startup provider reconcile is container start-up, not
            # journey traffic (same filter as _built_app's _clear).
            mock_ma.requests[:] = [
                (request, body)
                for request, body in mock_ma.requests
                if body.get("command") != "providers"
            ]
            yield client, mock_ma, thread.server
    finally:
        thread.stop()
        media_signing._ITEM_CACHE.clear()
        media_signing._SIGNED_CACHE.clear()


def _file_bytes() -> bytes:
    # The journey's file: (b"sonduit-journey-payload" * 10) is 230 bytes
    # exactly, so the docs' size pin and digest pin come from one source.
    payload = b"sonduit-journey-payload" * 10
    assert len(payload) == DOC_MEMBER_SIZE
    assert hashlib.sha256(payload).hexdigest() == DOC_MEMBER_SHA256
    return payload


def _populate_share(share):
    relative = "local/Music/daft-punk/one.flac"  # ma_fixtures.LOCAL_TRACK item_id
    target = share / relative
    target.parent.mkdir(parents=True)
    payload = _file_bytes()
    target.write_bytes(payload)
    # Frozen disk mtime (the sample's mtime_disk) — the divergence arm stays
    # observable (MA's details token is "1730000000") without making the
    # sample time-dependent.
    os.utime(target, (DOC_MTIME_DISK, DOC_MTIME_DISK))
    return payload


async def _seed(db):
    """Library through invariant 2's only write paths, in the order that
    makes the docs' ids true: f-1 first (track_id 1), then T1 (2), then the
    playlist (id 1). The credential row already exists — the lifespan
    bootstrapped it from the env options. ``playlists.now_utc`` is frozen
    across the two playlist writes so ``updated_at`` is the docs' stamp
    (its SHAPE — UTC ISO-8601 with microseconds and Z — is what _NOW_UTC
    pins for every UNfrozen stamp); the scrobble wrapper resolves
    ``now_utc`` from its own module, so the batch's stamps are untouched."""
    track_ids = {}
    for provider, item_id in (ELIGIBLE, STREAMING):
        row, _ = await get_or_insert_track(db, provider, item_id, {"title": f"Title {item_id}"})
        track_ids[(provider, item_id)] = row["id"]
    with mock.patch.object(playlists_module, "now_utc", return_value=DOC_PLAYLIST_UPDATED_AT):
        playlist = await create_playlist(db, USER_ID, "Offline Mix")
        await add_items(
            db,
            USER_ID,
            playlist["id"],
            [
                {"provider": provider, "provider_item_id": item_id, "title": "seeded"}
                for provider, item_id in (ELIGIBLE, STREAMING)
            ],
        )
    return track_ids, playlist["id"]


async def _dump(db, tables):
    return {table: await db.query(f"SELECT * FROM {table} ORDER BY rowid") for table in tables}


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
)
_UNTOUCHED_TABLES = (
    "playlists",
    "playlist_items",
    "user_ratings",
    "provider_config",
    "user_provider_priority",
)


def _bearer():
    return {"Authorization": f"Bearer {KEY}"}


def _seconds(stamp: str) -> float:
    return datetime.fromisoformat(stamp).timestamp()


# ------------------------------------------------------------------- the journey


async def test_offline_sync_journey(tmp_path, monkeypatch):
    """seed → manifest (eligible + budget) → per-file 302 → offline replay →
    counters exact → zero extra writes (invariants 2/6). Fix nothing to make
    this pass — a red here is evidence, per the issue's build step 5."""
    share = tmp_path / "media-share"
    payload = _populate_share(share)

    with _container(tmp_path, monkeypatch, share=share) as (client, mock_ma, ha_server):
        db = client.app.state.db
        # The container shape really took: credential bootstrapped by the
        # lifespan, mapped mode on, both sync options resolved.
        creds = await db.query("SELECT user_id, username FROM subsonic_credentials")
        assert [(row["user_id"], row["username"]) for row in creds] == [(USER_ID, USERNAME)]
        assert client.app.state.sync_media_path == str(share)

        track_ids, playlist_id = await _seed(db)
        eligible_id = track_ids[ELIGIBLE]
        streaming_id = track_ids[STREAMING]
        # The docs' sample is written against ids 1 and 2 — if insertion
        # ever changes, the sample (not this pin) is what goes stale.
        assert (eligible_id, streaming_id, playlist_id) == (1, 2, 1)

        # Post-seed snapshot of the tables the journey must NOT touch; the
        # final claim is byte-equality against THIS, pre-request state.
        after_seed = await _dump(db, _UNTOUCHED_TABLES)
        assert len(after_seed["playlists"]) == 1
        assert len(after_seed["playlist_items"]) == 2
        assert after_seed["user_ratings"] == []
        assert after_seed["user_provider_priority"] == []

        # ---- ping: the docs' sample, byte-for-byte
        ping = client.get("/api/sync/ping", headers=_bearer())
        assert ping.status_code == 200
        assert ping.content == DOC_PING_BODY

        # ---- manifest, no budget: the docs' sample as the actual answer.
        manifest = client.get(
            "/api/sync/manifest", params={"playlist_id": playlist_id}, headers=_bearer()
        )
        assert manifest.status_code == 200
        body = manifest.json()
        assert body == DOC_MANIFEST
        assert _SHA1.match(body["version"])
        assert _NOW_UTC.match(body["updated_at"])  # invariant 16 (frozen here)
        assert body["items"][0]["sha256"] == hashlib.sha256(payload).hexdigest()

        # ---- since_version hit: the keep-your-copy shape
        unchanged = client.get(
            "/api/sync/manifest",
            params={"playlist_id": playlist_id, "since_version": body["version"]},
            headers=_bearer(),
        )
        assert unchanged.status_code == 200
        hit = unchanged.json()
        assert hit["changed"] is None and hit["items"] is None
        assert hit["version"] == body["version"]

        # ---- the budget arm (crossing member rides along): the single
        # 230-byte eligible member under a 100-byte budget is still selected.
        budgeted = client.get(
            "/api/sync/manifest",
            params={"playlist_id": playlist_id, "max_bytes": 100},
            headers=_bearer(),
        )
        assert budgeted.status_code == 200
        budget_body = budgeted.json()
        assert budget_body["total_bytes"] == DOC_MEMBER_SIZE
        assert budget_body["selected_bytes"] == DOC_MEMBER_SIZE
        assert [item["selected"] for item in budget_body["items"]] == [True, False]

        # ---- the file leg: a bare 302 to HA's signed URL, verbatim
        # (invariant 9). The docs' sample shows this exact URL.
        file_response = client.get(f"/api/sync/file/{eligible_id}", headers=_bearer())
        assert file_response.status_code == 302
        assert file_response.headers["location"] == HA_SIGNED_URL
        assert file_response.content == b""
        assert "sonduit" not in file_response.headers["location"]
        assert KEY not in file_response.headers["location"]
        # The streaming member cannot be fetched: the manifest's own reason
        # answers on the wire.
        refused = client.get(f"/api/sync/file/{streaming_id}", headers=_bearer())
        assert refused.status_code == 404
        assert refused.json() == {
            "error": {"type": "file_not_syncable", "detail": "not_local_file"}
        }

        # ---- the offline replay batch: both events queued while offline.
        batch = [
            {"event_id": "cli-0001", "track_id": eligible_id, "event": "played"},
            {"event_id": "cli-0002", "track_id": streaming_id, "event": "skipped"},
        ]
        first = client.post("/api/sync/scrobbles", json={"items": batch}, headers=_bearer())
        assert first.status_code == 200
        assert first.content == DOC_SCROBBLE_FIRST_BODY  # the docs' sample

        before_replay = await _dump(db, _TABLES)
        replay = client.post("/api/sync/scrobbles", json={"items": batch}, headers=_bearer())
        assert replay.status_code == 200
        assert replay.content == DOC_SCROBBLE_REPLAY_BODY  # the docs' sample
        # REPLAY moved NOTHING — counters, timestamps, event rows, all of it.
        assert await _dump(db, _TABLES) == before_replay

        # ---- counters moved EXACTLY the expected amounts (nothing else did).
        rows = {
            row["id"]: row
            for row in await db.query(
                "SELECT id, play_count, skip_count, last_played, last_skipped FROM tracks"
            )
        }
        assert (rows[eligible_id]["play_count"], rows[eligible_id]["skip_count"]) == (1, 0)
        assert _NOW_UTC.match(rows[eligible_id]["last_played"])
        assert rows[eligible_id]["last_skipped"] is None
        assert (rows[streaming_id]["play_count"], rows[streaming_id]["skip_count"]) == (0, 1)
        assert _NOW_UTC.match(rows[streaming_id]["last_skipped"])
        assert rows[streaming_id]["last_played"] is None

        events = await db.query(
            "SELECT event_id, user_id, applied_at FROM sync_scrobble_events ORDER BY event_id"
        )
        assert [row["event_id"] for row in events] == ["cli-0001", "cli-0002"]
        assert all(row["user_id"] == USER_ID for row in events)
        for row in events:
            assert _NOW_UTC.match(row["applied_at"]), row["applied_at"]  # invariant 16
        # applied_at pairs with the counter stamp it moved — same now_utc()
        # contract, wrapper-stamped at apply time, not a row-creation echo.
        drift = abs(_seconds(rows[eligible_id]["last_played"]) - _seconds(events[0]["applied_at"]))
        assert drift < 5, (rows[eligible_id]["last_played"], events[0]["applied_at"])

        # ---- zero extra writes beyond tracks-counters + the two sync
        # tables (invariants 2/6): byte-equal to the post-seed snapshot.
        assert await _dump(db, _UNTOUCHED_TABLES) == after_seed
        # tracks gained NO rows (the D6 rejection holds through the route).
        assert await db.scalar("SELECT COUNT(*) FROM tracks") == 2
        # file_sync_meta carries exactly the one member the manifest hashed.
        meta = await db.query("SELECT path, size, sha256 FROM file_sync_meta")
        assert len(meta) == 1
        assert meta[0]["size"] == DOC_MEMBER_SIZE
        assert meta[0]["sha256"] == DOC_MEMBER_SHA256
        # The journey issued exactly one music/item_by_uri per member (the
        # caches are shared; nothing re-fetched) and one resolve_media.
        item_calls = [
            body for _, body in mock_ma.requests if body.get("command") == "music/item_by_uri"
        ]
        assert len(item_calls) == 2, item_calls
        resolve_frames = [
            frame
            for received in ha_server.received
            for frame in received
            if frame.get("type") == RESOLVE_MEDIA
        ]
        assert len(resolve_frames) == 1

        # ---- the docs' mixed-batch sample (the docs print this response).
        mixed = client.post(
            "/api/sync/scrobbles",
            json={
                "items": [
                    {"event_id": "new-1", "track_id": eligible_id, "event": "played"},
                    {"event_id": "cli-0001", "track_id": eligible_id, "event": "played"},
                    {"event_id": "ghost", "track_id": 424242, "event": "played"},
                ]
            },
            headers=_bearer(),
        )
        assert mixed.status_code == 200
        assert json.loads(mixed.content) == DOC_SCROBBLE_MIXED
        # The mixed arms left exactly their trace: one extra counter move,
        # one extra event row, still zero tracks rows (ghost unbuilt).
        assert await db.scalar("SELECT COUNT(*) FROM tracks") == 2
        assert await db.scalar("SELECT play_count FROM tracks WHERE id = 1") == 2
        assert await db.scalar("SELECT COUNT(*) FROM sync_scrobble_events") == 3

        # Strictness arms the docs promise: bool track_id is a 422 (never a
        # silent True->1), the empty list is the 200 identity result.
        strict = client.post(
            "/api/sync/scrobbles",
            json={"items": [{"event_id": "x", "track_id": True, "event": "played"}]},
            headers=_bearer(),
        )
        assert strict.status_code == 422
        empty = client.post("/api/sync/scrobbles", json={"items": []}, headers=_bearer())
        assert empty.status_code == 200
        assert empty.content == DOC_SCROBBLE_EMPTY_BODY

        # invariant 16 sanity anchor: the app's clock is the repo's own.
        assert _NOW_UTC.match(now_utc())


def test_docs_pin_constants_agree_with_the_docs_file():
    """The DOC_* constants are the docs' text: every sample the docs print
    must appear VERBATIM in docs/offline-sync.md, so editing the docs away
    from the tests fails here rather than silently."""
    docs = (Path(__file__).resolve().parents[2] / "docs" / "offline-sync.md").read_text()
    assert DOC_PING_BODY.decode() in docs
    assert DOC_SCROBBLE_FIRST_BODY.decode() in docs
    assert DOC_SCROBBLE_REPLAY_BODY.decode() in docs
    assert json.dumps(DOC_SCROBBLE_MIXED, separators=(",", ":")) in docs
    for value in (
        f'"size": {DOC_MEMBER_SIZE}',
        f'"sha256": "{DOC_MEMBER_SHA256}"',
        f'"mtime_disk": {DOC_MTIME_DISK}',
        f'"updated_at": "{DOC_PLAYLIST_UPDATED_AT}"',
        f'"version": "{DOC_VERSION}"',
    ):
        assert value in docs, value
