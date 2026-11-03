"""Search + star/rating routes (unit-03-rest-annotation Steps 1-2).

Step 2 adds: star/unstar (UTC-ISO stamp shape per invariant 16, unstar
clears, star NEVER touches rating — human Q3 — and needs no prior rating
row; all-or-nothing on the id list; albumId/artistId → error 0; malformed
ids → 70; repeated ids act; empty list is the success no-op), the
getStarred2/getStarred pair (exact starred set in ``starred_at DESC,
track_id`` order, Child = U2's key set + ``starred``, album/artist arrays
empty, per-user isolation invariant 6, byte-identical legacy alias), and
setRating (0-5 → ×20 with SPA parity through ``GET /api/tracks`` —
invariant 28; invalid rating → 0-envelope, row untouched; unknown id → 70
WITHOUT an insert — invariant 2). The U2 catalog suite passing UNCHANGED
pins that unstarred Children never carry ``starred``.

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
import re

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


# =============================================================================
# Step 2 — star/unstar, getStarred(2), setRating (schema v5, D6, invariant 28)
# =============================================================================

# invariant 16: fixed-width UTC ISO from now_utc() — the trailing Z and the
# exact widths are the pin (a datetime-str() or tz-naive stamp fails this).
STAR_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")
ENVELOPE_KEYS = {"status", "version", "type", "serverVersion", "openSubsonic", "serverUrl"}
S1 = "2026-01-01T00:00:00.000000Z"
S2 = "2026-02-01T00:00:00.000000Z"
S3 = "2026-03-01T00:00:00.000000Z"


async def _starred_row(client, track_id, user_id=USER_ID):
    rows = await client.app.state.db.query(
        "SELECT rating, starred_at FROM user_ratings WHERE track_id = ? AND user_id = ?",
        (track_id, user_id),
    )
    return rows[0] if rows else None


async def _stamp(client, track_id, value):
    await client.app.state.db.execute(
        "UPDATE user_ratings SET starred_at = ? WHERE track_id = ? AND user_id = ?",
        (value, track_id, USER_ID),
    )


async def _raw_rating(client, track_id, user_id=USER_ID):
    return await client.app.state.db.scalar(
        "SELECT rating FROM user_ratings WHERE track_id = ? AND user_id = ?", (track_id, user_id)
    )


async def _spa_rating(client, track_id):
    # The invariant-28 parity surface: the SPA route's COALESCE-joined 0-100
    # rating, header convention mirrored from test_tracks_api.py.
    listed = client.get("/api/tracks", headers={"X-Remote-User-Id": USER_ID}).json()
    (item,) = [i for i in listed["items"] if i["id"] == track_id]
    return item["rating"]


# --- star / unstar ---------------------------------------------------------------


async def test_star_stamps_utc_iso_and_needs_no_prior_rating_row(client):
    row = await _track(client, "local", "s1", "Star Song", artist="Ann", album="Alpha")
    body = await _ok(client, "/rest/star", id=song_id(row["id"]))
    assert set(body) == ENVELOPE_KEYS  # ok(request, {}): no extra payload keys
    stored = await _starred_row(client, row["id"])
    assert stored is not None and STAR_SHAPE.match(stored["starred_at"]), stored
    assert stored["rating"] == 0  # fresh (track, user): rating arrives as the 0 default


async def test_unstar_clears_starred_at_and_keeps_the_row(client):
    row = await _track(client, "local", "s2", "Unstar Song", artist="Ann", album="Alpha")
    await _ok(client, "/rest/star", id=song_id(row["id"]))
    await _ok(client, "/rest/unstar", id=song_id(row["id"]))
    stored = await _starred_row(client, row["id"])
    assert stored is not None and stored["starred_at"] is None


async def test_star_and_unstar_never_touch_rating(client):
    """star != rating (human Q3): the ON CONFLICT clause is starred_at-only,
    so a seeded 80 survives both a star and an unstar verbatim."""
    row = await _track(client, "local", "s3", "Rated Star", artist="Ann", album="Alpha")
    await _rate(client, row["id"], 80)
    await _ok(client, "/rest/star", id=song_id(row["id"]))
    stored = await _starred_row(client, row["id"])
    assert stored["rating"] == 80 and STAR_SHAPE.match(stored["starred_at"])
    await _ok(client, "/rest/unstar", id=song_id(row["id"]))
    assert (await _starred_row(client, row["id"]))["rating"] == 80


async def test_star_mixed_valid_invalid_list_writes_nothing(client):
    """All-or-nothing (pinned): existence is checked for EVERY id before the
    first write, so the valid row is NOT starred when the list also holds a
    missing track."""
    good = await _track(client, "local", "s4", "Good Song", artist="Ann", album="Alpha")
    body = await _fail(client, "/rest/star", 70, id=[song_id(good["id"]), "tr-999999"])
    assert body["error"]["message"] == "Wrong ID sent from the client"
    assert await _starred_row(client, good["id"]) is None


@pytest.mark.parametrize("bad", ["tr-x", "7", "ca-tr-1", "tr-"])
async def test_star_malformed_song_id_70(client, bad):
    await _track(client, "local", "s5", "Ok Song", artist="Ann", album="Alpha")
    await _fail(client, "/rest/star", 70, id=bad)


@pytest.mark.parametrize("album_artist", ["al-mb-a", "ar-mb-a"])
async def test_star_album_artist_id_in_id_gets_the_error_0_refusal(client, album_artist):
    # Frozen spec line 40: "album/artist ids -> error 0", wherever the id
    # arrives — an al-/ar-shaped id is an album/artist id, not a malformed
    # song id; answering 70 would deny the caller the real reason (star is
    # song-only). ca-/garbage stay the 70 above.
    await _track(client, "local", "s5b", "Ok Song", artist="Ann", album="Alpha")
    body = await _fail(client, "/rest/star", 0, id=album_artist)
    assert body["error"]["message"] == "starring albums and artists is not supported"


@pytest.mark.parametrize("param", ["albumId", "artistId"])
async def test_star_album_or_artist_id_rejected_0(client, param):
    row = await _track(client, "local", "s6", "Album Star", artist="Ann", album="Alpha")
    body = await _fail(client, "/rest/star", 0, **{param: "x"})
    assert body["error"]["message"] == "starring albums and artists is not supported"
    assert await _starred_row(client, row["id"]) is None  # refused before any write


async def test_star_repeated_ids_star_all(client):
    a = await _track(client, "local", "s7", "Rep One", artist="Ann", album="A")
    b = await _track(client, "local", "s8", "Rep Two", artist="Bob", album="B")
    await _ok(client, "/rest/star", id=[song_id(a["id"]), song_id(b["id"])])
    for track in (a, b):
        stored = await _starred_row(client, track["id"])
        assert stored is not None and STAR_SHAPE.match(stored["starred_at"])


@pytest.mark.parametrize("path", ["/rest/star", "/rest/unstar"])
async def test_star_without_any_id_is_success_noop(client, path):
    await _track(client, "local", "s9", "No Ids", artist="Ann", album="A")
    body = await _ok(client, path)
    assert set(body) == ENVELOPE_KEYS
    assert await client.app.state.db.query("SELECT * FROM user_ratings") == []


# --- getStarred2 / getStarred ------------------------------------------------------


async def _seed_three(client):
    """Three songs starred through the API, stamps rewritten to distinct
    fixed-width values (raw UPDATE): S3 > S2 > S1."""
    a = await _track(client, "local", "q1", "Que One", artist="Ann", album="Alpha")
    b = await _track(client, "local", "q2", "Que Two", artist="Bob", album="Beta")
    c = await _track(client, "local", "q3", "Que Three", artist="Cy", album="Gamma")
    for track, stamp in ((a, S1), (b, S2), (c, S3)):
        await _ok(client, "/rest/star", id=song_id(track["id"]))
        await _stamp(client, track["id"], stamp)
    return a, b, c


async def test_getstarred2_exact_starred_set_in_sql_order(client):
    a, b, c = await _seed_three(client)
    plain = await _track(client, "local", "q4", "Que Four", artist="Di", album="Delta")
    result = (await _ok(client, "/rest/getStarred2"))["starred2"]
    assert list(result) == ["song", "album", "artist"]
    assert result["album"] == [] and result["artist"] == []  # D6: only songs star
    assert [s["id"] for s in result["song"]] == [
        song_id(c["id"]),
        song_id(b["id"]),
        song_id(a["id"]),
    ]  # starred_at DESC, track_id (the SQL's order)
    assert song_id(plain["id"]) not in {s["id"] for s in result["song"]}
    stamps = {song_id(t["id"]): stamp for t, stamp in ((a, S1), (b, S2), (c, S3))}
    for song in result["song"]:
        assert song["starred"] == stamps[song["id"]]  # the stored stamp, verbatim
    await _stamp(client, b["id"], S3)  # tie on the stamp -> track_id ASC breaks it
    result = (await _ok(client, "/rest/getStarred2"))["starred2"]
    assert [s["id"] for s in result["song"]] == [
        song_id(b["id"]),
        song_id(c["id"]),
        song_id(a["id"]),
    ]


async def test_getstarred2_child_is_u2_key_set_plus_starred(client):
    row = await _rich_track(client)
    await _rate(client, row["id"], 100)
    await _ok(client, "/rest/star", id=song_id(row["id"]))
    (child,) = (await _ok(client, "/rest/getStarred2"))["starred2"]["song"]
    assert set(child) == CHILD_RICH_KEYS | {"starred"}  # U2's set, one key added
    assert child["userRating"] == 5  # the rating join still applies
    assert child["starred"] == (await _starred_row(client, row["id"]))["starred_at"]


async def test_getstarred_is_byte_identical_legacy_alias(client):
    await _seed_three(client)
    two = (await _ok(client, "/rest/getStarred2"))["starred2"]
    one = (await _ok(client, "/rest/getStarred"))["starred"]
    assert two["song"]  # teeth: the alias test has content to be identical over
    assert json.dumps(one) == json.dumps(two)  # identical modulo the wrapper key


async def test_getstarred2_is_per_user_isolated(client):
    """invariant 6: the credential's own user_ratings rows only — a foreign
    user's starred row must not surface."""
    mine = await _track(client, "local", "q5", "Mine", artist="Ann", album="Alpha")
    theirs = await _track(client, "local", "q6", "Theirs", artist="Bob", album="Beta")
    await _ok(client, "/rest/star", id=song_id(mine["id"]))
    await client.app.state.db.execute(
        "INSERT INTO user_ratings (track_id, user_id, rating, starred_at) VALUES (?, 'bob', 0, ?)",
        (theirs["id"], S2),
    )
    result = (await _ok(client, "/rest/getStarred2"))["starred2"]
    assert [s["id"] for s in result["song"]] == [song_id(mine["id"])]


# --- setRating ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stars", "stored"),
    [("5", 100), ("0", 0), ("3", 60)],
)
async def test_setrating_times20_spa_parity(client, stars, stored):
    """invariant 28: the Subsonic 0-5 star and the SPA 0-100 rating are the
    SAME user_ratings row — asserted via GET /api/tracks (the COALESCE join)
    AND the raw column."""
    row = await _track(client, "local", "r1", "Parity Song", artist="Ann", album="Alpha")
    await _ok(client, "/rest/setRating", id=song_id(row["id"]), rating=stars)
    assert await _raw_rating(client, row["id"]) == stored
    assert await _spa_rating(client, row["id"]) == stored


@pytest.mark.parametrize("value", ["6", "-1", "abc", "3.5", "1_0", "+5", "٣"])
async def test_setrating_invalid_rating_0_row_untouched(client, value):
    """rating=6 / rating=abc are the pinned 0-envelope cases (never a crash,
    never a write); the seeded 40 survives every invalid value."""
    row = await _track(client, "local", "r2", "Keep Rating", artist="Ann", album="Alpha")
    await _rate(client, row["id"], 40)
    await _fail(client, "/rest/setRating", 0, id=song_id(row["id"]), rating=value)
    assert await _raw_rating(client, row["id"]) == 40


@pytest.mark.parametrize("bad_id", ["al-mb-x", "ar-mb-x"])
async def test_setrating_album_artist_id_rejected_0(client, bad_id):
    row = await _track(client, "local", "r3", "Album Rating", artist="Ann", album="Alpha")
    body = await _fail(client, "/rest/setRating", 0, id=bad_id, rating="3")
    assert body["error"]["message"] == "rating albums and artists is not supported"
    assert await _raw_rating(client, row["id"]) is None


@pytest.mark.parametrize("bad_id", ["ca-al-mb-x", "ca-tr-1", "tr-x", "7"])
async def test_setrating_foreign_or_malformed_id_70(client, bad_id):
    # A ca- id names cover art, not an album/artist — it is a wrong id
    # (70), not the error-0 "album/artist not supported" refusal.
    await _track(client, "local", "r3b", "Rating Target", artist="Ann", album="Alpha")
    await _fail(client, "/rest/setRating", 70, id=bad_id, rating="3")


async def test_setrating_unknown_track_70_without_insert(client):
    """invariant 2: the 70 comes from _require_track BEFORE any write — the
    foreign id does not insert a user_ratings (or tracks) row."""
    await _track(client, "local", "r4", "Base Song", artist="Ann", album="Alpha")
    await _fail(client, "/rest/setRating", 70, id="tr-999999", rating="3")
    rows = await client.app.state.db.query("SELECT * FROM user_ratings WHERE track_id = 999999")
    assert rows == []


async def test_setrating_rerate_replaces_single_row(client):
    row = await _track(client, "local", "r5", "Rerated", artist="Ann", album="Alpha")
    await _ok(client, "/rest/setRating", id=song_id(row["id"]), rating="5")
    await _ok(client, "/rest/setRating", id=song_id(row["id"]), rating="2")
    assert await _raw_rating(client, row["id"]) == 40  # upsert replaces, no dupe
    rows = await client.app.state.db.query(
        "SELECT COUNT(*) AS n FROM user_ratings WHERE track_id = ? AND user_id = ?",
        (row["id"], USER_ID),
    )
    assert rows[0]["n"] == 1


async def test_star_and_rate_orthogonal_in_both_orders(client):
    """star != rating (human Q3), both directions: the stamps and the
    ratings survive each other's upsert."""
    a = await _track(client, "local", "r6", "Star First", artist="Ann", album="A")
    b = await _track(client, "local", "r7", "Rate First", artist="Bob", album="B")
    await _ok(client, "/rest/star", id=song_id(a["id"]))
    stamp_a = (await _starred_row(client, a["id"]))["starred_at"]
    await _ok(client, "/rest/setRating", id=song_id(a["id"]), rating="5")
    stored = await _starred_row(client, a["id"])
    assert stored["starred_at"] == stamp_a and stored["rating"] == 100
    await _ok(client, "/rest/setRating", id=song_id(b["id"]), rating="3")
    await _ok(client, "/rest/star", id=song_id(b["id"]))
    stored = await _starred_row(client, b["id"])
    assert stored["rating"] == 60 and STAR_SHAPE.match(stored["starred_at"])
    await _ok(client, "/rest/unstar", id=song_id(a["id"]))  # unstar keeps rating
    stored = await _starred_row(client, a["id"])
    assert stored["starred_at"] is None and stored["rating"] == 100


# --- handler-owned auth gate: 40 (Step 2 methods) -----------------------------------


@pytest.mark.parametrize("method", ["star", "unstar", "getStarred", "getStarred2", "setRating"])
async def test_annotation_step2_unauthenticated_40(client, method):
    """u/v/c valid, NO credential: 40 before any param check. The requests
    carry id/rating (otherwise-valid params), so 40 is only producible by
    the gate; _fail's ok-ping control pins the route itself works."""
    await _track(client, "local", "g1", "Gated", artist="Ann", album="A")
    await _fail(client, f"/rest/{method}", 40, p=None, id="tr-1", rating="3")
    await _fail(client, f"/rest/{method}", 40, p="wrong-password", id="tr-1", rating="3")


# --- zero MA (NFR-1) + read-only tracks (invariant 2), Step 2 ------------------------


async def test_annotation_step2_touches_no_ma_and_leaves_tracks_untouched(ma_app):
    client, mock = ma_app
    row = await _track(client, "local", "m1", "Quiet Song", artist="Ann", album="A")
    before = await _dump(client)
    await _assert_clean(client, mock, "/rest/star", id=song_id(row["id"]))
    await _assert_clean(client, mock, "/rest/getStarred2")
    await _assert_clean(client, mock, "/rest/getStarred")
    await _assert_clean(client, mock, "/rest/unstar", id=song_id(row["id"]))
    await _assert_clean(client, mock, "/rest/setRating", id=song_id(row["id"]), rating="4")
    failure = client.get("/rest/setRating", params=_query(id="tr-999999", rating="3"))
    assert failure.json()["subsonic-response"]["error"]["code"] == 70  # no insert
    assert mock.requests == []  # every step-2 path, incl. the 70, is MA-silent
    assert await _dump(client) == before  # byte-identical rows pre/post
