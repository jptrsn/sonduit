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

import pytest
from fastapi.testclient import TestClient

from app.db.repositories import get_or_insert_track
from app.db.subsonic_credentials import upsert_bootstrap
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
from tests.ma_fixtures import MockMA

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
