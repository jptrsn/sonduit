"""getCoverArt (subsonic-api unit-05 Step 1).

Pins the frozen cover-art redirect contract over HTTP: the 302 + verbatim
``Location`` (no body, no bytes through sonduit — invariant 9's literal),
the U2 key-present predicate (``is not None``: ``""`` redirects), the
lowest-id-member cover resolution with teeth against "first member"/"any
member", the frozen first-album-only artist asymmetry (U5-C4b), the lenient
entity-id tolerance (each non-``ca-`` shape byte-equals its ``ca-`` twin),
the catalog round-trip (an issued coverArt always resolves), the 10/40/70
failure envelopes at HTTP 200, ``size`` accepted-and-ignored, and the
zero-MA / zero-counter-write claims (facts 7, NFR-1) over the redirect path.

Client note: starlette 1.7.0's ``TestClient`` defaults ``follow_redirects``
to True, which would chase the ``Location`` to ma.test and die in the
transport — the redirect assertions need it OFF, so this file builds its
own clients (mirroring conftest's ``client`` and the catalog ``ma_app``)
and the ``status_code == 302`` assertion itself proves the setting stuck.
"""

import asyncio
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app.db.repositories import get_or_insert_track
from app.db.subsonic_credentials import upsert_bootstrap
from app.ha.config import HAConfig
from app.main import create_app
from app.subsonic import media_api
from app.subsonic.ids import (
    album_id,
    artist_id,
    cover_album_id,
    cover_artist_id,
    cover_song_id,
    song_id,
)
from tests import ma_fixtures
from tests.ha_ws_mock import DEFAULT_RESOLVE_MEDIA_RESULT, RESOLVE_MEDIA, MockHAServer
from tests.ma_fixtures import LOCAL, SPOTIFY, MockMA

USERNAME = "alice"
PASSWORD = "sesame"
KEY_A = "a" * 40
USER_ID = "default"


async def _seed(client):
    await upsert_bootstrap(client.app.state.db, USER_ID, USERNAME, PASSWORD, [KEY_A])


def _query(**auth):
    merged = {"v": "1.16.1", "c": "test", "u": USERNAME, "p": PASSWORD}
    merged.update(auth)
    return {k: v for k, v in merged.items() if v is not None}


async def _moved(client, **auth):
    """getCoverArt success: 302 (follow_redirects OFF — the status code
    itself is the proof), Location verbatim, empty body (no bytes)."""
    await _seed(client)
    response = client.get("/rest/getCoverArt", params=_query(**auth))
    assert response.status_code == 302, (response.status_code, response.content)
    assert response.content == b""
    return response.headers["location"]


async def _ok_body(client, path, **auth):
    await _seed(client)
    response = client.get(path, params=_query(**auth))
    assert response.status_code == 200, response.status_code
    body = response.json()["subsonic-response"]
    assert body["status"] == "ok", body
    return body


async def _fail(client, code, **auth):
    await _seed(client)
    control = client.get("/rest/ping", params=_query())
    assert control.json()["subsonic-response"]["status"] == "ok"  # two-claim control
    response = client.get("/rest/getCoverArt", params=_query(**auth))
    assert response.status_code == 200  # invariant 23: failures ride HTTP 200
    body = response.json()["subsonic-response"]
    assert body["status"] == "failed"
    assert body["error"]["code"] == code, body["error"]
    return body


async def _track(client, provider, item, title, **fields):
    row, created = await get_or_insert_track(
        client.app.state.db, provider, item, {"title": title, **fields}
    )
    assert created is True
    return row


async def _dump(client):
    return await client.app.state.db.query("SELECT * FROM tracks ORDER BY id")


@pytest.fixture()
def media_client(tmp_path):
    """Redirect-probing client: follow_redirects must be OFF (starlette's
    TestClient defaults True); otherwise mirrors conftest's ``client``."""
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=MockMA().client())
    with TestClient(app, follow_redirects=False) as test_client:
        yield test_client


@pytest.fixture()
def ma_app(tmp_path):
    """App on its own MockMA; the startup provider-scope reconcile's leading
    ``providers`` calls are cleared once after lifespan start (catalog
    precedent). follow_redirects OFF for the same reason as media_client."""
    mock = MockMA()
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app, follow_redirects=False) as test_client:
        mock.requests.clear()
        yield test_client, mock


# --- ca-tr: row's own artwork_url, size ignored, key-present predicate ----------------


async def test_cover_art_song_redirects_to_rows_artwork_url(media_client):
    row = await _track(
        media_client, "local", "ca-s1", "Arted", artwork_url="http://ma.test/art/1.png"
    )
    assert await _moved(media_client, id=cover_song_id(row["id"])) == "http://ma.test/art/1.png"
    # size is accepted-and-ignored: a plausible one and a nonsense one must
    # not change the outcome (it is never read, so no value can).
    assert (
        await _moved(media_client, id=cover_song_id(row["id"]), size=64)
        == "http://ma.test/art/1.png"
    )
    assert (
        await _moved(media_client, id=cover_song_id(row["id"]), size="bogus")
        == "http://ma.test/art/1.png"
    )


async def test_cover_art_song_empty_string_artwork_still_redirects(media_client):
    """U2's key-present predicate (``is not None``, the ``_cover_of``/``_child``
    precedent): ``""`` is a PRESENT artwork_url — 302 with an empty Location."""
    row = await _track(media_client, "local", "ca-empty", "EmptyArt", artwork_url="")
    assert await _moved(media_client, id=cover_song_id(row["id"])) == ""


# --- ca-al: lowest-id member WITH artwork (teeth vs first/any member) -----------------


async def test_cover_art_album_picks_lowest_id_member_with_artwork(media_client):
    first = await _track(media_client, "local", "alb-1", "NoArt", album="Cov", artist="CovAr")
    low = await _track(
        media_client,
        "local",
        "alb-2",
        "Low",
        album="Cov",
        artist="CovAr",
        artwork_url="http://ma.test/album-low.png",
    )
    high = await _track(
        media_client,
        "local",
        "alb-3",
        "High",
        album="Cov",
        artist="CovAr",
        artwork_url="http://ma.test/album-high.png",
    )
    assert first["id"] < low["id"] < high["id"]  # the fixture IS id-ordered as intended
    # first[0] has NO artwork and high is the later member: "first member"
    # and "any member" are both the wrong answer here.
    assert (
        await _moved(media_client, id=cover_album_id(album_id("Cov", "CovAr")))
        == "http://ma.test/album-low.png"
    )


async def test_cover_art_album_without_artwork_members_70(media_client):
    await _track(media_client, "local", "zb-1", "Plain", album="NoCov", artist="NC")
    await _fail(media_client, 70, id=cover_album_id(album_id("NoCov", "NC")))


# --- ca-ar: frozen first-album-only asymmetry (U5-C4b) --------------------------------


async def test_cover_art_artist_first_album_asymmetry_70(media_client):
    """albums[0] (first_seen) carries NO artwork at all; the later album
    does. ArtistGroup.cover_art is albums[0]'s (U2-frozen), so the answer is
    70 — the deeper artwork must not rescue it. Control in the same state:
    the later album's OWN coverArt id resolves fine."""
    await _track(media_client, "local", "as-1", "Dull", album="Dull Album", artist="Asym")
    await _track(
        media_client,
        "local",
        "as-2",
        "Bright",
        album="Bright Album",
        artist="Asym",
        artwork_url="http://ma.test/later.png",
    )
    await _fail(media_client, 70, id=cover_artist_id(artist_id("Asym")))
    assert (
        await _moved(media_client, id=cover_album_id(album_id("Bright Album", "Asym")))
        == "http://ma.test/later.png"
    )


async def test_cover_art_artist_uses_first_albums_cover_member(media_client):
    """albums[0] carries artwork at a NON-minimal member id (its first
    member lacks artwork) and albums[1] carries a DIFFERENT artwork: the
    redirect is albums[0]'s lowest-artwork member — not albums[1]'s."""
    await _track(media_client, "local", "sy-1", "First NoArt", album="One", artist="Sym")
    await _track(
        media_client,
        "local",
        "sy-2",
        "First Low",
        album="One",
        artist="Sym",
        artwork_url="http://ma.test/one.png",
    )
    await _track(
        media_client,
        "local",
        "sy-3",
        "Second",
        album="Two",
        artist="Sym",
        artwork_url="http://ma.test/two.png",
    )
    assert (
        await _moved(media_client, id=cover_artist_id(artist_id("Sym"))) == "http://ma.test/one.png"
    )


# --- lenient entity ids: byte-equal to the ca- twins -----------------------------------


async def test_lenient_song_id_answers_exactly_like_cover_twin(media_client):
    row = await _track(
        media_client, "local", "le-s1", "Lens", artwork_url="http://ma.test/lens-song.png"
    )
    cover = await _moved(media_client, id=cover_song_id(row["id"]))
    lenient = await _moved(media_client, id=song_id(row["id"]))
    assert lenient == cover == "http://ma.test/lens-song.png"


async def test_lenient_album_id_answers_exactly_like_cover_twin(media_client):
    await _track(
        media_client,
        "local",
        "le-a1",
        "LensA",
        album="Lens Album",
        artist="LensA",
        artwork_url="http://ma.test/lens-album.png",
    )
    aid = album_id("Lens Album", "LensA")
    cover = await _moved(media_client, id=cover_album_id(aid))
    lenient = await _moved(media_client, id=aid)
    assert lenient == cover == "http://ma.test/lens-album.png"


async def test_lenient_artist_id_answers_exactly_like_cover_twin(media_client):
    await _track(
        media_client,
        "local",
        "le-r1",
        "LensR",
        album="Lens R Album",
        artist="LensR",
        artwork_url="http://ma.test/lens-artist.png",
    )
    aid = artist_id("LensR")
    cover = await _moved(media_client, id=cover_artist_id(aid))
    lenient = await _moved(media_client, id=aid)
    assert lenient == cover == "http://ma.test/lens-artist.png"


# --- round trip: a catalog-issued coverArt always resolves -----------------------------


async def test_cover_art_round_trip_from_get_album_and_get_artist(media_client):
    await _track(
        media_client,
        "local",
        "rt-1",
        "RT",
        album="RT Album",
        artist="RT Artist",
        artwork_url="http://ma.test/rt.png",
    )
    album = (await _ok_body(media_client, "/rest/getAlbum", id=album_id("RT Album", "RT Artist")))[
        "album"
    ]
    artist = (await _ok_body(media_client, "/rest/getArtist", id=artist_id("RT Artist")))["artist"]
    # What the catalog ISSUES: the album's is ca-al-<album.id>; the artist's
    # is albums[0]'s cover_art — the ca-al- form of the first album (U2's
    # frozen rule, catalog tests' "first album's" pin), not ca-ar-<artist.id>.
    assert album["coverArt"] == cover_album_id(album["id"])
    assert artist["coverArt"] == cover_album_id(album["id"])
    assert await _moved(media_client, id=album["coverArt"]) == "http://ma.test/rt.png"
    assert await _moved(media_client, id=artist["coverArt"]) == "http://ma.test/rt.png"


# --- failures: 70 shapes (byte-equal twins), 10, artwork-NULL row ----------------------


async def test_cover_art_unknown_malformed_and_garbage_ids_70(media_client):
    await _track(
        media_client,
        "local",
        "f-1",
        "F",
        album="FA",
        artist="FAr",
        artwork_url="http://ma.test/f.png",
    )  # non-empty library (control context)
    for bad in (
        "ca-tr-999999",
        "ca-al-nope",
        "ca-ar-nope",
        "tr-999999",
        "garbage",
        "ca-tr-abc",
        "ca-tr--1",
    ):
        await _fail(media_client, 70, id=bad)
    # Missing vs malformed twins answer 70 both ways — byte-equal bodies.
    assert await _fail(media_client, 70, id="ca-tr-999999") == await _fail(
        media_client, 70, id="ca-tr-abc"
    )
    assert await _fail(media_client, 70, id="ca-al-nope") == await _fail(
        media_client, 70, id="al-nope"
    )
    assert await _fail(media_client, 70, id="ca-ar-nope") == await _fail(
        media_client, 70, id="ar-nope"
    )


async def test_cover_art_song_row_without_artwork_70(media_client):
    """The never-issued-id arm: U2 issues ``ca-tr-`` only for rows carrying
    artwork, so a NULL-artwork row (both spellings) is 70 — contrast the
    ``""``-artwork 302 pin above (present vs NULL is the discriminator)."""
    row = await _track(media_client, "local", "na-1", "NoArtwork")
    await _fail(media_client, 70, id=cover_song_id(row["id"]))
    await _fail(media_client, 70, id=song_id(row["id"]))


async def test_cover_art_missing_id_10(media_client):
    await _fail(media_client, 10, id=None)
    await _fail(media_client, 10, id="")


async def test_cover_art_unauthenticated_40(media_client):
    """The handler's own gate (invariant 25/A2): valid u/v/c without a
    credential is a 40. Same-endpoint controls: the authenticated redirect
    before it, _fail's ok-ping inside it."""
    row = await _track(media_client, "local", "au-1", "Auth", artwork_url="http://ma.test/auth.png")
    assert await _moved(media_client, id=cover_song_id(row["id"])) == "http://ma.test/auth.png"
    await _fail(media_client, 40, p=None, id=cover_song_id(row["id"]))


# --- zero MA (NFR-1) + read-only tracks (fact 7, invariant 9's literal) ----------------


async def test_cover_art_touches_no_ma_and_leaves_tracks_untouched(ma_app):
    client, mock = ma_app
    arted = await _track(
        client, "local", "m-1", "M1", album="MA", artist="MAr", artwork_url="http://ma.test/m.png"
    )
    plain = await _track(client, "local", "m-2", "M2", album="MB", artist="MAr")
    before = await _dump(client)
    assert mock.requests == []  # startup providers-clear precedent (fixture)
    assert await _moved(client, id=cover_song_id(arted["id"])) == "http://ma.test/m.png"
    assert await _moved(client, id=cover_album_id(album_id("MA", "MAr"))) == "http://ma.test/m.png"
    assert await _moved(client, id=cover_artist_id(artist_id("MAr"))) == "http://ma.test/m.png"
    assert await _moved(client, id=album_id("MA", "MAr")) == "http://ma.test/m.png"
    await _fail(client, 70, id="ca-tr-999999")  # failure probes included
    await _fail(client, 70, id="garbage")
    await _fail(client, 10, id=None)
    plain_cover = cover_song_id(plain["id"])  # artwork-NULL arm
    assert plain_cover.startswith("ca-tr-")
    await _fail(client, 70, id=plain_cover)
    assert mock.requests == []  # every probe (success and failure) redirected only
    assert await _dump(client) == before  # byte-identical rows: no counters, no writes


def test_media_api_imports_no_counter_writer():
    """Invariant 9's literal / fact 7, pinned statically: media answers never
    touch the playback counters (the dump equality above is the behavioural
    twin — this guards the module's import surface against a future edit)."""
    assert not hasattr(media_api, "update_playback_stats")


# =================================================================================
# Step 3: stream/download — the WS-signed-URL redirect (D8, facts 7/9/10/11).
# =================================================================================

HELP_URL = "https://github.com/jptrsn/sonduit"
NOT_SERVED = (
    "this file is not served by Home Assistant — playback of this item is "
    "delegated to Music Assistant"
)
NOT_CONNECTED = "Home Assistant is not connected — file playback requires it"
MA_UNAVAILABLE = "Music Assistant is not available"
HA_SIGNED_URL = DEFAULT_RESOLVE_MEDIA_RESULT["url"]
RESOLVED_CONTENT_ID = "media-source://media_source/local/Music/daft-punk/one.flac"


@pytest.fixture(autouse=True)
def _media_caches_cleared():
    """Module caches are process-global; every test starts and ends empty
    (criterion 4's counts are per-test claims)."""
    media_api._ITEM_CACHE.clear()
    media_api._SIGNED_CACHE.clear()
    yield
    media_api._ITEM_CACHE.clear()
    media_api._SIGNED_CACHE.clear()


@pytest.fixture(autouse=True)
def _media_local_path(monkeypatch):
    """B3 amendment (intent-8 fact 7, D-A1): media reads SONDUIT_MA_LOCAL_PATH
    per call; the fixture library is rooted at the add-on's media share,
    ``/media`` (conftest scrubs the host value first — the same-body
    monkeypatch overrides after it). Arms that probe other roots (the
    ``/share`` declination) or the UNSET arm monkeypatch it in the test
    body, after this fixture."""
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", "/media")


class _HAServerThread:
    """MockHAServer on a dedicated event-loop thread.

    The app's HA listener runs on TestClient's portal thread and the request
    handler awaits its ``media_source/resolve_media`` reply INSIDE a blocking
    ``client.get`` — a same-loop server would be starved exactly then (the
    hang shape AGENTS.md/the unit brief warn about). Off-loop, both sides
    progress while the test thread blocks. Teardown runs in EVERY path.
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


@pytest.fixture()
def ha_app(tmp_path):
    """App wired to MockHA (HAConfig idiom of test_ha_listener.py:41) on its
    own MockMA; the listener is CONNECTED before yield (the resolve calls
    must not race the handshake), MockMA's reconcile requests cleared once
    (catalog precedent)."""
    thread = _HAServerThread(token="tok")
    try:
        thread.start()
        mock = MockMA()
        app = create_app(
            db_path=tmp_path / "sonduit.db",
            ma_client=mock.client(),
            ha_config=HAConfig(ws_url=thread.uri, token="tok", enabled=True),
        )
        with TestClient(app, follow_redirects=False) as client:
            listener = app.state.ha_listener
            deadline = time.monotonic() + 10.0
            while not listener.connected:
                if time.monotonic() > deadline:
                    raise AssertionError("HA listener never connected")
                time.sleep(0.02)
            mock.requests.clear()
            yield client, mock, thread.server
    finally:
        thread.stop()


def _ma_command_count(mock, command):
    return sum(1 for _, body in mock.requests if body.get("command") == command)


def _resolve_frames(server):
    return [
        frame
        for received in server.received
        for frame in received
        if frame.get("type") == RESOLVE_MEDIA
    ]


async def _moved_media(client, path, **auth):
    await _seed(client)
    response = client.get(path, params=_query(**auth))
    assert response.status_code == 302, (response.status_code, response.content)
    assert response.content == b""
    return response.headers["location"]


async def _fail_media(client, path, code, **auth):
    await _seed(client)
    control = client.get("/rest/ping", params=_query())
    assert control.json()["subsonic-response"]["status"] == "ok"  # two-claim control
    response = client.get(path, params=_query(**auth))
    assert response.status_code == 200  # invariant 23: failures ride HTTP 200
    body = response.json()["subsonic-response"]
    assert body["status"] == "failed"
    assert body["error"]["code"] == code, body["error"]
    return body


def _media_row_uri(row):
    return f"{row['provider']}://track/{row['provider_item_id']}"


# --- criterion 1: the /media success — 302 verbatim to the HA-signed URL ---------------


async def test_stream_media_item_redirects_to_ha_signed_url(ha_app):
    client, mock, server = ha_app
    row = await _track(client, LOCAL, "f-1", "Midnight City")
    assert _media_row_uri(row) == ma_fixtures.LOCAL_TRACK["uri"]  # seed hits the fixture
    location = await _moved_media(client, "/rest/stream", id=song_id(row["id"]))
    assert location == HA_SIGNED_URL  # byte-equal, no sonduit-composed query
    assert "token" not in location.lower()
    frames = _resolve_frames(server)
    assert len(frames) == 1
    frame = frames[0]
    assert {k: v for k, v in frame.items() if k != "id"} == {
        "type": RESOLVE_MEDIA,
        "media_content_id": RESOLVED_CONTENT_ID,
    }
    assert isinstance(frame["id"], int)
    # Harness control (two-claim rule): the MA item lookup really happened.
    assert _ma_command_count(mock, "music/item_by_uri") == 1


async def test_download_media_item_matches_the_stream_redirect(ha_app):
    client, _, server = ha_app
    row = await _track(client, LOCAL, "f-1", "Midnight City")
    location = await _moved_media(client, "/rest/download", id=song_id(row["id"]))
    assert location == HA_SIGNED_URL
    assert "token" not in location.lower()
    assert _resolve_frames(server)[0]["media_content_id"] == RESOLVED_CONTENT_ID


async def test_stream_transcoding_params_are_accepted_and_ignored(ha_app):
    """The four transcoding params (``maxBitRate``/``format``/``timeOffset``/
    ``estimateContentLength``) are read by no code path (no transcoding
    exists), so none of them can change the 302."""
    client, _, server = ha_app
    row = await _track(client, LOCAL, "f-1", "Midnight City")
    plain = await _moved_media(client, "/rest/stream", id=song_id(row["id"]))
    loaded = await _moved_media(
        client,
        "/rest/stream",
        id=song_id(row["id"]),
        maxBitRate=128000,
        format="mp3",
        timeOffset=42,
        estimateContentLength="true",
    )
    assert loaded == plain == HA_SIGNED_URL
    # The signed cache kept the second call off the listener entirely.
    assert len(_resolve_frames(server)) == 1


# --- criterion 2/3: the honest 0s, the 70s, and the listener-None arm ------------------


async def test_stream_outside_media_share_answers_honest_zero(ha_app, monkeypatch):
    """A scan root DECLARED OUTSIDE the media namespace: LOCAL_TRACK_OUTSIDE's
    composed ``/share/...`` path is a real file that HA cannot serve — the
    delegated-playback message, byte-equal, with helpUrl, at HTTP 200
    (``file_mapping`` returned it; ``eligible`` refused it, unit-01 build
    step 1(f)). Control in the same state: the /media row of the SAME app
    302s once the root is back at /media (two-claim rule), and the honest
    arm touched no listener (the branch gate is the composed path, and only
    the composed path)."""
    client, _, server = ha_app
    outside = await _track(client, "local", "f-2", "Share Mount")  # local://track/f-2
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", "/share")
    body = await _fail_media(client, "/rest/stream", 0, id=song_id(outside["id"]))
    assert body["error"]["message"] == NOT_SERVED
    assert body["error"]["helpUrl"] == HELP_URL
    assert _resolve_frames(server) == []  # never consulted for a non-/media path
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", "/media")
    media = await _track(client, LOCAL, "f-1", "Midnight City")
    assert await _moved_media(client, "/rest/stream", id=song_id(media["id"])) == HA_SIGNED_URL


async def test_stream_flat_url_drift_guard_answers_honest_zero(ha_app):
    """unit-01 D5's drift guard (LOCAL_TRACK_FLAT_URL): a `filesystem_local`
    item that carries ONLY a top-level ``url`` — the shape ma_fixtures used to
    invent and the real ``music/item_by_uri`` serialization never produces
    (intent-8 fact 2) — must answer the honest error 0. This is the negative
    control that makes the fixture correction verifiable rather than
    self-consistent: a revert of the url-source line back to
    ``item.get("url")`` turns THIS test green and the redirecting-item test
    red (the two-claim rule). Control in the same state: the corrected
    ``/media`` mapping row of the SAME app still 302s, and the MA lookup
    really happened (so the 0 is the eligibility gate, not a missing item)."""
    client, mock, server = ha_app
    flat = await _track(client, LOCAL, "f-3", "Drift Guard")  # only a flat url
    body = await _fail_media(client, "/rest/stream", 0, id=song_id(flat["id"]))
    assert body["error"]["message"] == NOT_SERVED
    assert body["error"]["helpUrl"] == HELP_URL
    assert _ma_command_count(mock, "music/item_by_uri") == 1  # item consulted
    assert _resolve_frames(server) == []  # gated before the signed leg
    download_body = await _fail_media(client, "/rest/download", 0, id=song_id(flat["id"]))
    assert download_body == body  # stream/download share one impl
    media = await _track(client, LOCAL, "f-1", "Midnight City")  # real-shape twin
    assert await _moved_media(client, "/rest/stream", id=song_id(media["id"])) == HA_SIGNED_URL


async def test_stream_real_ma_track_shape_redirects_when_root_declared(ha_app):
    """Review F1's arm, CLOSED by the B3 amendment: ``LOCAL_TRACK_MA_REAL`` is
    a track built from MA 2.10.13's REAL track-mapping field set —
    ``_parse_track_impl`` (providers/filesystem_local/__init__.py:2437) sets
    no ``url``, the wire carries ``url: null`` (live-verified on the add-on
    2026-11-25), and the identity is the relative ``item_id``. Reading the
    mapping is necessary but NOT sufficient — the declared root supplies the
    path (intent-8 fact 7), and THIS is the item a real MA hands back that
    now redirects. The composed content id is asserted byte-equal; the flat
    drift-guard item in the same app still answers the honest 0 (two-claim
    rule: the 302 here is the composition, not a flat-key read)."""
    client, mock, server = ha_app
    real = await _track(client, LOCAL, "Music/daft-punk/get-lucky.flac", "Get Lucky")
    location = await _moved_media(client, "/rest/stream", id=song_id(real["id"]))
    assert location == HA_SIGNED_URL
    frames = _resolve_frames(server)
    assert frames[0]["media_content_id"] == (
        "media-source://media_source/Music/daft-punk/get-lucky.flac"
    )
    assert _ma_command_count(mock, "music/item_by_uri") == 1  # the item was really consulted
    download_body = await _moved_media(client, "/rest/download", id=song_id(real["id"]))
    assert download_body == location  # stream/download share one impl
    flat = await _track(client, LOCAL, "f-3", "Drift Guard")  # only a flat url
    body = await _fail_media(client, "/rest/stream", 0, id=song_id(flat["id"]))
    assert body["error"]["message"] == NOT_SERVED  # the negative control


async def test_stream_without_declared_scan_root_answers_honest_zero(ha_app, monkeypatch):
    """D-A1 (the off-until-configured pin): SONDUIT_MA_LOCAL_PATH unset —
    even the fully-corrected wire-shape item answers the honest error 0:
    never a guessed root. The MA lookup really happened (the 0 is the
    eligibility gate, not a missing item) and no signed leg was attempted.
    Control in the same state: declaring the root flips the SAME row to the
    302 (the two-claim rule)."""
    client, mock, server = ha_app
    media = await _track(client, LOCAL, "f-1", "Midnight City")
    monkeypatch.delenv("SONDUIT_MA_LOCAL_PATH")
    body = await _fail_media(client, "/rest/stream", 0, id=song_id(media["id"]))
    assert body["error"]["message"] == NOT_SERVED
    assert body["error"]["helpUrl"] == HELP_URL
    assert _ma_command_count(mock, "music/item_by_uri") == 1  # item consulted
    assert _resolve_frames(server) == []  # gated before the signed leg
    download_body = await _fail_media(client, "/rest/download", 0, id=song_id(media["id"]))
    assert download_body == body  # stream/download share one impl
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", "/media")
    assert await _moved_media(client, "/rest/stream", id=song_id(media["id"])) == HA_SIGNED_URL


async def test_stream_smb_url_answers_same_honest_zero(ma_app, monkeypatch):
    """``smb://`` arm via a test-local registration in the mock's own dispatch
    dict (monkeypatch.setitem: zero new machinery, restored after the test):
    same byte-equal 0 as the /share arm. unit-01: the item now carries the
    mapping in MA's real shape with ``filesystem_smb`` — the domain fact 3
    names as a *separate* provider domain — so this probes the domain gate
    rather than accidentally passing on a mapping-less item."""
    client, _ = ma_app
    monkeypatch.setitem(
        ma_fixtures._TRACKS_BY_URI,
        "smb--share://track/s1",
        {
            "uri": "smb--share://track/s1",
            "media_type": "track",
            "provider_mappings": [
                {
                    "item_id": "s1",
                    "provider_domain": "filesystem_smb",
                    "provider_instance": "smb--share",
                    "available": True,
                    "in_library": True,
                    "is_unique": False,
                    "audio_format": {},
                    "url": "smb://nas/share/x.flac",
                    "details": "1730000002",
                }
            ],
        },
    )
    row = await _track(client, "smb--share", "s1", "SMB")
    body = await _fail_media(client, "/rest/stream", 0, id=song_id(row["id"]))
    assert body["error"]["message"] == NOT_SERVED
    assert body["error"]["helpUrl"] == HELP_URL


async def test_stream_streaming_provider_url_none_answers_honest_zero(ma_app):
    """SPOTIFY_TRACK (unit-01, intent-8 fact 2: no top-level ``url``, and
    ``provider_mappings: []`` — nothing local exists) — delegated to MA,
    error 0, and the 302-vs-0 discriminator is the mapping, not the provider
    name."""
    client, mock = ma_app
    row = await _track(client, SPOTIFY, "T1", "Get Lucky")
    body = await _fail_media(client, "/rest/download", 0, id=song_id(row["id"]))
    assert body["error"]["message"] == NOT_SERVED
    assert _ma_command_count(mock, "music/item_by_uri") == 1  # the item was really consulted


async def test_stream_ma_404_answers_70_after_the_ma_call(ma_app):
    """Row present, MA 404 (unknown uri): 70 — and the MA call HAPPENED
    (contrast the missing-row pin). Two calls answer 70 twice: a None item
    is NOT cached (MA-recovery re-query; documented judgment)."""
    client, mock = ma_app
    row = await _track(client, "gone", "x1", "Ghost")
    assert _media_row_uri(row) == "gone://track/x1"
    await _fail_media(client, "/rest/stream", 70, id=song_id(row["id"]))
    await _fail_media(client, "/rest/stream", 70, id=song_id(row["id"]))
    assert _ma_command_count(mock, "music/item_by_uri") == 2


async def test_stream_ma_down_answers_not_available_zero(ma_app):
    """MA-down call-site mapping (U5-C2 ruling-extension — checked: the
    subsonic dispatcher registers a SubsonicError handler ONLY; the app-wide
    MA handler would render an OFF-envelope JSON 502/503): the API-error arm
    (HTTP 500 → MAAPIError) and the unreachable arm (ConnectError →
    MAConnectionError) both answer the SAME byte-equal error 0 at HTTP 200.
    ok-ping controls inside _fail_media (ping answers despite MA being down).
    """
    client, mock = ma_app
    media = await _track(client, LOCAL, "f-1", "Midnight City")
    mock.fail = "http500"
    body = await _fail_media(client, "/rest/stream", 0, id=song_id(media["id"]))
    assert body["error"]["message"] == MA_UNAVAILABLE
    assert body["error"]["helpUrl"] == HELP_URL
    mock.fail = "connect"
    assert await _fail_media(client, "/rest/download", 0, id=song_id(media["id"])) == body


async def test_stream_missing_row_answers_70_without_any_ma_call(ma_app):
    """The row-missing 70 fires BEFORE any MA call (U5 contract step 1):
    the MockMA request list stays EMPTY across the probe (and its ok-ping)."""
    client, mock = ma_app
    await _track(client, LOCAL, "f-1", "Midnight City")  # non-empty library control
    assert mock.requests == []
    await _fail_media(client, "/rest/stream", 70, id="tr-999999")
    assert mock.requests == []


async def test_stream_listener_none_answers_not_connected_zero(media_client):
    """No HA (HA-less app: ``app.state.ha_listener is None``, U5-C9): even a
    fully-resolved /media item answers the not-connected 0, byte-equal.
    Control: the same item's coverArt still 302s (the app is healthy)."""
    client = media_client
    row = await _track(client, LOCAL, "f-1", "Midnight City")
    assert client.app.state.ha_listener is None
    body = await _fail_media(client, "/rest/stream", 0, id=song_id(row["id"]))
    assert body["error"]["message"] == NOT_CONNECTED
    assert body["error"]["helpUrl"] == HELP_URL
    arted = await _track(client, "local", "nc-a", "Art", artwork_url="http://ma.test/a.png")
    assert await _moved_media(client, "/rest/getCoverArt", id=cover_song_id(arted["id"])) == (
        "http://ma.test/a.png"
    )


# --- criterion 4: the two bounded caches ------------------------------------------------


async def test_caches_collapse_repeat_calls_to_one_ma_and_one_resolve(ha_app):
    """stream+download+stream on one item: ONE ``music/item_by_uri`` (item
    cache, U5-C3) and ONE ``media_source/resolve_media`` (signed cache).
    A SECOND, different item is uncached: its own MA call (and its own
    honest-0, so its own zero resolves — the item cache never crosses uris)."""
    client, mock, server = ha_app
    media = await _track(client, LOCAL, "f-1", "Midnight City")
    spotify = await _track(client, SPOTIFY, "T1", "Get Lucky")
    assert await _moved_media(client, "/rest/stream", id=song_id(media["id"])) == HA_SIGNED_URL
    assert await _moved_media(client, "/rest/download", id=song_id(media["id"])) == HA_SIGNED_URL
    assert await _moved_media(client, "/rest/stream", id=song_id(media["id"])) == HA_SIGNED_URL
    assert _ma_command_count(mock, "music/item_by_uri") == 1
    assert len(_resolve_frames(server)) == 1
    await _fail_media(client, "/rest/stream", 0, id=song_id(spotify["id"]))
    assert _ma_command_count(mock, "music/item_by_uri") == 2  # uncached second uri
    assert len(_resolve_frames(server)) == 1  # and it never reached the listener


def test_cache_put_evicts_first_inserted_at_capacity():
    """Review round 1 (F1): the eviction line must actually run. 257
    distinct puts → bound 256, the FIRST-inserted key gone, the last
    present. (Pre-fix this raised TypeError: plain dict.popitem() takes
    no keyword arguments — the line had never executed in any test.)"""
    cache: dict[str, int] = {}
    for i in range(media_api._CACHE_MAX_ENTRIES + 1):
        media_api._cache_put(cache, f"k{i}", i)
    assert len(cache) == media_api._CACHE_MAX_ENTRIES
    assert "k0" not in cache
    assert f"k{media_api._CACHE_MAX_ENTRIES}" in cache
    assert "k1" in cache  # only the first-inserted was evicted


def test_cache_put_reput_at_capacity_keeps_original_position():
    """Review round 1 (F1), position semantics pinned: a re-put of an
    EXISTING key at capacity leaves the count unchanged and keeps the
    key's ORIGINAL insertion position (plain-dict semantics — fine for a
    count bound), so the NEXT overflow put still evicts the original
    first-inserted key, not the re-put one."""
    n = media_api._CACHE_MAX_ENTRIES
    cache: dict[str, int] = {}
    for i in range(n):
        media_api._cache_put(cache, f"k{i}", i)
    media_api._cache_put(cache, "k0", 999)  # re-put at capacity
    assert len(cache) == n  # count unchanged
    assert cache["k0"] == 999
    media_api._cache_put(cache, "k-new", 1)  # one over -> evict ORIGINAL first
    assert len(cache) == n
    assert "k0" not in cache  # re-put did NOT move it behind k1..k{n-1}
    assert "k1" in cache
    assert "k-new" in cache


async def test_stream_survives_item_cache_at_capacity(ha_app):
    """Review round 1 (F1) LIVE: 256 poison entries in the ITEM cache +
    one real stream → 302 (not 500, not an envelope) and the cache stays
    bounded. Pre-fix the eviction raised TypeError inside the handler."""
    client, mock, _ = ha_app
    media_api._ITEM_CACHE.update({f"poison://{i}": {"url": "/media/poison"} for i in range(256)})
    row = await _track(client, LOCAL, "f-1", "Midnight City")
    location = await _moved_media(client, "/rest/stream", id=song_id(row["id"]))
    assert location == HA_SIGNED_URL
    assert len(media_api._ITEM_CACHE) == media_api._CACHE_MAX_ENTRIES
    assert _media_row_uri(row) in media_api._ITEM_CACHE
    assert _ma_command_count(mock, "music/item_by_uri") == 1  # the real lookup happened


async def test_stream_survives_signed_cache_at_capacity(ha_app):
    """Review round 1 (F1) LIVE over _SIGNED_CACHE: warm ITEM cache (the
    stream never touches MA), 256 poison signed entries → the signed put
    evicts one and the 302 still happens. Pre-fix: TypeError → 500."""
    client, mock, server = ha_app
    row = await _track(client, LOCAL, "f-1", "Midnight City")
    uri = _media_row_uri(row)
    media_api._ITEM_CACHE[uri] = ma_fixtures.LOCAL_TRACK  # warm item cache
    media_api._SIGNED_CACHE.update(
        {f"poison://{i}": ("http://ha.local/poison", time.monotonic() + 3600.0) for i in range(256)}
    )
    location = await _moved_media(client, "/rest/stream", id=song_id(row["id"]))
    assert location == HA_SIGNED_URL
    assert len(media_api._SIGNED_CACHE) == media_api._CACHE_MAX_ENTRIES
    assert uri in media_api._SIGNED_CACHE
    assert _ma_command_count(mock, "music/item_by_uri") == 0  # warm item cache honored
    assert len(_resolve_frames(server)) == 1  # the signed leg went through the listener


async def test_signed_cache_expiry_re_resolves_without_re_querying_ma(ha_app, monkeypatch):
    """U5-C11/C3: TTL 0.0 makes a stored signature stale on arrival — the
    next call re-resolves through the listener (second resolve frame) while
    the ITEM cache hit keeps ``music/item_by_uri`` at exactly one."""
    client, mock, server = ha_app
    media = await _track(client, LOCAL, "f-1", "Midnight City")
    monkeypatch.setattr("app.ha.media_signing._SIGNED_URL_TTL_SECONDS", 0.0)
    assert await _moved_media(client, "/rest/stream", id=song_id(media["id"])) == HA_SIGNED_URL
    assert await _moved_media(client, "/rest/stream", id=song_id(media["id"])) == HA_SIGNED_URL
    assert len(_resolve_frames(server)) == 2
    assert _ma_command_count(mock, "music/item_by_uri") == 1


# --- criterion 5: counters byte-identical on EVERY branch (fact 7) ----------------------


async def test_stream_and_download_never_touch_the_counters_across_all_branches(
    ha_app, monkeypatch
):
    client, _, _ = ha_app
    media = await _track(client, LOCAL, "f-1", "Midnight City")
    outside = await _track(client, "local", "f-2", "Share Mount")
    spotify = await _track(client, SPOTIFY, "T1", "Get Lucky")
    before = await _dump(client)
    for path in ("/rest/stream", "/rest/download"):
        assert await _moved_media(client, path, id=song_id(media["id"])) == HA_SIGNED_URL  # success
        monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", "/share")  # the /share declination arm
        await _fail_media(client, path, 0, id=song_id(outside["id"]))  # honest 0
        monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", "/media")
        await _fail_media(client, path, 0, id=song_id(spotify["id"]))  # honest 0 (no mapping)
        await _fail_media(client, path, 70, id="tr-999999")  # missing row
        await _fail_media(client, path, 70, id="garbage")  # malformed id
    assert await _dump(client) == before  # play_count/last_played byte-identical


# --- criterion 5b: id guards (70) and the auth gate (40) --------------------------------


async def test_stream_malformed_and_oversized_ids_answer_70(ha_app):
    """ "tr-<n>" guards mirrored from _song_redirect (U4 precedent): shape
    garbage and the ~4300-digit int() cap (ValueError arm) and a
    huge-but-parsable id whose bind OverflowErrors (OverflowError arm —
    the 500 the guard exists to prevent) all answer 70, byte-equal."""
    client, mock, _ = ha_app
    media = await _track(client, LOCAL, "f-1", "Midnight City")
    for bad in ("abc", "tr-abc", "tr--1", "7", "ca-tr-1", "tr-" + "3" * 5000, "tr-" + "9" * 19):
        await _fail_media(client, "/rest/stream", 70, id=bad)
    assert await _fail_media(client, "/rest/stream", 70, id="garbage") == await _fail_media(
        client, "/rest/stream", 70, id="tr-999999"
    )
    assert _ma_command_count(mock, "music/item_by_uri") == 0  # guards fire pre-MA
    assert await _moved_media(client, "/rest/stream", id=song_id(media["id"])) == HA_SIGNED_URL


async def test_stream_unauthenticated_answers_40(ha_app):
    """The handler's own gate (invariant 25): authenticate runs FIRST —
    before require(id), before any row/MA/HA touch. ok-ping control inside
    _fail_media; authenticated 302 control on the same endpoint before it."""
    client, _, _ = ha_app
    row = await _track(client, LOCAL, "f-1", "Midnight City")
    assert await _moved_media(client, "/rest/stream", id=song_id(row["id"])) == HA_SIGNED_URL
    await _fail_media(client, "/rest/stream", 40, p=None, id=song_id(row["id"]))
    await _fail_media(client, "/rest/download", 40, p=None, id=None)


# --- round-2 hardening: control-char Location is a 70, never a bare transport abort ------


async def test_cover_art_control_char_artwork_is_70(media_client):
    """D1's every-failure-is-an-envelope completeness: a stored artwork_url
    with CR/LF cannot split headers (h11 aborts the send), but a bare
    transport abort is not an envelope — the redirect refuses control chars
    as a wrong id instead. Same-state control: a clean row still 302s."""
    clean = await _track(
        media_client, "local", "cc-1", "Clean", artwork_url="http://ma.test/clean.png"
    )
    evil = await _track(
        media_client,
        "local",
        "cc-2",
        "Evil",
        artwork_url="http://ma.test/x\r\nX-Evil: 1",
    )
    assert await _moved(media_client, id=cover_song_id(clean["id"])) == "http://ma.test/clean.png"
    await _fail(media_client, 70, id=cover_song_id(evil["id"]))
