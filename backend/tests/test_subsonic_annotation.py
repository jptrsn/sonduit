"""Search family routes (unit-03-rest-annotation Step 1).

Pins the frozen search contract over HTTP (fact 8, D6): the single LIKE
hit-set partitioned into artist/album/song lists that page with their own
count/offset (defaults 20/0, U2's ``_int_param`` strictness), the
LIKE-escape regression (``%``/``_`` in the query match LITERALLY — the
probes have teeth because an unescaped wildcard would match every row),
SQLite's ASCII case-insensitive LIKE (the ``list_tracks`` mirror), the
never-omitted empty keys, the deprecated ``search`` column routing and
song-list-only shape (incl. the pinned no-params choice), the
search2==search3 thin alias byte-for-byte, the U2-frozen key sets on
every partition entry, the handler-owned 40 gate, zero MA calls
(NFR-1), and ``tracks`` byte-identical pre/post (invariant 2).

Seeding/auth/ma_app idioms are the test_subsonic_catalog.py ones.
"""

import json

import pytest
from fastapi.testclient import TestClient

from app.db.repositories import get_or_insert_track
from app.db.subsonic_credentials import upsert_bootstrap
from app.main import create_app
from app.subsonic.ids import song_id
from tests.ma_fixtures import MockMA

USERNAME = "alice"
PASSWORD = "sesame"
KEY_A = "a" * 40
USER_ID = "default"

# U2-frozen key sets (mirrored from test_subsonic_catalog.py: the searches
# are the SAME builders, so the same pins apply).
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

RICH_MB_ALBUM = "mbAl1"
RICH_MB_ARTIST = "mbAr1"
RICH_MB_TRACK = "mbt-1"
RICH_ALBUM_ID = f"al-mb-{RICH_MB_ALBUM}"
RICH_ARTIST_ID = f"ar-mb-{RICH_MB_ARTIST}"

# The strict-spellings matrix is U2's (test_subsonic_catalog's size/offset
# precedent): bare int() acceptance of these is Python-specific leniency.
BAD_NUMBERS = ["abc", "-1", "١٢٣", "1_0", " 5 ", "+5", "3.5"]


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
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(node=value)


@pytest.fixture()
def ma_app(tmp_path):
    """App on its own MockMA: the startup provider-scope reconcile's leading
    ``providers`` calls (test_ma_api precedent) are cleared after lifespan
    start — same as test_subsonic_catalog's fixture."""
    mock = MockMA()
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app) as test_client:
        mock.requests.clear()
        yield test_client, mock


async def _dump(client):
    return await client.app.state.db.query("SELECT * FROM tracks ORDER BY id")


async def _assert_clean(client, mock, path, **auth):
    body = await _ok(client, path, **auth)
    assert body["status"] == "ok"
    assert mock.requests == [], path  # endpoint touched MA zero times (NFR-1)
    return body


async def _songs_for(client, **params):
    body = await _ok(client, "/rest/search", **params)
    return [s["id"] for s in body["searchResult"]["song"]]


# --- criterion fixture: two artists, two albums, three songs, one "%" title --------


async def _seed_criterion(client):
    pct = await _track(client, "local", "pct", "50%", artist="Ann", album="Alpha")
    ana = await _track(client, "local", "ana", "Analog", artist="Ann", album="Alpha")
    und = await _track(client, "local", "und", "A_B", artist="Bo", album="Beta")
    return pct, ana, und


async def test_search3_criterion_fixture_returns_three_partitions(client):
    pct, _, _ = await _seed_criterion(client)
    # '%' is a LIKE wildcard if the escape is ever dropped: %%% matches
    # every row, so "only the 50% row" gives the ESCAPE '\' clause teeth.
    result = (await _ok(client, "/rest/search3", query="%"))["searchResult3"]
    assert list(result) == ["artist", "album", "song"]
    assert [s["id"] for s in result["song"]] == [song_id(pct["id"])]
    assert [a["name"] for a in result["album"]] == ["Alpha"]
    assert [ar["name"] for ar in result["artist"]] == ["Ann"]
    result = (await _ok(client, "/rest/search2", query="50%"))["searchResult2"]
    assert [s["id"] for s in result["song"]] == [song_id(pct["id"])]


async def test_search3_underscore_matches_literally(client):
    _, _, und = await _seed_criterion(client)
    # '_' is a one-char wildcard if unescaped: %_% matches every seeded
    # title, so the single-row answer proves ESCAPE '\' covers '_' too.
    result = (await _ok(client, "/rest/search3", query="_"))["searchResult3"]
    assert [s["id"] for s in result["song"]] == [song_id(und["id"])]
    assert [a["name"] for a in result["album"]] == ["Beta"]
    assert [ar["name"] for ar in result["artist"]] == ["Bo"]
    result = (await _ok(client, "/rest/search3", query="A_B"))["searchResult3"]
    assert [s["id"] for s in result["song"]] == [song_id(und["id"])]


async def test_search3_like_is_case_insensitive_or_across_columns(client):
    """SQLite LIKE's ASCII-insensitivity (list_tracks' ILIKE reading) and
    the OR across title/artist/album: a query hitting only the ARTIST
    pulls that artist's rows into every partition."""
    pct, ana, _ = await _seed_criterion(client)
    result = (await _ok(client, "/rest/search3", query="analog"))["searchResult3"]
    assert [s["id"] for s in result["song"]] == [song_id(ana["id"])]
    result = (await _ok(client, "/rest/search3", query="ANN"))["searchResult3"]
    assert {s["id"] for s in result["song"]} == {song_id(pct["id"]), song_id(ana["id"])}
    assert [a["name"] for a in result["album"]] == ["Alpha"]
    assert [ar["name"] for ar in result["artist"]] == ["Ann"]


# --- partitions page independently --------------------------------------------------


async def _seed_solos(client):
    a = await _track(client, "local", "s1", "Solo Zed", artist="Xan", album="Zed")
    b = await _track(client, "local", "s2", "Solo Mid", artist="Xan", album="Mid")
    c = await _track(client, "local", "s3", "Solo Ard", artist="Aard", album="Ard")
    # Scramble date_added so the pinned tracks.id-ASC song order is not
    # accidentally a date order, and seed so first_seen order contradicts
    # the (name, id) presentation order for albums AND artists.
    await _set(client, a["id"], date_added="2026-03-01T00:00:00.000000Z")
    await _set(client, b["id"], date_added="2026-01-01T00:00:00.000000Z")
    await _set(client, c["id"], date_added="2026-02-01T00:00:00.000000Z")
    return a, b, c


async def test_search3_partitions_page_independently(client):
    a, b, c = await _seed_solos(client)
    result = (await _ok(client, "/rest/search3", query="Solo"))["searchResult3"]
    assert [s["id"] for s in result["song"]] == [
        song_id(a["id"]),
        song_id(b["id"]),
        song_id(c["id"]),
    ]
    assert [al["name"] for al in result["album"]] == ["Zed", "Mid", "Ard"]  # first_seen id order
    assert [ar["name"] for ar in result["artist"]] == ["Xan", "Aard"]  # ditto, not (name, id)
    result = (await _ok(client, "/rest/search3", query="Solo", songCount=1, songOffset=1))[
        "searchResult3"
    ]
    assert [s["id"] for s in result["song"]] == [song_id(b["id"])]  # second song only
    assert len(result["album"]) == 3 and len(result["artist"]) == 2  # partitions stay full
    result = (await _ok(client, "/rest/search3", query="Solo", albumCount=1))["searchResult3"]
    assert [al["name"] for al in result["album"]] == ["Zed"]
    assert len(result["song"]) == 3 and len(result["artist"]) == 2
    result = (await _ok(client, "/rest/search3", query="Solo", artistCount=1, artistOffset=1))[
        "searchResult3"
    ]
    assert [ar["name"] for ar in result["artist"]] == ["Aard"]
    assert len(result["song"]) == 3 and len(result["album"]) == 3


async def test_search3_partition_counts_default_20(client):
    for index in range(22):
        await _track(
            client,
            "local",
            f"g{index}",
            f"Group {index}",
            artist=f"Act {index}",
            album=f"Cut {index}",
        )
    result = (await _ok(client, "/rest/search3", query="Group"))["searchResult3"]
    assert len(result["song"]) == 20  # songCount/albumCount/artistCount default 20
    assert len(result["album"]) == 20
    assert len(result["artist"]) == 20
    result = (await _ok(client, "/rest/search3", query="Group", songCount=25))["searchResult3"]
    assert len(result["song"]) == 22


# --- empty results: never-omitted keys ----------------------------------------------


async def test_search_family_empty_result_keeps_all_three_keys(client):
    await _track(client, "local", "e1", "Present", artist="Here", album="Now")
    for path, key in (("/rest/search2", "searchResult2"), ("/rest/search3", "searchResult3")):
        result = (await _ok(client, path, query="zzz-no-match"))[key]
        assert list(result) == ["artist", "album", "song"]
        assert result == {"artist": [], "album": [], "song": []}
    result = (await _ok(client, "/rest/search", title="zzz-no-match"))["searchResult"]
    assert result == {"artist": [], "album": [], "song": []}


# --- required/malformed params: 10 ---------------------------------------------------


@pytest.mark.parametrize(
    "path,key",
    [("/rest/search2", "searchResult2"), ("/rest/search3", "searchResult3")],
)
async def test_search_query_required_10(client, path, key):
    row = await _track(client, "local", "q", "Queried", artist="Q", album="QA")
    control = await _ok(client, path, query="Queried")  # ok control: the route works
    assert [s["id"] for s in control[key]["song"]] == [song_id(row["id"])]
    await _fail(client, path, 10, query=None)
    await _fail(client, path, 10, query="")


@pytest.mark.parametrize(
    "param", ["artistCount", "artistOffset", "albumCount", "albumOffset", "songCount", "songOffset"]
)
@pytest.mark.parametrize("value", BAD_NUMBERS)
async def test_search3_partition_params_malformed_or_negative_10(client, param, value):
    await _track(client, "local", "m1", "Matched", artist="M", album="MA")
    control = await _ok(client, "/rest/search3", query="Matched")
    assert len(control["searchResult3"]["song"]) == 1  # ok control: the route serves the hit
    await _fail(client, "/rest/search3", 10, query="Matched", **{param: value})


@pytest.mark.parametrize("param", ["count", "offset"])
@pytest.mark.parametrize("value", BAD_NUMBERS)
async def test_search_count_offset_malformed_or_negative_10(client, param, value):
    await _track(client, "local", "m1", "Matched", artist="M", album="MA")
    control = await _ok(client, "/rest/search", title="Matched")
    assert len(control["searchResult"]["song"]) == 1  # ok control: the route serves the hit
    await _fail(client, "/rest/search", 10, title="Matched", **{param: value})


# --- deprecated search: column routing (with teeth) ---------------------------------


async def _seed_routing(client):
    mirror = await _track(
        client, "local", "mir", "Mirror", artist="Zebra Queen", album="Gallery of Glass"
    )
    other = await _track(client, "local", "oth", "Unrelated", artist="Other", album="Elsewhere")
    return mirror, other


async def test_search_column_routing_only_searches_specified_columns(client):
    mirror, _ = await _seed_routing(client)
    assert await _songs_for(client, title="Mirror") == [song_id(mirror["id"])]
    assert await _songs_for(client, artist="Zebra") == [song_id(mirror["id"])]
    assert await _songs_for(client, album="Glass") == [song_id(mirror["id"])]
    # teeth: a query matching only the artist's name is NOT found through
    # title (and the cross-column probes are all misses).
    assert await _songs_for(client, title="Zebra") == []
    assert await _songs_for(client, title="Gallery") == []
    assert await _songs_for(client, album="Mirror") == []
    assert await _songs_for(client, artist="Mirror") == []
    # any reaches all three columns.
    assert await _songs_for(client, any="Zebra") == [song_id(mirror["id"])]
    assert await _songs_for(client, any="Gallery") == [song_id(mirror["id"])]
    assert await _songs_for(client, any="Mirror") == [song_id(mirror["id"])]


async def test_search_specified_columns_or_ed_any_supersedes(client):
    mirror, other = await _seed_routing(client)
    # OR across the specified columns: a non-matching partner does not veto.
    assert await _songs_for(client, artist="Zebra", title="nope") == [song_id(mirror["id"])]
    assert await _songs_for(client, artist="nope", title="nope") == []
    # a non-blank `any` supersedes the column params (Unrelated NOT pulled in).
    assert await _songs_for(client, any="Zebra", title="Unrelated") == [song_id(mirror["id"])]
    # a blank value counts as unspecified: title= must not become match-all.
    assert await _songs_for(client, artist="Zebra", title="") == [song_id(mirror["id"])]


async def test_search_is_song_list_only_shape(client):
    mirror, _ = await _seed_routing(client)
    result = (await _ok(client, "/rest/search", any="Zebra"))["searchResult"]
    assert list(result) == ["artist", "album", "song"]
    assert result["artist"] == [] and result["album"] == []  # deprecated-client compat
    assert [s["id"] for s in result["song"]] == [song_id(mirror["id"])]


async def test_search_without_params_searches_all_three_columns(client):
    """PINNED choice (reported in the unit report): no column params behave
    like a blank ``any`` — all three columns, empty term, which the
    list_tracks-mirrored LIKE reads as match-everything (every seeded song
    returns). The alternative reading (match nothing) is ruled out here."""
    mirror, other = await _seed_routing(client)
    assert set(await _songs_for(client)) == {song_id(mirror["id"]), song_id(other["id"])}
    assert await _songs_for(client, any="") == await _songs_for(client)
    assert await _songs_for(client, title="") == await _songs_for(client)


# --- search2 is the byte-identical thin alias ---------------------------------------


async def test_search2_is_byte_identical_alias_of_search3(client):
    await _rich_track(client)
    await _seed_criterion(client)
    result2 = (await _ok(client, "/rest/search2", query="a"))["searchResult2"]
    result3 = (await _ok(client, "/rest/search3", query="a"))["searchResult3"]
    assert list(result2) == ["artist", "album", "song"]
    assert result2["song"] and result2["album"] and result2["artist"]  # partitions non-empty
    assert json.dumps(result2) == json.dumps(result3)  # byte-identical: same key order too


# --- partition entries carry the U2-frozen key sets (same builders) ------------------


async def test_search3_partition_payloads_carry_frozen_key_sets(client):
    row = await _rich_track(client)
    await _rate(client, row["id"], 100)
    result = (await _ok(client, "/rest/search3", query="Rich"))["searchResult3"]
    (child,) = result["song"]
    (album,) = result["album"]
    (artist,) = result["artist"]
    assert set(child) == CHILD_RICH_KEYS
    assert set(album) == ALBUM_RICH_KEYS  # the plain AlbumID3: no "song" key
    assert set(artist) == ARTIST_RICH_KEYS  # the plain ArtistID3: no "album" key
    assert child["type"] == "music" and child["mediaType"] == "song"  # mediaType pairing
    assert child["userRating"] == 5 and album["userRating"] == 5
    # the SAME builders: values agree with the ID3 routes entry-for-entry.
    get_album = (await _ok(client, "/rest/getAlbum", id=RICH_ALBUM_ID))["album"]
    assert album == {k: v for k, v in get_album.items() if k != "song"}
    get_artist = (await _ok(client, "/rest/getArtist", id=RICH_ARTIST_ID))["artist"]
    assert artist == {k: v for k, v in get_artist.items() if k != "album"}
    for node in _walk(result):
        assert not FORBIDDEN_KEYS & set(node), sorted(FORBIDDEN_KEYS & set(node))
        if "mediaType" in node:
            assert node["type"] == "music"
        if "type" in node and "isDir" in node:
            assert node["mediaType"] == "song"


# --- handler-owned auth gate: 40 ------------------------------------------------------


@pytest.mark.parametrize("method", ["search", "search2", "search3"])
async def test_search_family_unauthenticated_40(client, method):
    """Valid u/v/c with NO credential is a 40 before any param check. The
    requests carry query/title/count, so 40 is only producible by the
    gate; _fail's seeded credential + ok-ping control gives the two-claim
    (the route itself works authenticated)."""
    await _rich_track(client)
    await _fail(client, f"/rest/{method}", 40, p=None, query="Rich", title="Rich", count="1")
    await _fail(client, f"/rest/{method}", 40, p="wrong-password", query="Rich")


# --- zero MA (NFR-1) + read-only tracks (invariant 2) --------------------------------


async def test_search_family_touches_no_ma_and_leaves_tracks_untouched(ma_app):
    client, mock = ma_app
    await _rich_track(client)
    await _seed_solos(client)
    before = await _dump(client)
    await _assert_clean(client, mock, "/rest/search3", query="Solo")
    await _assert_clean(client, mock, "/rest/search2", query="Solo", songCount=1, songOffset=1)
    await _assert_clean(client, mock, "/rest/search", any="Solo")
    await _assert_clean(client, mock, "/rest/search")  # the pinned all-rows path too
    await _assert_clean(client, mock, "/rest/search3", query="zzz-none")
    assert await _dump(client) == before  # byte-identical rows pre/post (invariant 2)
