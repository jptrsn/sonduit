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

Step 3 adds the scrobble/now-playing pair: the (c)-trigger counters
(invariant 2(c), with the parked-invariant-13 boundary cited — this is the
app's own client events, not a Last.fm pull), ``time`` accepted-and-ignored
(the recorded deviation: last_played is ``now_utc()``, never the client
stamp), ``submission=false`` freezing counters (fact 7) while feeding the
in-memory ring (U3-C5: newest-first, ``minutesAgo`` floor, maxlen 100,
username from the credential), all-or-nothing existence (mixed list writes
nothing, the 70 is not a lazy insert — invariant 2), the song-only error-0
refusal / malformed-70 split, empty-ring and auth-40 shapes, zero MA calls
and byte-identical tracks on every non-counter path (U3-C8/C9). The ring is
module-level: an autouse fixture resets it around every test here.

R3 (review round 3, sanctioned pin change): ``starred`` is no longer a
blanket-banned key on Children — the frozen unit-03 mandate is that U2's
catalog Child gains ``starred`` (the stored ``starred_at``) wherever the
credential's star map reaches: getAlbum/getSong/getRandomSongs/
getMusicDirectory's album-dir child list, the search3/search2 song
partitions, and the scrobble submission=false ring Child. The absence
direction stays pinned for UNSTARRED tracks (key-set equality against
``CHILD_RICH_KEYS`` + the explicit ``not in`` checks below), so U2's
byte-exact catalog pins (which star nothing) remain green unchanged.
"""

import json
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.db.repositories import get_or_insert_track
from app.db.subsonic_credentials import upsert_bootstrap
from app.main import create_app
from app.subsonic import annotation_api, nowplaying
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
    # R3 (sanctioned expectation change, round-3 finding): "starred" left
    # this blanket-ban set — the frozen unit-03 mandate is that the key
    # RIDES starred Children on every Child-producing handler, so a ban
    # contradicts the spec. Absence for UNSTARRED tracks is pinned instead:
    # exact key-set equality above (CHILD_RICH_KEYS) plus the explicit
    # `"starred" not in child` check in the frozen-key-set test and the
    # per-endpoint R3 tests below. "starredAt" stays banned: never emitted.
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
    "path,key",
    [("/rest/search2", "searchResult2"), ("/rest/search3", "searchResult3")],
)
async def test_search_whitespace_only_query_fails_10(client, path, key):
    """Review R1-3: ``require`` passes any non-blank string, so a
    whitespace-only ``query`` survived the gate and then stripped to the
    ``%%`` match-everything filter — ok-for-everything while ``query=""``
    is the 10, a surprising asymmetry. Whitespace-only is the 10 too; the
    ok control pins that a real query still serves the hit (and the
    match-all-fall-through had teeth: it used to return every song)."""
    await _track(client, "local", "qw", "Whitespace Probe", artist="W", album="WA")
    control = await _ok(client, path, query="Whitespace")
    assert len(control[key]["song"]) == 1  # ok control: the route serves the hit
    body = await _fail(client, path, 10, query="   ")
    assert body["error"]["message"] == "Required query parameter not specified"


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
    assert "starred" not in child  # unstarred (R3): gated on non-NULL starred_at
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


async def test_star_batch_is_one_transaction(client, monkeypatch):
    """Review R1-4 batch atomicity: existence is checked all-or-nothing
    up-front, but the per-id writes used to run in their OWN transactions
    — a mid-list failure would leave the earlier writes committed. The
    write loop now runs inside ONE ``db.transaction()`` and
    ``Database.transaction`` is reentrant (database.py), so each
    ``set_starred``'s inner transaction JOINS the outer one. Proof:
    monkeypatch ``set_starred`` to raise on the SECOND id — the FIRST id's
    write must NOT have persisted (the outer ROLLBACK took it). The
    RuntimeError propagates through TestClient (raise_server_exceptions),
    which is itself the mid-list-failure simulation (no deleter exists to
    produce one for real). monkeypatch restores the real primitive."""
    a = await _track(client, "local", "sa1", "Atomic One", artist="Ann", album="A")
    b = await _track(client, "local", "sa2", "Atomic Two", artist="Bob", album="B")
    calls = []
    real = annotation_api.set_starred

    async def explode_on_second(db, track_id, user_id, value):
        calls.append(track_id)
        if len(calls) == 2:
            raise RuntimeError("mid-list failure")
        return await real(db, track_id, user_id, value)

    monkeypatch.setattr(annotation_api, "set_starred", explode_on_second)
    with pytest.raises(RuntimeError, match="mid-list failure"):
        await _ok(client, "/rest/star", id=[song_id(a["id"]), song_id(b["id"])])
    assert calls == [a["id"], b["id"]]  # the second write really was attempted
    assert await _starred_row(client, a["id"]) is None  # rolled back WITH the batch
    assert await _starred_row(client, b["id"]) is None


@pytest.mark.parametrize("path", ["/rest/star", "/rest/unstar"])
async def test_star_without_any_id_is_success_noop(client, path):
    await _track(client, "local", "s9", "No Ids", artist="Ann", album="A")
    body = await _ok(client, path)
    assert set(body) == ENVELOPE_KEYS
    assert await client.app.state.db.query("SELECT * FROM user_ratings") == []


@pytest.mark.parametrize("path", ["/rest/star", "/rest/unstar"])
async def test_star_empty_id_list_opens_no_transaction(client, path, monkeypatch):
    """Review R2: the pinned empty-id success no-op must not touch the WAL
    write lock — ``Database.transaction`` issues BEGIN IMMEDIATE/COMMIT even
    for a zero-statement batch, so ``_star`` skips the frame entirely when
    the id list is empty. Spy on the instance's ``transaction()`` (delegating
    to the real bound method, so real batches keep working and R1-4's
    atomicity frame is untouched): ZERO opens during the empty-batch call.
    Teeth for the negative claim (the two-claim trap): the SAME spy sees the
    frame when the list is non-empty — the zero is the guard, not a blind
    spy. The seed runs before the spy is installed so no unrelated open can
    leak into the count."""
    row = await _track(client, "local", "s9b", "No Ids Tx", artist="Ann", album="A")
    await _seed(client)
    db = client.app.state.db
    real_transaction = db.transaction
    opened = []

    @asynccontextmanager
    async def spy():
        opened.append(1)
        async with real_transaction():
            yield

    monkeypatch.setattr(db, "transaction", spy)
    response = client.get(path, params=_query())
    assert response.status_code == 200
    body = response.json()["subsonic-response"]
    assert body["status"] == "ok", body
    assert opened == []  # zero BEGIN IMMEDIATE/COMMIT for the empty batch
    opened.clear()
    response = client.get(path, params=_query(id=song_id(row["id"])))
    assert response.status_code == 200
    body = response.json()["subsonic-response"]
    assert body["status"] == "ok", body
    assert opened  # non-empty still opens the (reentrant) write frame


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


async def test_oversized_params_answer_envelope_not_500(client):
    """Carried (d), 2026-11-04 (reviewer controls): these answered 500 on
    main — int()'s ValueError past ~4300 digits and the SQL bind's
    OverflowError between 2**63 and that cap, both unbounded in the
    shared parsers. The bound lives in the parsers (parse_song_id -> 70,
    _int_param -> 10), so every call site answers the envelope."""
    oversized_ids = ("tr-" + "9" * 400, "tr-9223372036854775808")
    for bad_id in oversized_ids:
        await _fail(client, "/rest/setRating", 70, id=bad_id, rating="3")
        await _fail(client, "/rest/star", 70, id=bad_id)
        await _fail(client, "/rest/scrobble", 70, id=bad_id)
    # (not 10: the frozen U3 contract answers the envelope code 0 for ANY
    # invalid rating, oversized included -- test_setrating... pins at :846)
    await _fail(client, "/rest/setRating", 0, id="tr-1", rating="9" * 400)
    # search2/3 take songCount/albumCount/artistCount; `count` is legacy
    # search's -- an ignored param must not mask the bound, so probe both.
    await _fail(client, "/rest/search", 10, any="x", count="9" * 400)
    await _fail(client, "/rest/search3", 10, query="x", songCount="9" * 400)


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


# =============================================================================
# Step 3 — scrobble + now-playing (facts 7/8, D6; invariant 2(c) with the
# parked invariant 13 boundary cited; U3-C4/C5/C8/C9)
# =============================================================================


@pytest.fixture(autouse=True)
def _isolate_now_playing_ring():
    """The now-playing ring is module-level deque shared process-wide: reset
    it on BOTH sides of every test so Step-3 assertions never leak ring
    state into (or read state from) a neighbouring test."""
    nowplaying.clear()
    yield
    nowplaying.clear()


async def _stats(client, track_id):
    rows = await client.app.state.db.query(
        "SELECT play_count, last_played FROM tracks WHERE id = ?", (track_id,)
    )
    return rows[0]


def _stamp_ago(minutes=0, seconds=0):
    """A fresh invariant-16 fixed-width stamp shifted back N minutes/seconds
    (strftime is the same formatter now_utc uses)."""
    moment = datetime.now(UTC) - timedelta(minutes=minutes, seconds=seconds)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _rewind_ring(index, **kwargs):
    """Test-only manipulation of the ring entry's stamp (the module owns
    no settable-stamp API on purpose — appends always stamp now_utc())."""
    username, _stamp, child = nowplaying._RING[index]
    nowplaying._RING[index] = (username, _stamp_ago(**kwargs), child)


# --- scrobble: the (c)-trigger counters (invariant 2(c); invariant 13 boundary:
#     this is the app's OWN scrobble events, sanctioned — not parked ingestion) --


async def test_scrobble_increments_play_count_and_stamps_last_played(client):
    """submission absent -> true (fact 8): play_count +1 and last_played
    stamped in the invariant-16 fixed-width UTC-ISO shape; empty success
    payload (fact 8) — no extra envelope keys."""
    row = await _track(client, "local", "x0", "Scrobble Song", artist="Ann", album="Alpha")
    body = await _ok(client, "/rest/scrobble", id=song_id(row["id"]))
    assert set(body) == ENVELOPE_KEYS
    stats = await _stats(client, row["id"])
    assert stats["play_count"] == 1
    assert STAR_SHAPE.match(stats["last_played"]), stats


async def test_scrobble_without_id_fails_10(client):
    """``id`` is REQUIRED per subsonic.org (review R1-1): the no-id request
    used to fall through to the ok no-op. setRating's ``require`` idiom
    (sibling handler) answers 10 — star/unstar's pinned empty-list success
    does NOT extend here. _fail's ok-ping control pins the route works
    authenticated."""
    await _track(client, "local", "x0a", "Idless Scrobble", artist="Ann", album="Alpha")
    body = await _fail(client, "/rest/scrobble", 10)
    assert body["error"]["message"] == "Required id parameter not specified"


async def test_scrobble_time_param_accepted_and_ignored(client):
    """The recorded deviation (fact 8): ``time`` is accepted but NEVER lands
    — last_played is now_utc(), not the client stamp. Teeth: 100000 ms is
    1970-01-01T00:01:40Z, so a ``time``-honouring implementation fails both
    the ~now bound and the not-1970 assertion."""
    row = await _track(client, "local", "x0b", "Timed Song", artist="Ann", album="Alpha")
    await _ok(client, "/rest/scrobble", id=song_id(row["id"]), time="100000")
    played = (await _stats(client, row["id"]))["last_played"]
    assert STAR_SHAPE.match(played), played
    assert not played.startswith("1970")  # the supplied time did not land
    moment = datetime.fromisoformat(played.replace("Z", "+00:00"))
    assert abs((datetime.now(UTC) - moment).total_seconds()) < 60  # ... it is ~now


async def test_scrobble_multi_id_updates_all_rows(client):
    """Repeated ids scrobble ALL rows (parallel ``time`` accepted-and-ignored
    too — the count mismatch is not even looked at)."""
    a = await _track(client, "local", "x3", "Multi One", artist="Ann", album="A")
    b = await _track(client, "local", "x4", "Multi Two", artist="Bob", album="B")
    await _ok(
        client,
        "/rest/scrobble",
        id=[song_id(a["id"]), song_id(b["id"])],
        time=["100000", "200000"],
    )
    for row in (a, b):
        stats = await _stats(client, row["id"])
        assert stats["play_count"] == 1 and STAR_SHAPE.match(stats["last_played"]), stats


async def test_scrobble_batch_is_one_transaction(client, monkeypatch):
    """Review R1-4 batch atomicity (counter path): the per-id
    ``update_playback_stats`` writes now share ONE outer
    ``db.transaction()`` (reentrant — each primitive's inner transaction
    joins it), so a mid-list failure rolls the whole batch back instead of
    leaving earlier (c)-trigger increments committed. Proof: monkeypatch
    ``update_playback_stats`` to raise on the SECOND id — the FIRST id's
    counters must stay at baseline. monkeypatch restores the primitive;
    the ordinary multi-id pin above covers the success path."""
    a = await _track(client, "local", "xa1", "Atomic Scrub One", artist="Ann", album="A")
    b = await _track(client, "local", "xa2", "Atomic Scrub Two", artist="Bob", album="B")
    calls = []
    real = annotation_api.update_playback_stats

    async def explode_on_second(db, track_id, event):
        calls.append(track_id)
        if len(calls) == 2:
            raise RuntimeError("mid-list failure")
        return await real(db, track_id, event)

    monkeypatch.setattr(annotation_api, "update_playback_stats", explode_on_second)
    with pytest.raises(RuntimeError, match="mid-list failure"):
        await _ok(client, "/rest/scrobble", id=[song_id(a["id"]), song_id(b["id"])])
    assert calls == [a["id"], b["id"]]  # the second write really was attempted
    baseline = {"play_count": 0, "last_played": None}
    assert await _stats(client, a["id"]) == baseline  # rolled back WITH the batch
    assert await _stats(client, b["id"]) == baseline


async def test_scrobble_mixed_valid_invalid_list_writes_nothing(client):
    """All-or-nothing (star's idiom): existence is checked for EVERY id
    before the first write — the valid row's counters stay at baseline and
    the foreign id inserts NO tracks row (invariant 2: the 70 is not a
    lazy insert)."""
    good = await _track(client, "local", "x2", "Good Scrobble", artist="Ann", album="Alpha")
    baseline = await _stats(client, good["id"])
    body = await _fail(client, "/rest/scrobble", 70, id=[song_id(good["id"]), "tr-999999"])
    assert body["error"]["message"] == "Wrong ID sent from the client"
    assert await _stats(client, good["id"]) == baseline
    assert await client.app.state.db.scalar("SELECT COUNT(*) FROM tracks WHERE id = 999999") == 0


@pytest.mark.parametrize("bad", ["tr-x", "7", "ca-tr-1", "tr-"])
async def test_scrobble_malformed_song_id_70(client, bad):
    await _track(client, "local", "x1", "Ok Scrobble", artist="Ann", album="Alpha")
    await _fail(client, "/rest/scrobble", 70, id=bad)


@pytest.mark.parametrize("album_artist", ["al-mb-a", "ar-mb-a"])
async def test_scrobble_album_artist_id_gets_the_error_0_refusal(client, album_artist):
    """Scrobble is song-only (D6): like star, an al-/ar-shaped id is the
    error-0 refusal (the honest reason), not the malformed-id 70 — and it
    lands before any write."""
    row = await _track(client, "local", "x1b", "Album Scrobble", artist="Ann", album="Alpha")
    body = await _fail(client, "/rest/scrobble", 0, id=album_artist)
    assert body["error"]["message"] == "scrobbling albums and artists is not supported"
    assert await _stats(client, row["id"]) == {"play_count": 0, "last_played": None}


async def test_scrobble_submission_true_does_not_feed_the_ring(client):
    """Counter path and ring are mutually exclusive (U3-C4): the
    submission-true scrobble moves counters and leaves the ring empty."""
    row = await _track(client, "local", "x5", "Exclusive One", artist="Ann", album="A")
    await _ok(client, "/rest/scrobble", id=song_id(row["id"]), submission="true")
    stats = await _stats(client, row["id"])
    assert stats["play_count"] == 1 and STAR_SHAPE.match(stats["last_played"])
    assert (await _ok(client, "/rest/getNowPlaying"))["nowPlaying"] == {"entry": []}


async def test_scrobble_unrecognized_submission_fails_toward_ring(client):
    """Review R1-2: an unrecognized ``submission`` spelling must fall toward
    the NON-writing branch — the (c)-trigger play_count increment is
    irreversible and an ambiguous value clearly wasn't "true". ``0``/``yes``
    leave the counters dict-equal to baseline (teeth: the old
    anything-but-"false" rule incremented on both) and DO appear in
    getNowPlaying; ``1`` is the accepted counter spelling; empty/absent
    stay the mandated true default (absent pinned by the increment test
    above, ``true``/``FALSE`` by their own pins)."""
    row = await _rich_track(client)
    baseline = await _stats(client, row["id"])
    assert baseline == {"play_count": 7, "last_played": "2026-03-01T00:00:00.000000Z"}
    await _ok(client, "/rest/scrobble", id=song_id(row["id"]), submission="0")
    await _ok(client, "/rest/scrobble", id=song_id(row["id"]), submission="yes")
    assert await _stats(client, row["id"]) == baseline  # counters frozen
    entry = (await _ok(client, "/rest/getNowPlaying"))["nowPlaying"]["entry"]
    assert [e["id"] for e in entry] == [song_id(row["id"]), song_id(row["id"])]
    await _ok(client, "/rest/scrobble", id=song_id(row["id"]), submission="1")
    stats = await _stats(client, row["id"])
    assert stats["play_count"] == 8 and STAR_SHAPE.match(stats["last_played"])
    await _ok(client, "/rest/scrobble", id=song_id(row["id"]), submission="")
    assert (await _stats(client, row["id"]))["play_count"] == 9  # empty -> true


# --- submission=false: counters frozen (fact 7) + the ring (U3-C5) ------------------


async def test_scrobble_submission_false_freezes_counters_and_feeds_ring(client):
    """U3-C9 (fact 7): play_count/last_played do NOT move; the entry rides
    getNowPlaying with minutesAgo 0 (just submitted), the credential's
    username, and the U2-frozen Child key set plus exactly the two ring
    keys. "FALSE" is the case-insensitive spelling (also frozen)."""
    row = await _rich_track(client)
    await _rate(client, row["id"], 100)
    baseline = await _stats(client, row["id"])
    assert baseline == {"play_count": 7, "last_played": "2026-03-01T00:00:00.000000Z"}
    body = await _ok(client, "/rest/scrobble", id=song_id(row["id"]), submission="false")
    assert set(body) == ENVELOPE_KEYS  # empty success (fact 8)
    assert await _stats(client, row["id"]) == baseline  # counters frozen
    await _ok(client, "/rest/scrobble", id=song_id(row["id"]), submission="FALSE")
    result = (await _ok(client, "/rest/getNowPlaying"))["nowPlaying"]
    assert list(result) == ["entry"]
    assert len(result["entry"]) == 2  # both spellings appended
    for entry in result["entry"]:
        assert entry["id"] == song_id(row["id"])
        assert entry["minutesAgo"] == 0  # just-submitted (floor of ~0s)
        assert entry["username"] == USERNAME  # the credential's username
        assert entry["playCount"] == 7  # the frozen counter rides along
        assert entry["userRating"] == 5
        assert set(entry) == CHILD_RICH_KEYS | {"username", "minutesAgo"}


async def test_getnowplaying_empty_ring_is_empty_entry_list(client):
    await _track(client, "local", "n0", "Never Played", artist="Ann", album="A")
    body = await _ok(client, "/rest/getNowPlaying")
    assert set(body) == ENVELOPE_KEYS | {"nowPlaying"}
    assert body["nowPlaying"] == {"entry": []}  # fact 6: present-but-empty, never omitted


async def test_getnowplaying_lists_newest_first(client):
    a = await _track(client, "local", "n1", "Now One", artist="Ann", album="Alpha")
    b = await _track(client, "local", "n2", "Now Two", artist="Bob", album="Beta")
    await _ok(client, "/rest/scrobble", id=song_id(a["id"]), submission="false")
    await _ok(client, "/rest/scrobble", id=song_id(b["id"]), submission="false")
    entry = (await _ok(client, "/rest/getNowPlaying"))["nowPlaying"]["entry"]
    assert [e["id"] for e in entry] == [song_id(b["id"]), song_id(a["id"])]  # B then A
    assert all(e["minutesAgo"] == 0 and e["username"] == USERNAME for e in entry)


async def test_getnowplaying_minutes_ago_is_the_floor(client):
    """minutesAgo = the pinned formula ``int((now - stamp).total_seconds()
    // 60)`` (elapsed WHOLE minutes): 120 min back -> 120; the floor itself
    is pinned by 150 s -> 2 (2.500000x minutes: round or ceil would answer
    3). The brief's "120 min -> 2" example contradicts its own formula and
    the ledger's U3-C5 restatement — the formula wins; reported."""
    row = await _track(client, "local", "n3", "Aged Entry", artist="Ann", album="A")
    await _ok(client, "/rest/scrobble", id=song_id(row["id"]), submission="false")
    _rewind_ring(0, minutes=120)
    (entry,) = (await _ok(client, "/rest/getNowPlaying"))["nowPlaying"]["entry"]
    assert entry["minutesAgo"] == 120
    _rewind_ring(0, seconds=150)
    (entry,) = (await _ok(client, "/rest/getNowPlaying"))["nowPlaying"]["entry"]
    assert entry["minutesAgo"] == 2


def test_nowplaying_ring_evicts_past_maxlen():
    """maxlen=100 (U3-C5): 105 appends leave exactly the newest 100, the
    oldest five gone (newest-first order through the public API)."""
    for index in range(105):
        nowplaying.append("roster", {"id": f"tr-{index}"})
    entry = nowplaying.entries(datetime.now(UTC))
    assert nowplaying.RING_SIZE == 100
    assert len(entry) == 100
    assert [e["id"] for e in entry] == [f"tr-{index}" for index in range(104, 4, -1)]


def test_nowplaying_never_persists_and_clear_empties():
    """Honest restart-clears pin (no fake restart): the ring module has NO
    DB surface to persist through — no sqlite import, no Database class,
    no app.db module object bound (the lone app.db import is the now_utc
    function). clear() empties, which is exactly the fresh-process state."""
    for name, value in vars(nowplaying).items():
        if name.startswith("__") or (callable(value) and not isinstance(value, type)):
            continue  # functions (now_utc) may cross the app.db boundary
        origin = getattr(value, "__name__", "")
        assert not origin.startswith(("aiosqlite", "sqlite3", "app.db")), (name, origin)
    nowplaying.append("u", {"id": "tr-1"})
    assert len(nowplaying.entries(datetime.now(UTC))) == 1
    nowplaying.clear()
    assert nowplaying.entries(datetime.now(UTC)) == []


# --- zero MA (U3-C8, NFR-1) + tracks integrity (invariant 2 / fact 7) ----------------


async def test_scrobble_and_getnowplaying_zero_ma_and_counter_discipline(ma_app):
    """submission=false and getNowPlaying leave ``tracks`` BYTE-IDENTICAL
    (U3-C9/fact 7 — getNowPlaying itself is read-only); submission=true
    moves ONLY play_count/last_played (the sanctioned (c)-trigger — the one
    U3 path where counters are EXPECTED to move) and inserts nothing.
    Every step-3 path, the 70 included, is MA-silent (startup
    providers-clear precedent)."""
    client, mock = ma_app
    row = await _track(client, "local", "z1", "Scrobble MA", artist="Ann", album="A")
    sid = song_id(row["id"])
    before = await _dump(client)
    await _assert_clean(client, mock, "/rest/scrobble", id=sid, submission="false")
    await _assert_clean(client, mock, "/rest/getNowPlaying")
    assert await _dump(client) == before  # byte-identical (invariant 2, fact 7)
    await _assert_clean(client, mock, "/rest/scrobble", id=sid, submission="true")
    failure = client.get("/rest/scrobble", params=_query(id="tr-999999"))
    assert failure.json()["subsonic-response"]["error"]["code"] == 70  # no insert
    assert mock.requests == []  # every step-3 path, incl. the 70, is MA-silent
    after = await _dump(client)
    counters = ("play_count", "last_played")
    for was, now in zip(before, after, strict=True):
        assert {k: v for k, v in now.items() if k not in counters} == {
            k: v for k, v in was.items() if k not in counters
        }
    (after_row,) = [r for r in after if r["id"] == row["id"]]
    assert after_row["play_count"] == 1 and STAR_SHAPE.match(after_row["last_played"])


# --- handler-owned auth gate: 40 (Step 3 methods) ------------------------------------


@pytest.mark.parametrize("method", ["scrobble", "getNowPlaying"])
async def test_annotation_step3_unauthenticated_40(client, method):
    """u/v/c valid, NO credential: 40 before any param check (the requests
    carry id/submission, so 40 is only producible by the gate); _fail's
    ok-ping control pins the route itself works authenticated."""
    await _track(client, "local", "g3", "Gated Three", artist="Ann", album="A")
    await _fail(client, f"/rest/{method}", 40, p=None, id="tr-1", submission="false")
    await _fail(client, f"/rest/{method}", 40, p="wrong-password", id="tr-1")


# =============================================================================
# R3 (review round 3) — ``starred`` rides every Child-producing handler
# (frozen unit-03 mandate: "U2's catalog Child gains starred here by reading
# the column"; OpenSubsonic reference responses show starred on song/
# searchResult2 Children). One starred + one unstarred song per album: the
# key appears ONLY on the starred Child's map, == its stored starred_at.
# =============================================================================


async def _seed_star_pair(client, item="p"):
    """Two songs in one album (same artist/album -> one album group): the
    first starred with stamp S2 (raw rewrite, so assertions are exact),
    the second never starred. Returns (starred_row, unstarred_row)."""
    star = await _track(client, "local", f"{item}1", "Pair Star", artist="Ann", album="Pair")
    plain = await _track(client, "local", f"{item}2", "Pair Plain", artist="Ann", album="Pair")
    await _ok(client, "/rest/star", id=song_id(star["id"]))
    await _stamp(client, star["id"], S2)
    return star, plain


async def test_r3_getalbum_child_carries_starred_stamp(client):
    """U2's catalog Child gains ``starred`` on getAlbum (the mandate's
    primary endpoint): the starred member's Child carries the stored stamp,
    the unstarred sibling's stays key-identical to U2."""
    star, plain = await _seed_star_pair(client)
    album_id = (await _ok(client, "/rest/getSong", id=song_id(star["id"])))["song"]["albumId"]
    result = (await _ok(client, "/rest/getAlbum", id=album_id))["album"]
    (child,) = [s for s in result["song"] if s["id"] == song_id(star["id"])]
    (sibling,) = [s for s in result["song"] if s["id"] == song_id(plain["id"])]
    assert child["starred"] == S2
    assert child["starred"] == (await _starred_row(client, star["id"]))["starred_at"]
    assert "starred" not in sibling


async def test_r3_getsong_child_carries_starred_stamp(client):
    star, plain = await _seed_star_pair(client)
    child = (await _ok(client, "/rest/getSong", id=song_id(star["id"])))["song"]
    sibling = (await _ok(client, "/rest/getSong", id=song_id(plain["id"])))["song"]
    assert child["starred"] == S2
    assert "starred" not in sibling


async def test_r3_getrandomsongs_children_carry_starred_stamp(client):
    """size=2 over exactly the two seeded rows draws both (no pool beyond
    them): the map rides the drawn starred Child, the unstarred one's keys
    stay U2's."""
    star, plain = await _seed_star_pair(client)
    result = (await _ok(client, "/rest/getRandomSongs", size="2"))["randomSongs"]
    by_id = {s["id"]: s for s in result["song"]}
    assert by_id[song_id(star["id"])]["starred"] == S2
    assert "starred" not in by_id[song_id(plain["id"])]


async def test_r3_getmusicdirectory_album_children_carry_starred(client):
    star, plain = await _seed_star_pair(client)
    album_id = (await _ok(client, "/rest/getSong", id=song_id(star["id"])))["song"]["albumId"]
    directory = (await _ok(client, "/rest/getMusicDirectory", id=album_id))["directory"]
    by_id = {c["id"]: c for c in directory["child"]}
    assert by_id[song_id(star["id"])]["starred"] == S2
    assert "starred" not in by_id[song_id(plain["id"])]


async def test_r3_search3_song_partition_carries_starred(client):
    """The song partition of search3 (and the search2 alias — same engine):
    the starred hit's Child carries the stamp, the unstarred hit's does
    not; the album/artist partitions (non-Child builders) gain nothing."""
    star, plain = await _seed_star_pair(client)
    result = (await _ok(client, "/rest/search3", query="Pair"))["searchResult3"]
    by_id = {s["id"]: s for s in result["song"]}
    assert by_id[song_id(star["id"])]["starred"] == S2
    assert "starred" not in by_id[song_id(plain["id"])]
    for album in result["album"]:
        assert "starred" not in album


async def test_r3_scrobble_submission_false_ring_child_carries_starred(client):
    """The submission=false ring Child rides the map too (the finding's
    list): the starred track's now-playing entry carries its stamp; the
    unstarred entry keeps U2's ring key set."""
    star, plain = await _seed_star_pair(client)
    await _ok(client, "/rest/scrobble", id=song_id(star["id"]), submission="false")
    await _ok(client, "/rest/scrobble", id=song_id(plain["id"]), submission="false")
    entries = (await _ok(client, "/rest/getNowPlaying"))["nowPlaying"]["entry"]
    by_id = {e["id"]: e for e in entries}
    assert by_id[song_id(star["id"])]["starred"] == S2
    assert "starred" not in by_id[song_id(plain["id"])]
