"""ID3 catalog routes (unit-02-rest-catalog Step 2).

Pins the frozen catalog contract over HTTP: the fact-6 required keys on
every payload shape, the absent-never-fabricated rule (D5), the owner-join
rating ruling (user_ratings only, half-up stars), getArtists' (name, id)
index order, and the code-10/70 failure envelopes. Zero MA calls (NFR-1)
and byte-identical ``tracks`` (invariant 2) are asserted per endpoint
group with a dedicated MockMA-injected app.
"""

import pytest
from fastapi.testclient import TestClient

from app.db.repositories import get_or_insert_track
from app.db.subsonic_credentials import upsert_bootstrap
from app.main import create_app
from app.subsonic import catalog_api
from app.subsonic.envelope import SubsonicError
from app.subsonic.ids import album_id, cover_album_id, cover_song_id, song_id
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
    """rating 0-100 -> max(1, min(5, int(r/20 + 0.5))): 20 -> 1 and 60 -> 3
    are the banker's-rounding discriminators (round(1.5)/round(3.5) = 2/4)."""
    for index, (rating, stars) in enumerate(
        [(10, 1), (20, 1), (40, 2), (60, 3), (80, 4), (100, 5)]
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
    # (name, id) is byte order: every uppercase-initial name precedes every
    # lowercase one ("Dup" < "beta sound"), so the D index precedes B.
    assert [i["name"] for i in artists["index"]] == ["#", "A", "D", "B"]
    hashes = [a["name"] for a in artists["index"][0]["artist"]]
    assert hashes == ["", "404"]  # NULL name sorts as "", before digits; both under "#"
    assert [a["name"] for a in artists["index"][1]["artist"]] == ["Alpha Acts"]
    dupes = artists["index"][2]["artist"]  # (name, id) tiebreak by id string
    assert [a["id"] for a in dupes] == ["ar-mb-mbX", "ar-mb-mbY"]
    assert [a["name"] for a in artists["index"][3]["artist"]] == ["beta sound"]  # letter is "B"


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
