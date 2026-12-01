"""Sync file redirect (local-file-sync unit-05, intent-8 §6.4 / FR-3.1).

Pins the frozen contract of ``.ai-dlc/local-file-sync/unit-05-sync-file-redirect.md``:
``GET /api/sync/file/{track_id}`` behind ``authenticate_sync``, answering a
bare 302 whose ``Location`` is HA's signed URL carried VERBATIM, over the
frozen listener seam (``media_source/resolve_media`` through
``HAEventListener.call``) and the caches extracted to
``app/ha/media_signing.py``.

Invariant / requirement each group guards:
- **invariant 9's literal** — the redirect composes nothing: no sonduit query
  parameter and no credential anywhere in the ``Location``, and the body is
  empty (the intent-6 U5 assertion pattern, reused);
- **invariant 2** — every branch writes ZERO rows: a full-DB dump is identical
  across the success path and across every failure arm;
- **invariants 25/33** — the route calls the gate itself, FIRST, and identity
  is the credential row, so a spoofed ``X-Remote-User-Id`` unlocks nothing;
- **membership scoping** (this unit's anti-enumeration rule) — the row must
  exist AND the requester must hold it in one of their own playlists, smart
  included; the two 404 arms (absent row / un-parsable param) are
  byte-identical, the bare 403 answers BEFORE any MA call, and the
  nobody-owns and only-others-own sub-arms are byte-identical (that equality IS
  the membership non-leak);
- **one classifier (invariant 32)** — a non-eligible member's ``detail`` is the
  manifest's own ``member_reason`` answer, asserted against what the manifest
  route reports for the same member rather than against a literal copied here;
- **the shared caches** — one ``music/item_by_uri`` and one
  ``media_source/resolve_media`` per (item, TTL window) across the sync route
  and the Subsonic redirect, because both read literally the same two dicts;
- **invariant 23** — no new exception handler: the 404 rides the repo's
  ``TrackNotFound`` handler, MA-down rides the app-wide MA handler, and the
  three HA arms fold into one bare 503. Never a 500.
- **the extraction pin** — the caches ``media_api`` re-exports ARE the objects
  ``app/ha/media_signing.py`` owns; the frozen TTL-0 pin lives in
  ``test_subsonic_media.py``, UNMODIFIED.

Client note (the ``test_subsonic_media.py`` precedent): starlette's
``TestClient`` defaults ``follow_redirects`` to True, which would chase the
``Location`` to ha.local and die in the transport — the redirect assertions
need it OFF, and the ``status_code == 302`` assertion itself proves it stuck.
"""

import asyncio
import threading
import time
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from app.db import add_items, create_playlist, get_or_insert_track, upsert_bootstrap
from app.ha import media_signing
from app.ha.config import HAConfig
from app.main import create_app
from app.playlists import rules as rules_module
from app.subsonic import media_api
from app.subsonic.ids import song_id
from app.sync import api as sync_api
from tests import ma_fixtures
from tests.ha_ws_mock import DEFAULT_RESOLVE_MEDIA_RESULT, RESOLVE_MEDIA, MockHAServer
from tests.ma_fixtures import LOCAL, SPOTIFY, MockMA

USER_A = "usr-file-a"
USER_B = "usr-file-b"
KEY_A = "a" * 40
KEY_B = "b" * 40
SUBSONIC_USER = "file-a"
SUBSONIC_PASSWORD = "sesame-a"

FILE = "/api/sync/file"
MANIFEST = "/api/sync/manifest"
INGRESS = {"X-Ingress-Path": "/api/sonduit"}
MEDIA_ROOT = "/media"
SHARE_ROOT = "/share"

HA_SIGNED_URL = DEFAULT_RESOLVE_MEDIA_RESULT["url"]
RESOLVED_CONTENT_ID = "media-source://media_source/local/Music/daft-punk/one.flac"

UNAUTHORIZED = {
    "error": {
        "type": "sync_unauthorized",
        "detail": "Valid sync credentials are required",
    }
}
SYNC_UNREACHABLE = {"error": {"type": "sync_unreachable"}}
HA_UNREACHABLE = {"error": {"type": "ha_unreachable"}}

# The seeded members, as (provider, provider_item_id). ``ELIGIBLE`` dispatches
# to ``ma_fixtures.LOCAL_TRACK`` (a filesystem_local mapping composing to
# ``/media/local/Music/daft-punk/one.flac`` under a ``/media`` root);
# ``STREAMING`` is the mapping-less item (``not_local_file``); ``OUTSIDE`` is
# the filesystem_local mapping that composes OUTSIDE ``/media`` — the
# ``not_media_served`` arm, reachable only under a root outside the share;
# ``MISSING`` is deliberately absent from the mock's registry (``file_missing``).
ELIGIBLE = (LOCAL, "f-1")
STREAMING = (SPOTIFY, "T1")
OUTSIDE = ("local", "f-2")
MISSING = (LOCAL, "no-such-ma-item")

_TABLES = ("tracks", "playlists", "playlist_items", "user_ratings", "file_sync_meta")


# --------------------------------------------------------------------- harness


@pytest.fixture(autouse=True)
def _shared_caches_cleared():
    """The two shared dicts are process-global; every test starts and ends
    empty so its MA/HA-call counts are per-test claims (the
    ``test_subsonic_media.py`` precedent for the same dicts)."""
    media_signing._ITEM_CACHE.clear()
    media_signing._SIGNED_CACHE.clear()
    yield
    media_signing._ITEM_CACHE.clear()
    media_signing._SIGNED_CACHE.clear()


class _HAServerThread:
    """MockHAServer on a dedicated event-loop thread.

    Mirrors the ``test_subsonic_media.py`` helper for the same reason: the app's
    HA listener lives on TestClient's portal thread and the request handler
    awaits the ``media_source/resolve_media`` reply INSIDE a blocking
    ``client.get`` — a same-loop server would be starved exactly then.
    """

    def __init__(self, **kwargs) -> None:
        self.server = MockHAServer(**kwargs)
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)

    def start(self) -> "_HAServerThread":
        self._thread.start()
        asyncio.run_coroutine_threadsafe(self.server.start(), self._loop).result(timeout=5)
        return self

    def stop(self) -> None:
        try:
            asyncio.run_coroutine_threadsafe(self.server.stop(), self._loop).result(timeout=5)
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)
            self._loop.close()

    @property
    def uri(self) -> str:
        return self.server.uri


@contextmanager
def _built_app(tmp_path, *, ha_kwargs=None):
    """One app: MockMA always, MockHA plus a CONNECTED listener when asked.

    Yields ``(client, mock, server)``; ``server`` is None without HA. The
    listener handshake completes before the yield so a resolve never races it.
    """
    mock = MockMA()
    thread = None
    kwargs = {}
    try:
        if ha_kwargs is not None:
            thread = _HAServerThread(token="tok", **ha_kwargs)
            thread.start()
            kwargs["ha_config"] = HAConfig(ws_url=thread.uri, token="tok", enabled=True)
        app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client(), **kwargs)
        with TestClient(app, follow_redirects=False) as client:
            if thread is not None:
                listener = app.state.ha_listener
                deadline = time.monotonic() + 10.0
                while not listener.connected:
                    if time.monotonic() > deadline:
                        raise AssertionError("HA listener never connected")
                    time.sleep(0.02)
            _clear(mock, "providers")  # the startup reconcile is not test traffic
            yield client, mock, (thread.server if thread else None)
    finally:
        if thread is not None:
            thread.stop()


def _clear(mock, *commands):
    mock.requests[:] = [
        (request, body) for request, body in mock.requests if body.get("command") not in commands
    ]


def _commands(mock, command):
    return [body for _, body in mock.requests if body.get("command") == command]


def _item_calls(mock):
    return _commands(mock, "music/item_by_uri")


def _resolve_frames(server):
    return [
        frame
        for received in server.received
        for frame in received
        if frame.get("type") == RESOLVE_MEDIA
    ]


@pytest.fixture()
def ha_app(tmp_path):
    """Client + MockMA + CONNECTED MockHA (the frozen success seam)."""
    with _built_app(tmp_path, ha_kwargs={}) as bundle:
        yield bundle


@pytest.fixture()
def plain_app(tmp_path):
    """Client + MockMA with NO HA at all (``app.state.ha_listener is None``)."""
    with _built_app(tmp_path) as (client, mock, server):
        assert client.app.state.ha_listener is None
        yield client, mock, server


@pytest.fixture()
def broken_ha_app(tmp_path):
    """Client + MockMA + MockHA answering ``resolve_media`` with
    ``success: false`` — the listener-raising arm (HACommandError)."""
    with _built_app(tmp_path, ha_kwargs={"fail_commands": {RESOLVE_MEDIA}}) as bundle:
        yield bundle


@pytest.fixture()
def malformed_ha_app(tmp_path):
    """Client + MockMA + MockHA answering SUCCESS with no usable ``url``."""
    with _built_app(
        tmp_path, ha_kwargs={"resolve_media_result": {"mime_type": "audio/flac"}}
    ) as bundle:
        yield bundle


# --------------------------------------------------------------------- seeding


async def _seed(db):
    """Two sync identities. USER_A's row also carries the Subsonic username and
    password, so one app can drive ``/rest/stream`` (the cache-sharing pin) over
    the same credential pair."""
    await upsert_bootstrap(db, USER_A, SUBSONIC_USER, SUBSONIC_PASSWORD, [KEY_A])
    await upsert_bootstrap(db, USER_B, "file-b", "sesame-b", [KEY_B])


async def _index(db, provider, provider_item_id, **fields):
    """One ``tracks`` row through invariant 2's only write path."""
    row, _ = await get_or_insert_track(
        db, provider, provider_item_id, {"title": f"Title {provider_item_id}", **fields}
    )
    return row["id"]


async def _static_playlist(db, user_id, name, members):
    for provider, provider_item_id in members:
        await _index(db, provider, provider_item_id)
    created = await create_playlist(db, user_id, name)
    await add_items(
        db,
        user_id,
        created["id"],
        [
            {"provider": provider, "provider_item_id": item_id, "title": "seeded"}
            for provider, item_id in members
        ],
    )
    return created["id"]


async def _smart_playlist(db, user_id, name, artist):
    return (
        await create_playlist(
            db,
            user_id,
            name,
            is_smart=True,
            rules={
                "logic": "ALL",
                "conditions": [{"field": "artist", "op": "contains", "value": artist}],
            },
        )
    )["id"]


def _local_item(item_id: str, *, available: bool = True) -> dict:
    """One MA item dict in the shape eligibility accepts: mapping ``url`` is
    ``None`` per intent-8 fact 2, ``details`` is MA's change token per fact 4,
    and the composed path is ``join(SONDUIT_MA_LOCAL_PATH, item_id)``."""
    return {
        "item_id": item_id,
        "provider": LOCAL,
        "name": f"Track {item_id}",
        "media_type": "track",
        "uri": f"{LOCAL}://track/{item_id}",
        "duration": 100,
        "external_ids": [],
        "artists": [],
        "album": None,
        "metadata": {"images": []},
        "provider_mappings": [
            {
                "item_id": item_id,
                "provider_domain": "filesystem_local",
                "provider_instance": LOCAL,
                "available": available,
                "in_library": True,
                "is_unique": False,
                "audio_format": {},
                "url": None,
                "details": "1730000000",
            }
        ],
    }


def _register(monkeypatch, *items: dict) -> None:
    """Register item fixtures in the mock's dispatch table, test-locally (the
    shared fixtures stay untouched for their existing consumers)."""
    for item in items:
        monkeypatch.setitem(ma_fixtures._TRACKS_BY_URI, item["uri"], item)


async def _dump(client):
    return {
        table: await client.app.state.db.query(f"SELECT * FROM {table} ORDER BY rowid")
        for table in _TABLES
    }


def _bearer(key):
    return {"Authorization": f"Bearer {key}"}


def _get(client, track_id, *, key=KEY_A, headers=None):
    return client.get(f"{FILE}/{track_id}", headers=_bearer(key) if headers is None else headers)


def _stream(client, track_id):
    return client.get(
        "/rest/stream",
        params={
            "v": "1.16.1",
            "c": "test",
            "u": SUBSONIC_USER,
            "p": SUBSONIC_PASSWORD,
            "id": song_id(track_id),
        },
    )


class _StubListener:
    """A listener double: a fixed result, or a fixed raise."""

    connected = True

    def __init__(self, result=None, error=None):
        self.result, self.error = result, error
        self.calls: list[dict] = []

    async def call(self, message):
        self.calls.append(message)
        if self.error is not None:
            raise self.error
        return self.result


class _Request:
    """The adapter's frozen first argument: only ``request.app.state`` matters."""

    def __init__(self, listener=None):
        self.app = type("A", (), {"state": type("S", (), {"ha_listener": listener})()})()


# --------------------------------------------------------------- the 302 arm


async def test_eligible_member_redirects_to_ha_signed_url_verbatim(ha_app, monkeypatch):
    """Build step 2 / AC 1: the happy path is a bare 302 whose Location is
    MockHA's signed URL byte-equal, with NO sonduit query and no credential
    anywhere (invariant 9's literal), no body, exactly one item lookup and one
    resolve, and the resolve frame carrying the COMPOSED content id."""
    client, mock, server = ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    response = _get(client, track_id)
    assert response.status_code == 302, (response.status_code, response.text)
    assert response.content == b""  # no body, no bytes through sonduit
    location = response.headers["location"]
    assert location == HA_SIGNED_URL  # verbatim, byte-equal
    # Invariant 9's literal assertion pattern (intent 6's U5): sonduit composes
    # no query and carries no credential — nothing it could have added appears.
    for smuggled in ("token", "api_key", "apikey", "authorization", "sonduit", "x-remote-user"):
        assert smuggled not in location.lower()
    assert location.count("?") == 1  # only HA's own signature query
    # Two-claim control: the MA lookup really happened, and the signed leg
    # really went over the listener.
    assert [call["args"] for call in _item_calls(mock)] == [
        {"uri": ma_fixtures.LOCAL_TRACK["uri"]}
    ]  # exactly one, for the row-composed URI (the two-claim control)
    frames = _resolve_frames(server)
    assert len(frames) == 1
    assert {k: v for k, v in frames[0].items() if k != "id"} == {
        "type": RESOLVE_MEDIA,
        "media_content_id": RESOLVED_CONTENT_ID,
    }
    # Starlette composes nothing beyond Location + content-length (frozen: "no
    # other headers set beyond what Starlette composes").
    assert sorted(name.lower() for name in response.headers) == ["content-length", "location"]


async def test_second_request_in_the_window_costs_neither_call(ha_app, monkeypatch):
    """Build step 2 / AC 2: the cached second request issues NEITHER
    ``music/item_by_uri`` NOR ``media_source/resolve_media`` — the route holds no
    second cache but rides the two moved ones."""
    client, mock, server = ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    first = _get(client, track_id)
    second = _get(client, track_id)
    assert first.headers["location"] == second.headers["location"] == HA_SIGNED_URL
    assert len(_item_calls(mock)) == 1
    assert len(_resolve_frames(server)) == 1


async def test_signed_entry_is_shared_with_the_subsonic_redirect(ha_app, monkeypatch):
    """The extraction's payoff, pinned: ONE signed entry serves BOTH surfaces.
    The Subsonic ``stream`` redirect signs first; the sync route then answers
    from the same ``_SIGNED_CACHE`` — one resolve frame in total, and the two
    ``Location``s are byte-equal."""
    client, mock, server = ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    stream = _stream(client, track_id)
    assert stream.status_code == 302, (stream.status_code, stream.text)
    assert stream.headers["location"] == HA_SIGNED_URL
    assert len(_resolve_frames(server)) == 1
    assert len(_item_calls(mock)) == 1

    sync = _get(client, track_id)
    assert sync.status_code == 302
    assert sync.headers["location"] == HA_SIGNED_URL
    assert len(_resolve_frames(server)) == 1  # the signed entry was SHARED
    assert len(_item_calls(mock)) == 1  # and so was the item entry


async def test_route_caches_are_the_same_objects_media_api_exports(ha_app, monkeypatch):
    """The extraction pin (AC 3, static half): ``media_api`` RE-IMPORTS the
    caches rather than copying them, so both module names bind ONE object —
    otherwise the two surfaces silently decay into four caches. And the route's
    write is visible under both names."""
    assert media_api._ITEM_CACHE is media_signing._ITEM_CACHE
    assert media_api._SIGNED_CACHE is media_signing._SIGNED_CACHE
    assert media_api._cache_put is media_signing._cache_put
    assert media_api._signed_url is media_signing._signed_url

    client, _, _ = ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    _get(client, track_id)
    assert ma_fixtures.LOCAL_TRACK["uri"] in media_api._ITEM_CACHE


# ------------------------------------------------------- membership scoping


async def test_absent_row_and_unparsable_param_are_one_byte_identical_404(ha_app):
    """Build step 2: the 404 arms — absent from the GLOBAL ``tracks`` table and
    a non-int path param — are byte-identical to each other, and neither reaches
    MA (the path param carries no 422 story)."""
    client, mock, _ = ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])

    bodies = set()
    for raw in ("999999", "abc", "-1", "1.5", "tr-1", "0x10", "9" * 19, " "):
        response = _get(client, raw)
        assert response.status_code == 404, (raw, response.status_code, response.text)
        assert response.json()["error"]["type"] == "track_not_found"
        bodies.add(response.content)
    assert len(bodies) == 1  # every absent arm is the SAME bytes
    assert mock.requests == []  # not one MA command across all eight probes


async def test_an_oversized_digit_string_is_the_same_404_not_a_500(ha_app):
    """Review round 1, finding 1 (PR #64): the digit gate accepts ANY run of
    ASCII digits, but ``int()`` raises past its ~4300-digit cap — so a path param
    the regex accepts escaped the handler as a 500, the one arm this unit's
    completion criterion forbids ("every failure branch structured-body, never a
    500"). ``app/subsonic/ids.py`` carries this guard three times (carried (d));
    this parser reused its ceiling half and not its ``int()``-cap half.

    The 404 must be byte-identical to the other absent arms, so the pin is
    cardinality over the raw bytes, not a status code: that is what makes an
    uncaught-exception arm impossible rather than merely unlikely.
    """
    client, mock, _ = ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    client._transport.raise_server_exceptions = False

    # Every param here is ABSENT from ``tracks`` by construction (no row 0/7/
    # 999999 is seeded, and the ceiling/cap arms never reach a bind), so each is
    # one of the two absent arms and all must answer the SAME bytes.
    bodies = set()
    for digits in ("0", "07", "999999", "9" * 19, "9" * 4300, "9" * 4301, "9" * 20000):
        response = _get(client, digits)
        assert response.status_code == 404, (len(digits), response.status_code, response.text[:120])
        assert response.json()["error"]["type"] == "track_not_found"
        bodies.add(response.content)
    assert len(bodies) == 1, "every absent arm must be the SAME bytes"
    assert mock.requests == []


async def test_mapped_mode_diverges_from_the_manifest_and_the_docstring_says_so(
    tmp_path, monkeypatch
):
    """Review round 1, finding 2 (PR #64): the route docstring claimed the file
    route "serves exactly what the manifest marks ``sync: true``". It does not, in
    D4 mapped mode — ``build_manifest`` gives the disk the last word
    (``app/sync/manifest.py``'s ``if sync and mapped`` arm) and demotes a member
    whose file is absent from the share, while this route's frozen arm stops at U1
    ``eligible()`` and never calls ``file_meta``.

    Pinned as it BEHAVES rather than fixed, because the contract forbids the
    "obvious" repair: the route's frozen arm is ``ma.get_item_by_uri`` →
    ``eligible(item)``, the disk gate is U4's, and the unit's Scope says
    ``app/sync/file_meta.py`` gains nothing. So the divergence is a documented
    asymmetry (report FINDINGS), not a bug to close here — and this test is what
    stops a future session from shipping the docstring's stronger claim.
    """
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    share = tmp_path / "share"
    share.mkdir()  # real, empty: the member's file is NOT on the share
    monkeypatch.setenv("SONDUIT_SYNC_MEDIA_PATH", str(share))
    with _built_app(tmp_path, ha_kwargs={}) as (client, _, _):
        db = client.app.state.db
        assert client.app.state.sync_media_path == str(share), "mapped mode is on"
        await _seed(db)
        playlist_id = await _static_playlist(db, USER_A, "Mapped", [ELIGIBLE])
        track_id = await _index(db, *ELIGIBLE)

        member = await _manifest_member(client, playlist_id, track_id)
        assert (member["sync"], member["reason"]) == (False, "file_missing"), member

        response = _get(client, track_id)
        assert response.status_code == 302, (response.status_code, response.text)
        assert response.headers["location"] == HA_SIGNED_URL
        # The file route is gated by membership + U1 eligibility ONLY; the disk
        # never enters this decision. That is the asymmetry under review.


async def test_no_membership_answers_bare_403_before_any_ma_call(ha_app, monkeypatch):
    """The anti-enumeration gate: row present, requester holds it in NO playlist
    of their own → bare 403 ``sync_unreachable``, answered BEFORE any MA call (so
    a probe cannot even learn whether MA knows the item) and with no HA traffic."""
    client, mock, server = ha_app
    await _seed(client.app.state.db)
    track_id = await _index(client.app.state.db, *ELIGIBLE)  # indexed, unowned
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    response = _get(client, track_id)
    assert response.status_code == 403
    assert response.json() == SYNC_UNREACHABLE  # bare: no detail key
    assert mock.requests == []
    assert _resolve_frames(server) == []


async def test_cross_user_membership_is_the_same_403(ha_app, monkeypatch):
    """A foreign playlist's member is refused with the same bare 403 — the
    membership bit is the requester's own, never another user's. The owner's 302
    in the same state is the two-claim control."""
    client, _, _ = ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "Owned", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    mine = _get(client, track_id)
    theirs = _get(client, track_id, key=KEY_B)
    assert mine.status_code == 302
    assert mine.headers["location"] == HA_SIGNED_URL
    assert theirs.status_code == 403
    assert theirs.content == b'{"error":{"type":"sync_unreachable"}}'


async def test_the_two_403_sub_arms_are_byte_identical(ha_app):
    """The membership non-leak, pinned AS byte-equality: "this row is in nobody's
    playlist anywhere" and "only ANOTHER user owns it" are one indistinguishable
    403, so the response cannot be used to ask who holds a track."""
    client, _, _ = ha_app
    db = client.app.state.db
    await _seed(db)
    nobody = await _index(db, LOCAL, "nobody-1")
    only_other = await _index(db, LOCAL, "other-1")
    await _static_playlist(db, USER_B, "B-only", [(LOCAL, "other-1")])

    a = _get(client, nobody)
    b = _get(client, only_other)
    assert a.status_code == b.status_code == 403
    assert a.content == b.content
    assert a.json() == SYNC_UNREACHABLE


async def test_spoofed_remote_user_header_grants_nothing(ha_app, monkeypatch):
    """Invariant 25/33 generalized: identity is the credential row, so a
    ``X-Remote-User-Id`` naming the OWNER cannot unlock his member."""
    client, _, _ = ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "Owned", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    response = _get(client, track_id, headers={**_bearer(KEY_B), "X-Remote-User-Id": USER_A})
    assert response.status_code == 403
    assert response.json() == SYNC_UNREACHABLE


async def test_smart_playlist_membership_grants_the_redirect(ha_app, monkeypatch):
    """Build step 2 / AC 4: the file route serves exactly what the manifest marks
    ``sync: true`` — a smart playlist's COMPUTED membership unlocks the file (the
    static probe misses, the unit-01 compiler answers), and a row the rule does
    not match is still the bare 403."""
    client, mock, server = ha_app
    db = client.app.state.db
    await _seed(db)
    _register(monkeypatch, _local_item("smart-1"), _local_item("smart-2"))
    member = await _index(db, LOCAL, "smart-1", artist="Nova")
    outsider = await _index(db, LOCAL, "smart-2", artist="Other")
    await _smart_playlist(db, USER_A, "Nova only", "Nova")
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    response = _get(client, member)
    assert response.status_code == 302, response.text
    assert response.headers["location"] == HA_SIGNED_URL
    assert len(_item_calls(mock)) == 1
    assert len(_resolve_frames(server)) == 1

    refused = _get(client, outsider)
    assert refused.status_code == 403
    assert refused.json() == SYNC_UNREACHABLE


async def test_a_smart_rule_limit_genuinely_bounds_membership(ha_app, monkeypatch):
    """The smart leg asks the frozen compiler rather than re-deriving a rule, so
    membership is byte-for-byte what ``get_items`` returns — ``limit`` and sort
    included. Only the top-ranked track is a member; the runner-up is the bare
    403 (an independent rule re-derivation would have served both)."""
    client, _, _ = ha_app
    db = client.app.state.db
    await _seed(db)
    _register(monkeypatch, _local_item("top.flac"), _local_item("next.flac"))
    await _index(db, LOCAL, "top.flac", artist="Nova", title="Aaa")
    await _index(db, LOCAL, "next.flac", artist="Nova", title="Zzz")
    await create_playlist(
        db,
        USER_A,
        "One Nova",
        is_smart=True,
        rules={
            "logic": "ALL",
            "conditions": [{"field": "artist", "op": "contains", "value": "Nova"}],
            "sort": {"field": "title", "direction": "asc"},
            "limit": 1,
        },
    )
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    top = await _index(db, LOCAL, "top.flac")
    runner_up = await _index(db, LOCAL, "next.flac")
    assert _get(client, top).status_code == 302
    refused = _get(client, runner_up)
    assert refused.status_code == 403
    assert refused.json() == SYNC_UNREACHABLE


async def test_static_probe_short_circuits_the_smart_leg(ha_app, monkeypatch):
    """The frozen order INSIDE the probe: a static hit answers before any smart
    rule is compiled. Pinned by making compilation explode — were the compiler
    reached on a hit the request would be a 500, so a 302 proves the
    short-circuit."""
    client, _, _ = ha_app
    db = client.app.state.db
    await _seed(db)
    await _static_playlist(db, USER_A, "Static", [ELIGIBLE])
    track_id = await _index(db, *ELIGIBLE)
    await _smart_playlist(db, USER_A, "Never compiled", "Nova")
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    def _boom(*args, **kwargs):
        raise AssertionError("the smart leg must not run after a static hit")

    monkeypatch.setattr(rules_module, "compile_items", _boom)
    client._transport.raise_server_exceptions = False
    response = _get(client, track_id)
    assert response.status_code == 302, (response.status_code, response.text)


async def test_corrupt_smart_rules_are_not_a_500(ha_app, monkeypatch):
    """A stored rule set that no longer validates is not a source of membership:
    the miss path skips it (the answer is the 403, never a 500)."""
    client, _, _ = ha_app
    db = client.app.state.db
    await _seed(db)
    track_id = await _index(db, *ELIGIBLE)
    await _smart_playlist(db, USER_A, "Broken", "Nova")
    await db.execute(
        "UPDATE playlists SET rules_json = ? WHERE user_id = ? AND is_smart = 1",
        ("{not json", USER_A),
    )
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    client._transport.raise_server_exceptions = False

    response = _get(client, track_id)
    assert response.status_code == 403, (response.status_code, response.text)
    assert response.json() == SYNC_UNREACHABLE


# ------------------------------------------------------------ classifier arms


async def _manifest_member(client, playlist_id, track_id):
    """The manifest route's own answer for one member (ONE source: the sync 404's
    ``detail`` is compared against this, never against a literal copied here)."""
    body = client.get(MANIFEST, params={"playlist_id": playlist_id}, headers=_bearer(KEY_A)).json()
    return next(item for item in body["items"] if item["track_id"] == track_id)


async def test_not_local_file_carries_the_manifest_reason(ha_app, monkeypatch):
    """Build step 2: a streaming member (no ``filesystem_local`` mapping) is the
    404 carrying ``not_local_file`` — the token the manifest reports for the same
    member — and HA is never consulted."""
    client, mock, server = ha_app
    db = client.app.state.db
    await _seed(db)
    playlist_id = await _static_playlist(db, USER_A, "Stream", [STREAMING])
    track_id = await _index(db, *STREAMING)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    sync = _get(client, track_id)
    assert sync.status_code == 404
    assert sync.json() == {"error": {"type": "file_not_syncable", "detail": "not_local_file"}}
    member = await _manifest_member(client, playlist_id, track_id)
    assert (member["sync"], member["reason"]) == (False, "not_local_file")
    assert len(_item_calls(mock)) == 1  # the shared item cache served both routes
    assert _resolve_frames(server) == []


async def test_not_media_served_carries_the_manifest_reason(ha_app, monkeypatch):
    """A filesystem_local mapping whose composed path escapes ``/media`` (the
    operator declared ``/share``) is ``not_media_served`` — the same answer the
    manifest gives, and never a resolve call."""
    client, _, server = ha_app
    db = client.app.state.db
    await _seed(db)
    playlist_id = await _static_playlist(db, USER_A, "Share", [OUTSIDE])
    track_id = await _index(db, *OUTSIDE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", SHARE_ROOT)

    sync = _get(client, track_id)
    assert sync.status_code == 404
    assert sync.json() == {"error": {"type": "file_not_syncable", "detail": "not_media_served"}}
    member = await _manifest_member(client, playlist_id, track_id)
    assert (member["sync"], member["reason"]) == (False, "not_media_served")
    assert _resolve_frames(server) == []


async def test_file_missing_carries_the_manifest_reason(ha_app, monkeypatch):
    """MA has no item for the member's URI → ``file_missing``, the manifest's own
    answer; the None is NOT cached, so a second probe re-queries (an MA recovery
    heals without a restart)."""
    client, mock, server = ha_app
    db = client.app.state.db
    await _seed(db)
    playlist_id = await _static_playlist(db, USER_A, "Gone", [MISSING])
    track_id = await _index(db, *MISSING)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    first = _get(client, track_id)
    second = _get(client, track_id)
    assert first.status_code == second.status_code == 404
    assert first.json() == {"error": {"type": "file_not_syncable", "detail": "file_missing"}}
    member = await _manifest_member(client, playlist_id, track_id)
    assert (member["sync"], member["reason"]) == (False, "file_missing")
    assert len(_item_calls(mock)) == 3  # route x2 (None uncached) + manifest x1
    assert media_signing._ITEM_CACHE == {}
    assert _resolve_frames(server) == []


async def test_unavailable_mapping_answers_token_less_404(ha_app, monkeypatch):
    """The arm the frozen contract names no token for: a ``filesystem_local``
    mapping that IS ``/media``-served but ``available: false`` is not sync-able,
    and the 404 carries NO invented ``detail`` — the same honest remainder U3
    left ``reason: null`` in the manifest."""
    client, _, server = ha_app
    db = client.app.state.db
    await _seed(db)
    _register(monkeypatch, _local_item("off-1", available=False))
    playlist_id = await _static_playlist(db, USER_A, "Offline", [(LOCAL, "off-1")])
    track_id = await _index(db, LOCAL, "off-1")
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    sync = _get(client, track_id)
    assert sync.status_code == 404
    assert sync.json() == {"error": {"type": "file_not_syncable"}}  # no detail key
    member = await _manifest_member(client, playlist_id, track_id)
    assert (member["sync"], member["reason"]) == (False, None)
    assert _resolve_frames(server) == []


async def test_unset_scan_root_declines_the_eligible_member(ha_app, monkeypatch):
    """The honest refusal arm: with the operator's root UNSET nothing is eligible
    (U1), so the member that 302s elsewhere is a reason-bearing 404 here — and HA
    is never consulted. Control: declaring the root flips it back to 302."""
    client, _, server = ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    monkeypatch.delenv("SONDUIT_MA_LOCAL_PATH", raising=False)

    declined = _get(client, track_id)
    assert declined.status_code == 404
    assert declined.json() == {"error": {"type": "file_not_syncable", "detail": "not_local_file"}}
    assert _resolve_frames(server) == []
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    assert _get(client, track_id).status_code == 302


# ------------------------------------------------------------- failure arms


async def test_no_listener_answers_bare_503(plain_app, monkeypatch):
    """Build step 3 (U5-C9): ``app.state.ha_listener is None`` → the bare 503
    ``ha_unreachable`` — structured, never a 500 — with the member fully
    resolved and the app otherwise healthy."""
    client, mock, _ = plain_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    response = _get(client, track_id)
    assert response.status_code == 503
    assert response.json() == HA_UNREACHABLE  # bare: no detail key
    assert len(_item_calls(mock)) == 1  # MA answered; HA is the gap


async def test_listener_raising_in_the_send_window_answers_the_same_503(broken_ha_app, monkeypatch):
    """Build step 3 (U5-C10): the listener raising — here ``HACommandError`` from
    a ``success: false`` answer — is the SAME bare 503 bytes, and a failed
    signature is never cached (the second request re-tries)."""
    client, _, _ = broken_ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    first = _get(client, track_id)
    second = _get(client, track_id)
    assert first.status_code == second.status_code == 503
    assert first.content == second.content
    assert first.json() == HA_UNREACHABLE
    assert media_signing._SIGNED_CACHE == {}


async def test_raw_send_window_exception_answers_the_same_503(ha_app, monkeypatch):
    """The non-HACommandError send-window failure — a transport raising anything
    at all inside ``call`` — must not escape as a 500."""
    client, _, _ = ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    client.app.state.ha_listener = _StubListener(error=RuntimeError("send window exploded"))
    client._transport.raise_server_exceptions = False

    response = _get(client, track_id)
    assert response.status_code == 503, (response.status_code, response.text)
    assert response.json() == HA_UNREACHABLE


async def test_malformed_mock_ha_success_answers_the_same_503(malformed_ha_app, monkeypatch):
    """Build step 3: a SUCCESS result with no usable ``url`` is an HA-side
    contract break — folded into the identical bare 503, and not cached."""
    client, _, server = malformed_ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    response = _get(client, track_id)
    assert response.status_code == 503
    assert response.json() == HA_UNREACHABLE
    assert len(_resolve_frames(server)) == 1
    assert media_signing._SIGNED_CACHE == {}


async def test_control_character_signed_url_answers_the_same_503(tmp_path, monkeypatch):
    """A signed URL carrying CR/LF would abort the transport mid-send, and a bare
    abort is not a body — so the malformed arm refuses control characters too, as
    the same 503 (MockHA carries them through the JSON frame verbatim)."""
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    with _built_app(
        tmp_path, ha_kwargs={"resolve_media_result": {"url": "http://ha.local/x\r\nX-Evil: 1"}}
    ) as (client, _, _):
        await _seed(client.app.state.db)
        await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
        track_id = await _index(client.app.state.db, *ELIGIBLE)
        client._transport.raise_server_exceptions = False
        response = _get(client, track_id)
        assert response.status_code == 503, (response.status_code, response.text)
        assert response.json() == HA_UNREACHABLE
        assert "X-Evil" not in str(response.headers)


async def test_empty_signed_url_answers_the_same_503(tmp_path, monkeypatch):
    """The falsy arm of the malformed-success guard: HA answering SUCCESS with
    an EMPTY ``url`` is not a redirect, and forwarding it would be a 302 to
    nowhere. Same bare 503, nothing cached."""
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    with _built_app(tmp_path, ha_kwargs={"resolve_media_result": {"url": ""}}) as (client, _, _):
        await _seed(client.app.state.db)
        await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
        track_id = await _index(client.app.state.db, *ELIGIBLE)
        client._transport.raise_server_exceptions = False
        response = _get(client, track_id)
        assert response.status_code == 503, (response.status_code, response.text)
        assert response.json() == HA_UNREACHABLE
        assert media_signing._SIGNED_CACHE == {}


async def test_the_three_ha_arms_are_byte_identical(tmp_path, monkeypatch):
    """The folding, asserted: no listener / listener raises / malformed success
    answer ONE body — a sync client cannot tell which internal failure occurred
    (which is exactly why no arm carries a ``detail``)."""
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    bodies = []
    for ha_kwargs in (
        None,
        {"fail_commands": {RESOLVE_MEDIA}},
        {"resolve_media_result": {"mime_type": "audio/flac"}},
    ):
        with _built_app(tmp_path, ha_kwargs=ha_kwargs) as (client, _, _):
            await _seed(client.app.state.db)
            await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
            track_id = await _index(client.app.state.db, *ELIGIBLE)
            client._transport.raise_server_exceptions = False
            response = _get(client, track_id)
            assert response.status_code == 503, (ha_kwargs, response.status_code, response.text)
            bodies.append(response.content)
    assert len(set(bodies)) == 1
    assert bodies[0] == b'{"error":{"type":"ha_unreachable"}}'


# ------------------------------------------------------------------ MA failure


async def test_ma_down_is_a_structured_off_envelope_body_never_a_500(tmp_path, monkeypatch):
    """MA-down rides the app-wide handler (invariant 23: no new handler): the
    API-error arm (HTTP 500 → MAAPIError) and the unreachable arm (ConnectError →
    MAConnectionError) each answer a structured body — never a 500, and never the
    sync 503 (HA is not what failed)."""
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    types = []
    with _built_app(tmp_path) as (client, mock, _):
        await _seed(client.app.state.db)
        await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
        track_id = await _index(client.app.state.db, *ELIGIBLE)
        client._transport.raise_server_exceptions = False
        for mode, expected in (("http500", "ma_error"), ("connect", "ma_unavailable")):
            media_signing._ITEM_CACHE.clear()
            _clear(mock, "music/item_by_uri")
            mock.fail = mode
            response = _get(client, track_id)
            assert response.status_code in (502, 503), (mode, response.status_code, response.text)
            assert response.json()["error"]["type"] == expected
            assert "ha_unreachable" not in response.text
            assert len(_item_calls(mock)) == 1  # the MA attempt really happened
            types.append(expected)
            mock.fail = None
    assert types == ["ma_error", "ma_unavailable"]


# --------------------------------------------- gate, duality, zero writes, TTL


async def test_route_is_credential_gated(plain_app, monkeypatch):
    """Invariant 33: the route calls the gate itself, with the U2 body
    byte-for-byte; the two-claim control is the same path answering 302 once a
    listener exists."""
    client, _, _ = plain_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    for headers in ({}, _bearer("c" * 40), {"Authorization": "Basic @@@@"}):
        response = client.get(f"{FILE}/{track_id}", headers=headers)
        assert response.status_code == 401, (headers, response.status_code, response.text)
        assert response.json() == UNAUTHORIZED
    client.app.state.ha_listener = _StubListener(result=dict(DEFAULT_RESOLVE_MEDIA_RESULT))
    assert _get(client, track_id).status_code == 302


async def test_gate_runs_before_the_param_and_row_checks(plain_app):
    """Frozen order (invariant 25): an unauthenticated request with a garbage
    path param answers the 401, NOT the 404 — so an anonymous probe cannot
    enumerate the catalog even through the 404 arm."""
    client, _, _ = plain_app
    await _seed(client.app.state.db)
    response = client.get(f"{FILE}/abc")
    assert response.status_code == 401
    assert response.json() == UNAUTHORIZED


async def test_route_table_carries_the_three_sync_routes():
    """The extend-only route pin: the probe, the manifest, the file route and
    (since unit-06) the scrobble batch, under the frozen prefix (which is what
    gives Ingress duality by construction); the file route stays GET only."""
    assert sync_api.router.prefix == "/api/sync"
    paths = {route.path for route in sync_api.router.routes}
    assert paths == {
        "/api/sync/ping",
        "/api/sync/manifest",
        "/api/sync/file/{track_id}",
        "/api/sync/scrobbles",
    }
    methods = {
        method
        for route in sync_api.router.routes
        for method in getattr(route, "methods", set())
        if route.path == "/api/sync/file/{track_id}"
    }
    assert methods == {"GET"}  # download is a read: no write verb exists


async def test_endpoint_is_ingress_dual(ha_app, monkeypatch):
    """Invariants 10/14: identical status AND bytes bare, bare-with-header, and
    prefixed-with-header — across the 302, 401, 403 and 404 arms, plus the 503
    once HA goes away."""
    client, _, _ = ha_app
    db = client.app.state.db
    await _seed(db)
    await _static_playlist(db, USER_A, "PL", [ELIGIBLE])
    track_id = await _index(db, *ELIGIBLE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    for path, headers in (
        (f"{FILE}/{track_id}", _bearer(KEY_A)),
        (f"{FILE}/{track_id}", {}),
        (f"{FILE}/{track_id}", _bearer(KEY_B)),
        (f"{FILE}/999999", _bearer(KEY_A)),
    ):
        bare = client.get(path, headers=headers)
        header_on_bare = client.get(path, headers={**headers, **INGRESS})
        prefixed = client.get(f"/api/sonduit{path}", headers={**headers, **INGRESS})
        assert bare.status_code == header_on_bare.status_code == prefixed.status_code, path
        assert bare.content == header_on_bare.content == prefixed.content, path

    client.app.state.ha_listener = None  # the 503 arm joins the same claim
    bare = client.get(f"{FILE}/{track_id}", headers=_bearer(KEY_A))
    prefixed = client.get(f"/api/sonduit{FILE}/{track_id}", headers={**_bearer(KEY_A), **INGRESS})
    assert bare.status_code == prefixed.status_code == 503
    assert bare.content == prefixed.content


async def test_still_404s_under_a_foreign_prefix(ha_app):
    """The middleware stays segment-aware; the new route did not change it."""
    client, _, _ = ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    response = client.get(f"/api/other{FILE}/{track_id}", headers={**_bearer(KEY_A), **INGRESS})
    assert response.status_code == 404


async def test_every_branch_writes_zero_rows(ha_app, monkeypatch):
    """Invariant 2 across every arm (the intent-6 fact-7 rule re-pinned for
    redirects): the success, the 403s, every 404 and the unauthenticated probe
    leave the whole database byte-identical — ``file_sync_meta`` included, which
    only the manifest's mapped mode may ever write."""
    client, _, _ = ha_app
    db = client.app.state.db
    await _seed(db)
    await _static_playlist(db, USER_A, "PL", [ELIGIBLE, STREAMING, MISSING])
    eligible_id = await _index(db, *ELIGIBLE)
    streaming_id = await _index(db, *STREAMING)
    missing_id = await _index(db, *MISSING)
    unowned = await _index(db, LOCAL, "unowned")
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    before = await _dump(client)
    assert _get(client, eligible_id).status_code == 302
    assert _get(client, eligible_id, key=KEY_B).status_code == 403
    assert _get(client, unowned).status_code == 403
    assert _get(client, streaming_id).status_code == 404
    assert _get(client, missing_id).status_code == 404
    assert _get(client, "999999").status_code == 404
    assert _get(client, "abc").status_code == 404
    assert client.get(f"{FILE}/{eligible_id}").status_code == 401
    assert await _dump(client) == before


async def test_ttl_expiry_re_resolves_without_re_querying_ma(ha_app, monkeypatch):
    """The moved TTL semantics, pinned from the SYNC route: a stale signed entry
    re-resolves through the listener while the shared item-cache hit keeps
    ``music/item_by_uri`` at exactly one (the frozen ``test_subsonic_media.py``
    pin holds the Subsonic side of the same claim, unmodified)."""
    client, mock, server = ha_app
    await _seed(client.app.state.db)
    await _static_playlist(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    track_id = await _index(client.app.state.db, *ELIGIBLE)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    monkeypatch.setattr(media_signing, "_SIGNED_URL_TTL_SECONDS", 0.0)

    assert _get(client, track_id).headers["location"] == HA_SIGNED_URL
    assert _get(client, track_id).headers["location"] == HA_SIGNED_URL
    assert len(_resolve_frames(server)) == 2
    assert len(_item_calls(mock)) == 1


# -------------------------------------------------------------------- adapter


async def test_adapter_maps_every_ha_arm_to_none_and_gates_on_eligibility(monkeypatch):
    """The adapter's own contract: it answers ``None`` — never a raise — for no
    listener, a listener that raises, and a malformed success, and it refuses a
    non-eligible item WITHOUT touching the listener at all."""
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    item = _local_item("local/Music/daft-punk/one.flac")

    assert await media_signing.signed_media_url(_Request(None), item) is None

    raising = _StubListener(error=RuntimeError("boom"))
    assert await media_signing.signed_media_url(_Request(raising), item) is None
    assert len(raising.calls) == 1

    malformed = _StubListener(result={"mime_type": "audio/flac"})
    assert await media_signing.signed_media_url(_Request(malformed), item) is None
    assert len(malformed.calls) == 1

    signing = _StubListener(result=dict(DEFAULT_RESOLVE_MEDIA_RESULT))
    assert await media_signing.signed_media_url(_Request(signing), item) == HA_SIGNED_URL
    assert signing.calls == [{"type": RESOLVE_MEDIA, "media_content_id": RESOLVED_CONTENT_ID}]
    # One entry, keyed by the item's own URI — the key ``media_api`` uses, which
    # is what makes the two surfaces' entries one and the same.
    assert list(media_signing._SIGNED_CACHE) == [item["uri"]]

    refused = _StubListener(result=dict(DEFAULT_RESOLVE_MEDIA_RESULT))
    result = await media_signing.signed_media_url(_Request(refused), {"provider_mappings": []})
    assert result is None
    assert refused.calls == []  # eligibility gates the listener, always


async def test_adapter_never_raises_for_a_re_typed_item(monkeypatch):
    """Malformed MA JSON degrades to "no redirect", never a 500: a non-dict item
    and an item whose mappings are not a list are both ``None``."""
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    assert await media_signing.signed_media_url(_Request(), None) is None
    assert await media_signing.signed_media_url(_Request(), "not-a-dict") is None
    assert await media_signing.signed_media_url(_Request(), {"provider_mappings": "nope"}) is None


def test_moved_semantics_are_unchanged_by_the_extraction():
    """The cache semantics the unit freezes as byte-identical: bounded 256 and a
    signed TTL of 3600 s (well under HA's 24 h ``CONTENT_AUTH_EXPIRY_TIME``,
    fact 11) — read through ``media_api`` too, so a rename cannot silently split
    the two modules' values."""
    assert media_signing._CACHE_MAX_ENTRIES == 256
    assert media_signing._SIGNED_URL_TTL_SECONDS == 3600.0
    assert media_api._CACHE_MAX_ENTRIES == media_signing._CACHE_MAX_ENTRIES

    cache: dict[str, int] = {}
    for i in range(media_api._CACHE_MAX_ENTRIES + 1):
        media_api._cache_put(cache, f"k{i}", i)
    assert len(cache) == media_signing._CACHE_MAX_ENTRIES
    assert "k0" not in cache and f"k{media_signing._CACHE_MAX_ENTRIES}" in cache
