"""ID3 catalog routes (unit-02-rest-catalog Step 2).

Pins the frozen catalog contract over HTTP: the fact-6 required keys on
every payload shape, the absent-never-fabricated rule (D5), the owner-join
rating ruling (user_ratings only, half-up stars), getArtists' (name, id)
index order, and the code-10/70 failure envelopes. Zero MA calls (NFR-1)
and byte-identical ``tracks`` (invariant 2) are asserted per endpoint
group with a dedicated MockMA-injected app.

Step 3 extends the same harness to the legacy family (getIndexes/
getMusicDirectory, incl. the cross-family id/child agreement with
getAlbum) and the album lists (six pinned orders with deliberate tie
fixtures, the error-0/10 type and size/offset envelopes, and the exact
Child-shaped albumList key set).
"""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.db.repositories import get_or_insert_track
from app.db.subsonic_credentials import upsert_bootstrap
from app.main import create_app
from app.subsonic import catalog_api
from app.subsonic.envelope import SubsonicError
from app.subsonic.ids import album_id, artist_id, cover_album_id, cover_song_id, song_id
from tests.ma_fixtures import MockMA

USERNAME = "alice"
PASSWORD = "sesame"
KEY_A = "a" * 40
USER_ID = "default"

# fact-6 requires {id,isDir,title}; the frozen contract pins the rest.
CHILD_RICH_KEYS = {
    "id",
    "parent",
    "isDir",
    "title",
    "album",
    "artist",
    "playCount",
    "created",
    "albumId",
    "artistId",
    "type",
    "mediaType",
    "duration",
    "coverArt",
    "musicBrainzId",
    "userRating",
    "played",
}
ALBUM_RICH_KEYS = {
    "id",
    "name",
    "artist",
    "artistId",
    "songCount",
    "duration",
    "created",
    "playCount",
    "coverArt",
    "userRating",
    "musicBrainzId",
    "played",
}
ARTIST_RICH_KEYS = {"id", "name", "albumCount", "coverArt", "musicBrainzId"}
FORBIDDEN_KEYS = {
    "track",
    "year",
    "size",
    "suffix",
    "bitRate",
    "discNumber",
    "position",
    "starred",
    "starredAt",
    "tracking",
}

# The rich fixture: one fully-populated track, MB-anchored.
RICH_MB_ALBUM = "mbAl1"
RICH_MB_ARTIST = "mbAr1"
RICH_MB_TRACK = "mbt-1"
RICH_ALBUM_ID = f"al-mb-{RICH_MB_ALBUM}"
RICH_ARTIST_ID = f"ar-mb-{RICH_MB_ARTIST}"


async def _seed(client):
    await upsert_bootstrap(client.app.state.db, USER_ID, USERNAME, PASSWORD, [KEY_A])


def _query(**auth):
    merged = {"v": "1.16.1", "c": "test", "u": USERNAME, "p": PASSWORD}
    merged.update(auth)
    return {k: v for k, v in merged.items() if v is not None}


async def _ok(client, path, **auth):
    await _seed(client)
    response = client.get(path, params=_query(**auth))
    assert response.status_code == 200, response.status_code
    body = response.json()["subsonic-response"]
    assert body["status"] == "ok", body
    return body


async def _fail(client, path, code, **auth):
    await _seed(client)
    control = client.get("/rest/ping", params=_query())
    assert control.json()["subsonic-response"]["status"] == "ok"  # two-claim control
    response = client.get(path, params=_query(**auth))
    assert response.status_code == 200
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


async def _set(client, track_id, **columns):
    """date_added/play_count/last_played are the only fixture-rewritable
    columns (the insertion helper stamps/owns the rest)."""
    assignments = ", ".join(f"{name} = ?" for name in columns)
    await client.app.state.db.execute(
        f"UPDATE tracks SET {assignments} WHERE id = ?",
        (*columns.values(), track_id),
    )


async def _rate(client, track_id, rating, user_id=USER_ID):
    await client.app.state.db.execute(
        "INSERT INTO user_ratings (track_id, user_id, rating) VALUES (?, ?, ?)",
        (track_id, user_id, rating),
    )


async def _rich_track(client, item="rich-1"):
    row = await _track(
        client,
        "spotify",
        item,
        "Rich Song",
        artist="Echo",
        album="Greatest",
        duration=210,
        artwork_url="http://ma.test/imageproxy/ab12",
        mb_track_id=RICH_MB_TRACK,
        mb_album_id=RICH_MB_ALBUM,
        mb_artist_id=RICH_MB_ARTIST,
    )
    await _set(
        client,
        row["id"],
        date_added="2026-02-01T00:00:00.000000Z",
        play_count=7,
        last_played="2026-03-01T00:00:00.000000Z",
    )
    return row


def _walk(node):
    """Every dict in a nested JSON value."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


@pytest.fixture()
def ma_app(tmp_path):
    """App on its own MockMA: the zero-touch claim covers endpoint calls, so
    the startup provider-scope reconcile's leading ``providers`` calls
    (test_ma_api precedent) are cleared once after lifespan start."""
    mock = MockMA()
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app) as test_client:
        mock.requests.clear()
        yield test_client, mock


async def _dump(client):
    return await client.app.state.db.query("SELECT * FROM tracks ORDER BY id")


# --- fact-6 required fields, exact key sets (rich fixture) ------------------------


async def test_get_song_rich_child_exact_key_set(client):
    row = await _rich_track(client)
    await _rate(client, row["id"], 100)
    body = await _ok(client, "/rest/getSong", id=song_id(row["id"]))
    child = body["song"]
    assert set(child) == CHILD_RICH_KEYS
    assert child["id"] == song_id(row["id"])
    assert child["isDir"] is False
    assert child["title"] == "Rich Song"
    assert child["parent"] == RICH_ALBUM_ID
    assert child["albumId"] == RICH_ALBUM_ID
    assert child["artistId"] == RICH_ARTIST_ID
    assert child["type"] == "music" and child["mediaType"] == "song"
    assert child["coverArt"] == cover_song_id(row["id"])
    assert child["musicBrainzId"] == RICH_MB_TRACK
    assert child["userRating"] == 5
    assert child["duration"] == 210
    assert child["playCount"] == 7
    assert child["created"] == "2026-02-01T00:00:00.000000Z"
    assert child["played"] == "2026-03-01T00:00:00.000000Z"


async def test_get_song_sparse_child_omits_nulls_keeps_play_count_zero(client):
    row = await _track(client, "local", "sparse-1", "Sparse")
    body = await _ok(client, "/rest/getSong", id=song_id(row["id"]))
    child = body["song"]
    assert "duration" not in child  # NULL duration omitted
    assert "played" not in child  # NULL last_played omitted
    assert "coverArt" not in child
    assert "musicBrainzId" not in child
    assert "userRating" not in child
    assert child["playCount"] == 0  # COALESCE 0: always present, even unrated/never-played
    assert child["id"] and child["isDir"] is False and child["title"] == "Sparse"
    assert child["album"] == "" and child["artist"] == ""  # None renders as "", key required


async def test_get_album_rich_exact_key_set(client):
    row = await _rich_track(client)
    await _rate(client, row["id"], 100)
    child = (await _ok(client, "/rest/getSong", id=song_id(row["id"])))["song"]
    body = await _ok(client, "/rest/getAlbum", id=RICH_ALBUM_ID)
    album = body["album"]
    assert set(album) == ALBUM_RICH_KEYS | {"song"}
    assert album["id"] == RICH_ALBUM_ID
    assert album["name"] == "Greatest"
    assert album["artist"] == "Echo"
    assert album["artistId"] == RICH_ARTIST_ID
    assert album["songCount"] == 1
    assert album["duration"] == 210  # sum of COALESCE(duration, 0)
    assert album["created"] == "2026-02-01T00:00:00.000000Z"  # MIN date_added
    assert album["playCount"] == 7
    assert album["coverArt"] == cover_album_id(RICH_ALBUM_ID)
    assert album["musicBrainzId"] == RICH_MB_ALBUM
    assert album["played"] == "2026-03-01T00:00:00.000000Z"  # MAX last_played
    assert album["song"] == [child]


async def test_get_artist_rich_exact_key_set(client):
    row = await _rich_track(client)
    await _rate(client, row["id"], 100)
    body = await _ok(client, "/rest/getArtist", id=RICH_ARTIST_ID)
    artist = body["artist"]
    assert set(artist) == ARTIST_RICH_KEYS | {"album"}
    assert artist["id"] == RICH_ARTIST_ID
    assert artist["name"] == "Echo"
    assert artist["albumCount"] == 1
    assert artist["coverArt"] == cover_album_id(RICH_ALBUM_ID)  # first album's
    assert artist["musicBrainzId"] == RICH_MB_ARTIST
    assert set(artist["album"][0]) == ALBUM_RICH_KEYS
    assert artist["album"][0]["userRating"] == 5


# --- rating ruling (owner-join, half-up) ------------------------------------------


async def test_child_star_rating_half_up_matrix(client):
    """rating 0-100 -> max(1, min(5, int(r/20 + 0.5))). Load-bearing rows:
    50 -> 3 and 90 -> 5 are the banker's-rounding discriminators (a
    ``round(rating / 20)`` rewrite gives round(2.5)=2 and round(4.5)=4).
    The 20 -> 1 and 60 -> 3 rows agree under ``round()`` — they pin the
    clamp/floor boundaries, not the rounding rule."""
    for index, (rating, stars) in enumerate(
        [(10, 1), (20, 1), (40, 2), (50, 3), (60, 3), (80, 4), (90, 5), (100, 5)]
    ):
        row = await _track(client, "spotify", f"rate-{index}", f"R{index}", album="Rated")
        await _rate(client, row["id"], rating)
        body = await _ok(client, "/rest/getSong", id=song_id(row["id"]))
        assert body["song"]["userRating"] == stars, (rating, stars)


async def test_zero_rating_omits_user_rating_everywhere(client):
    row = await _track(client, "spotify", "zero", "Zero", album="Zero Album")
    await _rate(client, row["id"], 0)
    song = (await _ok(client, "/rest/getSong", id=song_id(row["id"])))["song"]
    album = (await _ok(client, "/rest/getAlbum", id=album_id("Zero Album", "")))["album"]
    assert "userRating" not in song
    assert "userRating" not in album


async def test_album_user_rating_is_half_up_mean_of_rounded_members(client):
    """Members rated 40 (->2) and 60 (->3): mean 2.5 renders 3 half-up
    (round() would give 2)."""
    a = await _track(client, "spotify", "m1", "M1", album="Pairs")
    b = await _track(client, "spotify", "m2", "M2", album="Pairs")
    await _rate(client, a["id"], 40)
    await _rate(client, b["id"], 60)
    album = (await _ok(client, "/rest/getAlbum", id=album_id("Pairs", "")))["album"]
    assert album["userRating"] == 3


async def test_foreign_user_rating_invisible_on_child(client):
    """Owner-join (invariant 6): a rating stored under another user_id must
    not surface — no ``userRating`` key at all. Control in the same test:
    the identical rating under "default" on a sibling track does render."""
    by_other = await _track(client, "spotify", "own1", "Own1", album="Owners")
    by_me = await _track(client, "spotify", "own2", "Own2", album="Owners")
    await _rate(client, by_other["id"], 100, user_id="someone-else")
    await _rate(client, by_me["id"], 100)
    foreign = (await _ok(client, "/rest/getSong", id=song_id(by_other["id"])))["song"]
    assert "userRating" not in foreign
    mine = (await _ok(client, "/rest/getSong", id=song_id(by_me["id"])))["song"]
    assert mine["userRating"] == 5  # ok control: the route does render the key


async def test_album_user_rating_excludes_foreign_ratings(client):
    """A foreign 100 on the second member would drag the mean to 3 (stars
    1, 5); with the join filtering, only the default user's 20 counts -> 1."""
    m1 = await _track(client, "spotify", "ag1", "AG1", album="Aggreg")
    m2 = await _track(client, "spotify", "ag2", "AG2", album="Aggreg")
    await _rate(client, m1["id"], 20)
    await _rate(client, m2["id"], 100, user_id="someone-else")
    album = (await _ok(client, "/rest/getAlbum", id=album_id("Aggreg", "")))["album"]
    assert album["userRating"] == 1  # not 3
    song = (await _ok(client, "/rest/getSong", id=song_id(m2["id"])))["song"]
    assert "userRating" not in song


async def test_same_ratings_from_default_user_do_count(client):
    """The exclude-foreign fixture with only the rater's user_id changed to
    "default": both members count -> mean(1, 5) half-up -> 3."""
    m1 = await _track(client, "spotify", "ag1", "AG1", album="Aggreg")
    m2 = await _track(client, "spotify", "ag2", "AG2", album="Aggreg")
    await _rate(client, m1["id"], 20)
    await _rate(client, m2["id"], 100)
    album = (await _ok(client, "/rest/getAlbum", id=album_id("Aggreg", "")))["album"]
    assert album["userRating"] == 3


async def test_album_play_count_omitted_when_sum_zero_song_keeps_zero(client):
    row = await _track(client, "spotify", "np", "NoPlays", album="Quiet")
    album = (await _ok(client, "/rest/getAlbum", id=album_id("Quiet", "")))["album"]
    assert "playCount" not in album  # SUM == 0 -> omitted
    song = (await _ok(client, "/rest/getSong", id=song_id(row["id"])))["song"]
    assert song["playCount"] == 0  # Child always carries it


# --- absent-never-fabricated (D5) + fact-6 type/mediaType pairing ------------------


async def test_no_fabricated_columns_and_media_type_pairing(client):
    row = await _rich_track(client)
    await _rate(client, row["id"], 80)
    payloads = [
        (await _ok(client, "/rest/getArtists"))["artists"],
        (await _ok(client, "/rest/getArtist", id=RICH_ARTIST_ID))["artist"],
        (await _ok(client, "/rest/getAlbum", id=RICH_ALBUM_ID))["album"],
        (await _ok(client, "/rest/getSong", id=song_id(row["id"])))["song"],
        (await _ok(client, "/rest/getGenres"))["genres"],
        (await _ok(client, "/rest/getSongsByGenre", genre="rock"))["songsByGenre"],
        (await _ok(client, "/rest/getRandomSongs", size=5))["randomSongs"],
        (await _ok(client, "/rest/getMusicFolders", musicFolderId=3))["musicFolders"],
    ]
    for payload in payloads:
        for node in _walk(payload):
            assert not FORBIDDEN_KEYS & set(node), sorted(FORBIDDEN_KEYS & set(node))
            if "mediaType" in node:
                assert node["type"] == "music"  # no mediaType without type
            if "type" in node and "isDir" in node:  # a Child
                assert node["mediaType"] == "song"


# --- getArtists: index letters, (name, id) order, ignoredArticles ------------------


async def _seed_index_fixture(client):
    await _track(client, "local", "n1", "Nothing Named")  # NULL artist -> "" -> "#"
    await _track(client, "local", "d1", "Digit", artist="404")  # non-alpha -> "#"
    await _track(client, "local", "a1", "Alpha", artist="Alpha Acts", album="AA")
    await _track(client, "local", "b1", "Beta", artist="beta sound", album="BB")
    await _track(client, "local", "x1", "Dup One", artist="Dup", album="D1", mb_artist_id="mbX")
    await _track(client, "local", "x2", "Dup Two", artist="Dup", album="D2", mb_artist_id="mbY")


async def test_get_artists_indexes_letters_order_and_ignored_articles(client):
    await _seed_index_fixture(client)
    body = await _ok(client, "/rest/getArtists")
    artists = body["artists"]
    assert artists["ignoredArticles"] == "The An A A "
    # Letters sort alphabetically ("#" first); the within-letter member
    # order stays (name, id) byte order (the dupes assertion below).
    assert [i["name"] for i in artists["index"]] == ["#", "A", "B", "D"]
    hashes = [a["name"] for a in artists["index"][0]["artist"]]
    assert hashes == ["", "404"]  # NULL name sorts as "", before digits; both under "#"
    assert [a["name"] for a in artists["index"][1]["artist"]] == ["Alpha Acts"]
    dupes = artists["index"][3]["artist"]  # (name, id) tiebreak by id string
    assert [a["id"] for a in dupes] == ["ar-mb-mbX", "ar-mb-mbY"]
    assert [a["name"] for a in artists["index"][2]["artist"]] == ["beta sound"]  # letter is "B"


async def test_index_letters_sorted_across_letters(client):
    # One fixture, both index endpoints: the (name, id) artist sort lands
    # B, C, A (byte order puts "Bee"/"Cee" before "aardvark") and the album
    # (name, id) sort lands B, A, C — neither first-appearance order is
    # alphabetical, so the sorted letter sequence has teeth.
    await _track(client, "local", "c1", "Cee Track", artist="Cee", album="Z")
    await _track(client, "local", "a1", "Aardvark Track", artist="aardvark", album="Y")
    await _track(client, "local", "b1", "Bee Track", artist="Bee", album="X")
    artists = (await _ok(client, "/rest/getArtists"))["artists"]
    assert [i["name"] for i in artists["index"]] == ["A", "B", "C"]
    assert [a["name"] for i in artists["index"] for a in i["artist"]] == ["aardvark", "Bee", "Cee"]
    indexes = (await _ok(client, "/rest/getIndexes"))["indexes"]
    assert [i["name"] for i in indexes["index"]] == ["A", "B", "C"]
    # Album X's artist is "Bee" (letter B), Y's is "aardvark" (A), Z's "Cee" (C).
    assert [e["name"] for i in indexes["index"] for e in i["artist"]] == ["Y", "X", "Z"]


async def test_indexes_and_artists_share_index_letter_rule(client):
    # U2 spec (b), adjudicated 2026-11-04 (carried-items pass): the two
    # index endpoints share ONE keying rule -- _index_letter -- applied to
    # each endpoint's own source string (artist-group name / album's
    # first-seen stored artist). This pins the rule per entry, not just
    # the sorted letters, so an edit that makes either side diverge fails
    # here. The drift arm (album "Shared": two tracks merged via a shared
    # mb_album_id, stored artist = first-seen "Bee", member artist
    # "aardvark" never forming an artist group) shows cross-endpoint
    # letter identity is NOT the invariant -- per-entry rule identity is.
    await _track(
        client, "local", "s1", "Shared One", artist="Bee", album="Shared", mb_album_id="mb-drift"
    )
    await _track(
        client,
        "local",
        "s2",
        "Shared Two",
        artist="aardvark",
        album="Shared",
        mb_album_id="mb-drift",
    )
    await _track(client, "local", "s3", "Digits", artist="404 Club", album="Digits LP")
    await _track(client, "local", "s4", "Nothing", artist="", album="Empty LP")
    artists = (await _ok(client, "/rest/getArtists"))["artists"]["index"]
    for bucket in artists:
        for entry in bucket["artist"]:
            assert bucket["name"] == catalog_api._index_letter(entry["name"]), entry
    indexes = (await _ok(client, "/rest/getIndexes"))["indexes"]["index"]
    for bucket in indexes:
        for entry in bucket["artist"]:
            assert bucket["name"] == catalog_api._index_letter(entry["artist"]), entry
    assert [i["name"] for i in artists] == ["#", "B"]  # "#" sorts first (byte order)
    assert [e["name"] for i in artists for e in i["artist"]] == ["", "404 Club", "Bee"]
    assert [i["name"] for i in indexes] == ["#", "B"]
    shared = [e for i in indexes for e in i["artist"] if e["name"] == "Shared"]
    assert len(shared) == 1 and shared[0]["artist"] == "Bee"  # first-seen member
    # The dead-end case, pinned as accepted behavior: "aardvark" is a
    # track artist but forms no artist group, so it has no getArtists
    # bucket -- getIndexes' B is not required to mirror getArtists' keys.
    assert "aardvark" not in [e["name"] for i in artists for e in i["artist"]]


async def test_child_and_album_durations_cast_floats_to_int(client):
    # (c) adjudicated 2026-11-04 (carried-items pass): MA media_duration
    # floats are stored verbatim (trigger-(a)) but the protocol types
    # duration as int seconds -- ONE cast in _child (every Child surface,
    # incl. playlist entries) and the _album aggregate, int() truncation
    # like _playlist's. Pins value AND type: 10.5 -> 10, not 11 (not the
    # ratings half-up convention) and never 10.5 on the wire.
    half = await _track(client, "local", "fd1", "Half", artist="FD", album="Floats", duration=10.5)
    nine = await _track(client, "local", "fd2", "Nine", artist="FD", album="Floats", duration=201.9)
    assert (half["duration"], nine["duration"]) == (10.5, 201.9)  # DB stays faithful
    song = (await _ok(client, "/rest/getSong", id=song_id(half["id"])))["song"]
    assert song["duration"] == 10 and isinstance(song["duration"], int)
    # nine is the distinguishing member: round(201.9)=202 != int(201.9)=201,
    # so this arm (not 10.5, where both agree) pins truncation (review R2).
    nine_song = (await _ok(client, "/rest/getSong", id=song_id(nine["id"])))["song"]
    assert nine_song["duration"] == 201
    album = (await _ok(client, "/rest/getAlbum", id=album_id("Floats", "FD", None)))["album"]
    assert album["duration"] == 212 and isinstance(album["duration"], int)  # int(212.4)


async def test_get_song_and_int_params_bound_oversized_digits(client):
    # Carried (d), 2026-11-04: getSong id="tr-"+"9"*400 answered 500
    # (ValueError past int()'s ~4300-digit cap) and oversized-but-able
    # OverflowError'd the bind; digit params (size/offset/count) had the
    # same two cliffs. Shared-parser bound: id -> 70, param -> 10.
    for bad_id in ("tr-" + "9" * 400, "tr-9223372036854775808"):
        await _fail(client, "/rest/getSong", 70, id=bad_id)
    for bad in ("9" * 400, "9223372036854775808"):
        with pytest.raises(catalog_api.SubsonicError) as excinfo:
            catalog_api._int_param(bad, "size")
        assert excinfo.value.code == 10
        await _fail(client, "/rest/getAlbumList2", 10, type="newest", size=bad)
    assert catalog_api._int_param("9223372036854775807", "size") == 2**63 - 1


async def test_get_artists_ignores_music_folder_id(client):
    await _seed_index_fixture(client)
    plain = (await _ok(client, "/rest/getArtists"))["artists"]
    with_folder = (await _ok(client, "/rest/getArtists", musicFolderId=99))["artists"]
    assert with_folder == plain


# --- getAlbum: song order by tracks.id, aggregates --------------------------------


async def test_get_album_children_ordered_by_tracks_id(client):
    first = await _track(client, "local", "o1", "One", album="Order", artist="O")
    second = await _track(client, "local", "o2", "Two", album="Order", artist="O", duration=100)
    third = await _track(client, "local", "o3", "Three", album="Order", artist="O", duration=50)
    # Scramble date_added so "ordered by id" is not "ordered by date".
    await _set(client, first["id"], date_added="2026-03-01T00:00:00.000000Z")
    await _set(client, second["id"], date_added="2026-01-01T00:00:00.000000Z")
    await _set(client, third["id"], date_added="2026-02-01T00:00:00.000000Z")
    album = (await _ok(client, "/rest/getAlbum", id=album_id("Order", "O")))["album"]
    assert [s["id"] for s in album["song"]] == [
        song_id(first["id"]),
        song_id(second["id"]),
        song_id(third["id"]),
    ]
    assert album["duration"] == 150  # NULL member contributes 0
    assert album["created"] == "2026-01-01T00:00:00.000000Z"  # MIN date_added
    assert all("position" not in s for s in album["song"])


# --- unknown ids: 70, missing params: 10 -------------------------------------------


async def test_get_song_unknown_and_foreign_shapes_70(client):
    row = await _rich_track(client)
    ok_song = await _ok(client, "/rest/getSong", id=song_id(row["id"]))
    assert ok_song["song"]["id"] == song_id(row["id"])  # control: the route works
    await _fail(client, "/rest/getSong", 70, id="tr-999999")
    await _fail(client, "/rest/getSong", 70, id=RICH_ALBUM_ID)  # foreign al- shape
    await _fail(client, "/rest/getSong", 70, id=RICH_ARTIST_ID)  # foreign ar- shape


async def test_get_artist_and_album_unknown_id_70(client):
    await _rich_track(client)
    await _fail(client, "/rest/getArtist", 70, id="ar-nope")
    await _fail(client, "/rest/getArtist", 70, id=song_id(1))  # foreign tr- shape
    await _fail(client, "/rest/getAlbum", 70, id="al-nope")


async def test_missing_id_param_10(client):
    await _rich_track(client)
    await _fail(client, "/rest/getArtist", 10, id=None)
    await _fail(client, "/rest/getAlbum", 10, id=None)
    await _fail(client, "/rest/getSong", 10, id=None)


async def test_unauthenticated_catalog_routes_40(client):
    """U1 regression: the handler's own gate answers 40 (u present, no
    credential) on a data route and on getMusicFolders."""
    await _fail(client, "/rest/getArtists", 40, p=None)
    await _fail(client, "/rest/getMusicFolders", 40, p=None)


@pytest.mark.parametrize(
    "method",
    ["getArtist", "getAlbum", "getSong", "getGenres", "getSongsByGenre", "getRandomSongs"],
)
async def test_remaining_id3_routes_unauthenticated_40(client, method):
    """A2/D3: every remaining catalog handler gates on its own authenticate
    — valid u/v/c with NO credential is a 40 before any other failure. The
    requests carry valid id/genre params, so 40 (not 70/10) is the only
    thing a passing gate could not produce; _fail's seeded credential and
    ok-ping control give the two-claim (the route itself works)."""
    row = await _rich_track(client)
    extra = {
        "getArtist": {"id": RICH_ARTIST_ID},
        "getAlbum": {"id": RICH_ALBUM_ID},
        "getSong": {"id": song_id(row["id"])},
        "getSongsByGenre": {"genre": "rock"},
    }
    await _fail(client, f"/rest/{method}", 40, p=None, **extra.get(method, {}))


async def test_get_music_folders_exact(client):
    body = await _ok(client, "/rest/getMusicFolders", musicFolderId=7)
    assert body["musicFolders"] == {"musicFolder": [{"id": 1, "name": "Sonduit"}]}


# --- genres: never fabricated --------------------------------------------------------


async def test_get_genres_is_empty(client):
    await _rich_track(client)
    body = await _ok(client, "/rest/getGenres")
    assert body["genres"] == {"genre": []}


async def test_get_songs_by_genre_requires_genre_and_stays_empty(client):
    await _rich_track(client)
    await _fail(client, "/rest/getSongsByGenre", 10, genre=None)
    await _fail(client, "/rest/getSongsByGenre", 10, genre="")
    body = await _ok(client, "/rest/getSongsByGenre", genre="rock", count=5, offset=2)
    assert body["songsByGenre"] == {"song": []}


# --- getRandomSongs ------------------------------------------------------------------


async def _seed_pool(client, n, album="Pool", artist="P"):
    rows = []
    for index in range(n):
        rows.append(
            await _track(client, "local", f"p{index}", f"P{index}", album=album, artist=artist)
        )
    return rows


async def test_random_songs_default_size_ten(client):
    rows = await _seed_pool(client, 12)
    body = await _ok(client, "/rest/getRandomSongs")
    songs = body["randomSongs"]["song"]
    assert len(songs) == 10  # ORDER BY RANDOM: count pinned, membership only (ruling C10)
    ids = {s["id"] for s in songs}
    assert len(ids) == 10
    assert ids <= {song_id(r["id"]) for r in rows}
    assert all(s["mediaType"] == "song" and s["type"] == "music" for s in songs)


async def test_random_songs_size_zero_is_200_empty(client):
    await _seed_pool(client, 3)
    body = await _ok(client, "/rest/getRandomSongs", size=0)
    assert body["randomSongs"]["song"] == []


async def test_random_songs_size_clamped_to_available(client):
    rows = await _seed_pool(client, 3)
    body = await _ok(client, "/rest/getRandomSongs", size=9999)
    assert {s["id"] for s in body["randomSongs"]["song"]} == {song_id(r["id"]) for r in rows}


def test_parse_size_clamps_and_rejects():
    assert catalog_api._parse_size(None) == 10
    assert catalog_api._parse_size("0") == 0
    assert catalog_api._parse_size("500") == 500
    assert catalog_api._parse_size("501") == 500
    assert catalog_api._parse_size("9999") == 500
    for bad in ("abc", "-1", "3.5"):
        with pytest.raises(SubsonicError) as excinfo:
            catalog_api._parse_size(bad)
        assert excinfo.value.code == 10


async def test_random_songs_bad_size_10(client):
    await _seed_pool(client, 2)
    await _fail(client, "/rest/getRandomSongs", 10, size="abc")
    await _fail(client, "/rest/getRandomSongs", 10, size="-1")


async def test_random_songs_genre_or_year_refused_zero(client):
    """D5: genre/year data does not exist, so filtering is refused (0), not
    silently ignored."""
    await _seed_pool(client, 2)
    await _fail(client, "/rest/getRandomSongs", 0, genre="rock")
    await _fail(client, "/rest/getRandomSongs", 0, fromYear=1999)
    await _fail(client, "/rest/getRandomSongs", 0, toYear=2001)
    body = await _ok(client, "/rest/getRandomSongs", genre="")  # blank == not supplied
    assert len(body["randomSongs"]["song"]) == 2


# --- zero MA (NFR-1) + read-only tracks (invariant 2) -------------------------------


async def _assert_clean(client, mock, path, **auth):
    body = await _ok(client, path, **auth)
    assert body["status"] == "ok"
    assert mock.requests == [], path  # endpoint touched MA zero times
    return body


async def test_id3_routes_touch_no_ma_and_leave_tracks_untouched(ma_app):
    client, mock = ma_app
    row = await _rich_track(client)
    await _rate(client, row["id"], 80)
    before = await _dump(client)
    await _assert_clean(client, mock, "/rest/getMusicFolders")
    await _assert_clean(client, mock, "/rest/getArtists")
    await _assert_clean(client, mock, "/rest/getArtist", id=RICH_ARTIST_ID)
    await _assert_clean(client, mock, "/rest/getAlbum", id=RICH_ALBUM_ID)
    await _assert_clean(client, mock, "/rest/getSong", id=song_id(row["id"]))
    assert await _dump(client) == before  # byte-identical rows pre/post


async def test_list_and_random_routes_touch_no_ma_and_leave_tracks_untouched(ma_app):
    client, mock = ma_app
    rows = await _seed_pool(client, 4)
    await _rate(client, rows[0]["id"], 60)
    before = await _dump(client)
    await _assert_clean(client, mock, "/rest/getGenres")
    await _assert_clean(client, mock, "/rest/getSongsByGenre", genre="jazz")
    await _assert_clean(client, mock, "/rest/getRandomSongs", size=3)
    assert await _dump(client) == before


# --- Step 3: one-track album seeding for the order pins ----------------------------


async def _album_seed(client, item, album, artist, plays=None, added=None, mb_album_id=None):
    fields = {"mb_album_id": mb_album_id} if mb_album_id is not None else {}
    row = await _track(client, "local", item, f"T-{item}", album=album, artist=artist, **fields)
    stamps = {}
    if plays is not None:
        stamps["play_count"] = plays
    if added is not None:
        stamps["date_added"] = added
    if stamps:
        await _set(client, row["id"], **stamps)
    return row


# --- getIndexes ---------------------------------------------------------------------


async def test_get_indexes_letters_grouping_and_ignored_articles(client):
    await _seed_index_fixture(client)
    indexes = (await _ok(client, "/rest/getIndexes"))["indexes"]
    assert indexes["ignoredArticles"] == "The An A A "
    # Letter is the album group's stored artist's first char (non-alpha ->
    # "#"); letters are sorted alphabetically, entries within a letter keep
    # the global (name, id) order.
    assert [i["name"] for i in indexes["index"]] == ["#", "A", "B", "D"]
    hashes = indexes["index"][0]["artist"]
    assert [e["name"] for e in hashes] == ["", ""]  # NULL albums render ""
    assert [e["id"] for e in hashes] == sorted([album_id("", ""), album_id("", "404")])
    assert [e["name"] for e in indexes["index"][1]["artist"]] == ["AA"]
    assert [e["name"] for e in indexes["index"][2]["artist"]] == ["BB"]
    assert [e["name"] for e in indexes["index"][3]["artist"]] == ["D1", "D2"]


async def test_get_indexes_entries_within_letter_sorted_by_name_then_id(client):
    # Both albums land under "#": non-alpha artists, NULL album names tie
    # at "" — so the within-letter order is decided by id ASC, and the
    # seed order deliberately contradicts it.
    await _track(client, "local", "h1", "One", artist="1")
    await _track(client, "local", "h2", "Two", artist="11")
    indexes = (await _ok(client, "/rest/getIndexes"))["indexes"]
    assert [i["name"] for i in indexes["index"]] == ["#"]
    assert [e["id"] for e in indexes["index"][0]["artist"]] == [
        album_id("", "11"),  # seeded second; id ASC puts it first
        album_id("", "1"),
    ]
    assert album_id("", "1") > album_id("", "11")  # tie has teeth


async def test_get_indexes_entry_is_the_album_id3_builder(client):
    row = await _rich_track(client)
    await _rate(client, row["id"], 100)
    indexes = (await _ok(client, "/rest/getIndexes"))["indexes"]
    # Letter is the ARTIST's first letter: "Greatest" by "Echo" lands under
    # "E", never "G" (the file-tree spirit keys albums by album-artist).
    assert [i["name"] for i in indexes["index"]] == ["E"]
    entry = next(e for i in indexes["index"] for e in i["artist"] if e["id"] == RICH_ALBUM_ID)
    assert set(entry) == ALBUM_RICH_KEYS
    album = (await _ok(client, "/rest/getAlbum", id=RICH_ALBUM_ID))["album"]
    assert entry == {k: v for k, v in album.items() if k != "song"}  # same builder, same values


async def test_get_indexes_last_updated_epoch_millis(client):
    await _rich_track(client)  # date_added 2026-02-01
    row = await _track(client, "local", "later", "Later", album="Later Album")
    await _set(client, row["id"], date_added="2026-04-15T12:30:00.000000Z")
    indexes = (await _ok(client, "/rest/getIndexes"))["indexes"]
    expected = int(datetime(2026, 4, 15, 12, 30, tzinfo=UTC).timestamp() * 1000)
    assert indexes["lastUpdated"] == expected
    assert isinstance(indexes["lastUpdated"], int)  # MAX date_added, invariant 16 parse


async def test_get_indexes_empty_db_last_updated_zero(client):
    indexes = (await _ok(client, "/rest/getIndexes"))["indexes"]
    assert indexes["lastUpdated"] == 0
    assert indexes["index"] == []


# --- getMusicDirectory ----------------------------------------------------------------


async def test_get_music_directory_album_exact_keys(client):
    await _rich_track(client)
    directory = (await _ok(client, "/rest/getMusicDirectory", id=RICH_ALBUM_ID))["directory"]
    assert set(directory) == {"id", "name", "parent", "child"}  # exactly the frozen four
    assert directory["id"] == RICH_ALBUM_ID
    assert directory["name"] == "Greatest"
    assert directory["parent"] == RICH_ARTIST_ID


async def test_get_music_directory_artist_variant_children(client):
    for item, name in (("m1", "B"), ("m2", "A"), ("m3", "A2")):  # seed order != (name, id)
        await _album_seed(client, item, name, "Many")
    directory = (await _ok(client, "/rest/getMusicDirectory", id=artist_id("Many")))["directory"]
    assert set(directory) == {"id", "name", "child"}
    assert directory["id"] == artist_id("Many")
    assert directory["name"] == "Many"
    assert [c["name"] for c in directory["child"]] == ["A", "A2", "B"]
    for child in directory["child"]:
        assert set(child) == {"id", "name", "isDir", "albumCount"}
        assert child["isDir"] is True
        assert child["albumCount"] == 1


async def test_get_music_directory_unknown_and_malformed_70(client):
    await _rich_track(client)
    await _fail(client, "/rest/getMusicDirectory", 70, id="al-nope")
    await _fail(client, "/rest/getMusicDirectory", 70, id="ar-nope")
    await _fail(client, "/rest/getMusicDirectory", 70, id=song_id(1))
    await _fail(client, "/rest/getMusicDirectory", 70, id=f"ca-{RICH_ALBUM_ID}")
    await _fail(client, "/rest/getMusicDirectory", 70, id="garbage")
    await _fail(client, "/rest/getMusicDirectory", 10, id=None)


# --- cross-family agreement (completion criterion 6) ----------------------------------


async def test_cross_family_indexes_to_directory_to_album_agree(client):
    rich = await _rich_track(client)
    second = await _track(
        client,
        "spotify",
        "rich-2",
        "Rich Song 2",
        artist="Echo",
        album="Greatest",
        mb_album_id=RICH_MB_ALBUM,
        mb_artist_id=RICH_MB_ARTIST,
    )
    await _rate(client, rich["id"], 100)
    indexes = (await _ok(client, "/rest/getIndexes"))["indexes"]
    entries = [e for i in indexes["index"] for e in i["artist"]]
    # The getIndexes album id feeds getMusicDirectory and getAlbum alike.
    assert [e["id"] for e in entries] == [RICH_ALBUM_ID]
    directory = (await _ok(client, "/rest/getMusicDirectory", id=RICH_ALBUM_ID))["directory"]
    album = (await _ok(client, "/rest/getAlbum", id=RICH_ALBUM_ID))["album"]
    assert directory["child"] == album["song"]  # Children byte-for-byte equal
    assert [c["id"] for c in directory["child"]] == [song_id(rich["id"]), song_id(second["id"])]


# --- album lists: the six supported orders (fact 8), ties pinned by id ---------------


def _list_albums(body, envelope_key):
    return body[envelope_key]["album"]


async def test_album_list2_alphabetical_by_name_id_tiebreak(client):
    await _album_seed(client, "b1", "Zeta", "Zany")
    await _album_seed(client, "a1", "Alpha", "Any")
    await _album_seed(client, "s1", "Same", "Aardvark")  # seeded first; id sorts LAST
    await _album_seed(client, "s2", "Same", "Zebra")
    await _album_seed(client, "c1", "beta", "Bee")
    body = await _ok(client, "/rest/getAlbumList2", type="alphabeticalByName")
    expected = sorted(
        [
            ("Alpha", album_id("Alpha", "Any")),
            ("Same", album_id("Same", "Aardvark")),
            ("Same", album_id("Same", "Zebra")),
            ("Zeta", album_id("Zeta", "Zany")),
            ("beta", album_id("beta", "Bee")),
        ]
    )
    assert [(a["name"], a["id"]) for a in _list_albums(body, "albumList2")] == expected
    assert album_id("Same", "Aardvark") > album_id("Same", "Zebra")  # tie has teeth


async def test_album_list2_alphabetical_by_artist_name_then_id(client):
    await _album_seed(client, "y1", "Y", "Adam")
    await _album_seed(client, "w1", "W", "Adam")  # same artist: name ASC beats seed order
    await _album_seed(client, "t1", "Twin", "Adam", mb_album_id="mbT2")  # id sorts LAST
    await _album_seed(client, "t2", "Twin", "Adam", mb_album_id="mbT1")
    await _album_seed(client, "v1", "V", "adam2")
    await _album_seed(client, "x1", "X", "Zoe")
    body = await _ok(client, "/rest/getAlbumList2", type="alphabeticalByArtist")
    expected = sorted(
        [
            ("Adam", "W", album_id("W", "Adam")),
            ("Adam", "Y", album_id("Y", "Adam")),
            ("Adam", "Twin", album_id("Twin", "Adam", "mbT2")),
            ("Adam", "Twin", album_id("Twin", "Adam", "mbT1")),
            ("adam2", "V", album_id("V", "adam2")),
            ("Zoe", "X", album_id("X", "Zoe")),
        ]
    )
    actual = [(a["artist"], a["name"], a["id"]) for a in _list_albums(body, "albumList2")]
    assert actual == expected
    twin = album_id("Twin", "Adam", "mbT1")  # tie has teeth (id ASC != seed order)
    assert twin < album_id("Twin", "Adam", "mbT2")


async def test_album_list2_newest_created_desc_id_desc(client):
    await _album_seed(client, "n2", "N2", "New", added="2026-02-01T00:00:00.000000Z")
    await _album_seed(client, "n3", "N3", "New", added="2026-02-01T00:00:00.000000Z")
    await _album_seed(client, "n4", "N4", "New", added="2026-03-01T00:00:00.000000Z")
    await _album_seed(client, "n1", "N1", "New", added="2026-01-01T00:00:00.000000Z")
    body = await _ok(client, "/rest/getAlbumList2", type="newest")
    assert [a["id"] for a in _list_albums(body, "albumList2")] == [
        album_id("N4", "New"),
        album_id("N3", "New"),  # created tie broken by id DESC (N3 seeded second)
        album_id("N2", "New"),
        album_id("N1", "New"),
    ]
    assert album_id("N2", "New") < album_id("N3", "New")  # tie has teeth (DESC != seed)


async def test_album_list2_frequent_sum_desc_id_asc(client):
    await _album_seed(client, "f2", "F2", "Freq", plays=7)
    await _album_seed(client, "f3", "F3", "Freq", plays=7)  # id sorts FIRST of the tie
    await _album_seed(client, "f1a", "F1", "Freq", plays=3)
    await _album_seed(client, "f1b", "F1", "Freq", plays=2)  # SUM over members == 5
    await _album_seed(client, "f4", "F4", "Freq")  # never played (SUM 0)
    body = await _ok(client, "/rest/getAlbumList2", type="frequent")
    albums = _list_albums(body, "albumList2")
    assert [a["id"] for a in albums] == [
        album_id("F3", "Freq"),
        album_id("F2", "Freq"),
        album_id("F1", "Freq"),
        album_id("F4", "Freq"),
    ]
    assert albums[2]["songCount"] == 2  # the SUM was over both members
    assert album_id("F2", "Freq") > album_id("F3", "Freq")  # tie has teeth


async def test_album_list2_highest_avg_desc_unrated_last(client):
    b1 = await _album_seed(client, "h3b1", "HThree2", "High")  # seeded first; id sorts LAST
    b2 = await _album_seed(client, "h3b2", "HThree2", "High")
    t1 = await _album_seed(client, "h3a", "HThree1", "High")
    f = await _album_seed(client, "h5", "HFive", "High")
    o = await _album_seed(client, "h1", "HOne", "High")
    await _album_seed(client, "hn", "HNone", "High")
    await _rate(client, f["id"], 100)  # -> 5
    await _rate(client, t1["id"], 60)  # -> 3
    await _rate(client, b1["id"], 40)  # member stars (2, 3) -> half-up mean 2.5 -> 3
    await _rate(client, b2["id"], 60)
    await _rate(client, o["id"], 20)  # -> 1 (clamped floor; 50/90 are the bankers pins)
    body = await _ok(client, "/rest/getAlbumList2", type="highest")
    albums = _list_albums(body, "albumList2")
    assert [a["id"] for a in albums] == [
        album_id("HFive", "High"),
        album_id("HThree1", "High"),  # tied at 3 with HThree2: id ASC (seeded after it)
        album_id("HThree2", "High"),
        album_id("HOne", "High"),
        album_id("HNone", "High"),  # unrated last
    ]
    assert [a.get("userRating") for a in albums] == [5, 3, 3, 1, None]  # order == listed value
    assert album_id("HThree1", "High") < album_id("HThree2", "High")  # tie has teeth


async def test_album_list2_random_membership_and_count(client):
    for index in range(1, 13):
        await _album_seed(client, f"r{index}", f"R{index}", "Rand")
    all_ids = {album_id(f"R{index}", "Rand") for index in range(1, 13)}
    body = await _ok(client, "/rest/getAlbumList2", type="random", size=5)
    ids = [a["id"] for a in _list_albums(body, "albumList2")]
    assert len(ids) == 5 and set(ids) <= all_ids  # ORDER BY RANDOM(): count + membership only
    body = await _ok(client, "/rest/getAlbumList2", type="random")
    assert len({a["id"] for a in _list_albums(body, "albumList2")}) == 10  # default size


# --- album lists: envelopes, entry key set, size/offset -------------------------------


async def test_album_list_child_shaped_entry_exact_keys(client):
    row = await _rich_track(client)
    await _rate(client, row["id"], 100)
    body = await _ok(client, "/rest/getAlbumList", type="alphabeticalByName")
    entry = _list_albums(body, "albumList")[0]
    assert set(entry) == ALBUM_RICH_KEYS | {"isDir", "title"}
    assert "album" not in entry and "path" not in entry  # the frozen absence pair
    assert entry["isDir"] is True
    assert entry["title"] == entry["name"] == "Greatest"
    for node in _walk(body["albumList"]):
        assert not FORBIDDEN_KEYS & set(node)


@pytest.mark.parametrize("path", ["/rest/getAlbumList", "/rest/getAlbumList2"])
async def test_album_list_unsupported_types_zero_missing_type_10(client, path):
    await _rich_track(client)
    for bad in ("starred", "recent", "byYear", "byGenre", "quantic-fusion"):
        await _fail(client, path, 0, type=bad)
    await _fail(client, path, 10, type=None)
    await _fail(client, path, 10, type="")


async def test_album_lists_size_default_zero_clamp_and_offset(client):
    for index in range(12):
        await _album_seed(client, f"a{index}", f"AL{index:02d}", "Padded")
    ordered = [album_id(f"AL{index:02d}", "Padded") for index in range(12)]
    body = await _ok(client, "/rest/getAlbumList2", type="alphabeticalByName")
    assert [a["id"] for a in _list_albums(body, "albumList2")] == ordered[:10]  # size absent -> 10
    legacy = await _ok(client, "/rest/getAlbumList", type="alphabeticalByName")
    assert len(_list_albums(legacy, "albumList")) == 10
    body = await _ok(client, "/rest/getAlbumList2", type="alphabeticalByName", size=0)
    assert _list_albums(body, "albumList2") == []  # HTTP 200 empty (pinned by _ok)
    body = await _ok(client, "/rest/getAlbumList2", type="alphabeticalByName", size=9999)
    assert [a["id"] for a in _list_albums(body, "albumList2")] == ordered  # clamped, all 12
    body = await _ok(client, "/rest/getAlbumList2", type="alphabeticalByName", size=1, offset=1)
    assert [a["id"] for a in _list_albums(body, "albumList2")] == [ordered[1]]  # second album
    body = await _ok(client, "/rest/getAlbumList2", type="alphabeticalByName", size=5, offset=99)
    assert _list_albums(body, "albumList2") == []
    await _fail(client, "/rest/getAlbumList2", 10, type="alphabeticalByName", size="abc")
    await _fail(client, "/rest/getAlbumList2", 10, type="alphabeticalByName", size="-1")
    await _fail(client, "/rest/getAlbumList2", 10, type="alphabeticalByName", size="")
    await _fail(client, "/rest/getAlbumList", 10, type="alphabeticalByName", offset="-1")
    await _fail(client, "/rest/getAlbumList", 10, type="alphabeticalByName", offset="x")
    await _fail(client, "/rest/getAlbumList", 10, type="alphabeticalByName", offset="")


# Protocol says malformed numeric -> 10; bare int() acceptance of Arabic-Indic
# digits, underscores, padding, and signs is Python-specific leniency and must
# not leak (review round 3).
@pytest.mark.parametrize("param", ["size", "offset"])
@pytest.mark.parametrize("value", ["١٢٣", "1_0", " 5 ", "+5"])
async def test_size_offset_reject_python_numeric_spellings(client, param, value):
    for index in range(3):
        await _album_seed(client, f"a{index}", f"AL{index:02d}", "Padded")
    control = await _ok(client, "/rest/getAlbumList2", type="alphabeticalByName", size=1)
    assert len(_list_albums(control, "albumList2")) == 1  # ok control: valid numeric 200s
    await _fail(client, "/rest/getAlbumList2", 10, type="alphabeticalByName", **{param: value})


# --- Step 3 gates: 40 without a credential, zero MA, tracks untouched -----------------


async def test_unauthenticated_step3_routes_40(client):
    for method in ("getIndexes", "getMusicDirectory", "getAlbumList", "getAlbumList2"):
        await _fail(client, f"/rest/{method}", 40, p=None)
    # Wrong password (not just absent) is a 40 too — _fail's ok-ping control
    # proves the credential row exists and the right password still passes.
    await _fail(client, "/rest/getIndexes", 40, p="wrong-password")
    await _fail(client, "/rest/getAlbumList2", 40, p="wrong-password")


async def test_step3_routes_touch_no_ma_and_leave_tracks_untouched(ma_app):
    client, mock = ma_app
    rows = await _seed_pool(client, 4)
    await _rate(client, rows[0]["id"], 60)
    before = await _dump(client)
    await _assert_clean(client, mock, "/rest/getIndexes")
    await _assert_clean(client, mock, "/rest/getMusicDirectory", id=album_id("Pool", "P"))
    await _assert_clean(client, mock, "/rest/getMusicDirectory", id=artist_id("P"))
    await _assert_clean(client, mock, "/rest/getAlbumList2", type="highest")
    await _assert_clean(client, mock, "/rest/getAlbumList", type="random", size=1)
    assert await _dump(client) == before  # byte-identical rows pre/post
