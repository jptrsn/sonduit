"""Playlist routes (subsonic-api unit-04-rest-playlists).

Pins the frozen playlist contract over HTTP (facts 6/8, D7): the fact-6
required set {id, name, songCount, duration, created, changed} with
``comment`` (""), ``owner`` (the credential's username), ``public`` false,
``coverArt`` iff the FIRST entry's own track carries ``artwork_url`` (never
searched deeper), and ``readonly`` = the truth of smart membership.
``getPlaylists`` owner-scopes (ORDER BY name), accepts a differently-cased
own ``username`` (casefold) and answers 50 for foreign ones (D3, no
adminRole); ``getPlaylist`` renders entries in position order as the U2
Child shape + ``starred`` + ``track`` (U4-P2: 0-based, the shared D7/SPA
shape) — byte-equal to the SAME track's getAlbum Child modulo ``track``
(cross-endpoint consistency; Children are built from the full tracks rows
via the album-view map, not the mb_*-less ``_ITEM_KEYS`` dicts). Smart
membership comes from the frozen compiler: entry order equals
``GET /api/playlists/{id}/items`` exactly, and a missing vs foreign id is
one byte-equal 70 (no existence leak, D6). Unauthenticated -> 40, zero MA
calls (NFR-1), ``tracks`` byte-identical (invariant 2).

Seeding/auth/ma_app idioms are the test_subsonic_catalog.py ones; playlists
are seeded through the REPOS (create_playlist — the (a) trigger path),
ratings/stars through the repositories primitives, smart rules through the
valid dict of test_playlist_repos.py (plus a sort).
"""

import pytest
from fastapi.testclient import TestClient

from app.db.playlists import create_playlist, get_playlist
from app.db.repositories import get_or_insert_track, set_starred, set_user_rating
from app.db.subsonic_credentials import upsert_bootstrap
from app.main import create_app
from app.subsonic.ids import cover_song_id, song_id
from tests.ma_fixtures import MockMA

USERNAME = "alice"
PASSWORD = "sesame"
KEY_A = "a" * 40
USER_ID = "default"

PLAYLIST_KEYS = {
    "id",
    "name",
    "comment",
    "owner",
    "public",
    "created",
    "changed",
    "songCount",
    "duration",
    "readonly",
}
# The U2 rich-Child key set (test_subsonic_catalog's CHILD_RICH_KEYS,
# restated locally per the per-file-idiom precedent of the U3 suite).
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

# The valid rules dict of test_playlist_repos.py, plus a sort (desc by
# title) so membership order contradicts insertion order with teeth.
SMART_RULES = {
    "logic": "ALL",
    "conditions": [{"field": "rating", "op": ">=", "value": 50}],
    "sort": {"field": "title", "direction": "desc"},
}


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


def _item(row):
    """The (a)-trigger payload naming an already-indexed track."""
    return {
        "provider": row["provider"],
        "provider_item_id": row["provider_item_id"],
        "title": row["title"],
    }


async def _create(client, name, *, user_id=USER_ID, items=None, **kwargs):
    return await create_playlist(client.app.state.db, user_id, name, items=items, **kwargs)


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
    assert mock.requests == [], path  # endpoint touched MA zero times
    return body


# --- criterion 1: static entries, position order, Child parity -----------------------


async def _seed_static(client):
    """Three rich members of album al-mb-mbPl. The tracks-row insertion
    order (p1, p3, p2) contradicts the membership positions (p1, p2, p3)
    so "entry == position order" has teeth against "entry == id order";
    p3 carries the NULL duration (SUM counts it as 0)."""
    p1 = await _track(
        client,
        "spotify",
        "pl-1",
        "One",
        artist="Echo",
        album="Greatest",
        duration=210,
        artwork_url="http://ma.test/img1",
        mb_track_id="mbt-p1",
        mb_album_id="mbPl",
        mb_artist_id="mbArP",
    )
    p3 = await _track(
        client,
        "spotify",
        "pl-3",
        "Three",
        artist="Echo",
        album="Greatest",
        mb_track_id="mbt-p3",
        mb_album_id="mbPl",
        mb_artist_id="mbArP",
    )
    p2 = await _track(
        client,
        "spotify",
        "pl-2",
        "Two",
        artist="Echo",
        album="Greatest",
        duration=100,
        artwork_url="http://ma.test/img2",
        mb_track_id="mbt-p2",
        mb_album_id="mbPl",
        mb_artist_id="mbArP",
    )
    await _set(client, p1["id"], play_count=7, last_played="2026-03-01T00:00:00.000000Z")
    await set_user_rating(client.app.state.db, p1["id"], USER_ID, 100)
    await set_starred(client.app.state.db, p2["id"], USER_ID, True)
    meta = await _create(client, "Mix", items=[_item(p1), _item(p2), _item(p3)])
    return meta, (p1, p2, p3)


async def test_get_playlist_static_entries_position_order_and_child_parity(client):
    meta, (p1, p2, p3) = await _seed_static(client)
    playlist = (await _ok(client, "/rest/getPlaylist", id=str(meta["id"])))["playlist"]
    assert playlist["songCount"] == 3
    assert playlist["duration"] == 310  # 210 + 100 + NULL counted as 0
    entry = playlist["entry"]
    assert [e["id"] for e in entry] == [song_id(p1["id"]), song_id(p2["id"]), song_id(p3["id"])]
    assert p1["id"] < p3["id"] < p2["id"]  # the pin has teeth (id order != position)
    assert [e["track"] for e in entry] == [0, 1, 2]  # U4-P2: 0-based position
    assert "starred" in entry[1]  # the starred member (p2)
    assert "starred" not in entry[0] and "starred" not in entry[2]
    # Exact U2 Child key sets (+track; +starred on the starred member).
    assert set(entry[0]) == CHILD_RICH_KEYS | {"track"}  # p1 fully rich
    assert set(entry[1]) == (CHILD_RICH_KEYS - {"userRating", "played"}) | {
        "track",
        "starred",
    }
    assert set(entry[2]) == (CHILD_RICH_KEYS - {"duration", "coverArt", "userRating", "played"}) | {
        "track"
    }
    # Cross-endpoint consistency: each entry is byte-equal to the SAME
    # track's getAlbum child modulo `track` (one builder, the fetch_albums
    # map — the mb_* KeyError trap pinned by construction).
    album = (await _ok(client, "/rest/getAlbum", id="al-mb-mbPl"))["album"]
    by_id = {s["id"]: s for s in album["song"]}
    for e in entry:
        assert {k: v for k, v in e.items() if k != "track"} == by_id[e["id"]]


# --- criterion 2: smart membership is the frozen compiler's --------------------------


async def test_get_playlist_smart_entries_equal_spa_items_and_readonly(client):
    a = await _track(client, "local", "s1", "Alpha", duration=20)
    await _track(client, "local", "s2", "Beta")  # unrated -> excluded by rating >= 50
    c = await _track(client, "local", "s3", "Gamma", duration=30, artwork_url="http://ma.test/g")
    db = client.app.state.db
    await set_user_rating(db, a["id"], USER_ID, 60)
    await set_user_rating(db, c["id"], USER_ID, 100)
    meta = await _create(client, "Smart Mix", is_smart=True, rules=SMART_RULES)
    playlist = (await _ok(client, "/rest/getPlaylist", id=str(meta["id"])))["playlist"]
    assert playlist["readonly"] is True
    assert playlist["songCount"] == 2
    assert playlist["duration"] == 50  # compiler rows: 30 + 20
    assert playlist["coverArt"] == cover_song_id(c["id"])  # FIRST entry's (Gamma)
    entry = playlist["entry"]
    # Frozen compiler order (title DESC), not insertion order.
    assert [e["title"] for e in entry] == ["Gamma", "Alpha"]
    spa = client.get(f"/api/playlists/{meta['id']}/items", headers={"X-Remote-User-Id": USER_ID})
    assert spa.status_code == 200
    items = spa.json()
    assert [e["id"] for e in entry] == [song_id(item["id"]) for item in items]
    assert [e["track"] for e in entry] == [item["position"] for item in items]
    # The list handler's smart branch (compile_items rows for duration and
    # first-entry coverArt) answers the byte-equal payload.
    listed = (await _ok(client, "/rest/getPlaylists"))["playlists"]["playlist"]
    assert listed[0] == {k: v for k, v in playlist.items() if k != "entry"}


# --- criterion 3: payload pins ---------------------------------------------------------


async def test_playlist_payload_exact_key_set_and_values(client):
    # First entry (stored position 0) carries artwork -> coverArt is its
    # ca-tr-; a later member's artwork must NOT leak (no deeper search).
    first = await _track(
        client,
        "local",
        "pp-1",
        "Covered",
        album="Pin",
        duration=11,
        artwork_url="http://ma.test/p1",
    )
    await _track(
        client, "local", "pp-2", "Deeper Art", album="Pin", artwork_url="http://ma.test/p2"
    )
    meta = await _create(
        client,
        "Pins",
        items=[
            _item(first),
            {"provider": "local", "provider_item_id": "pp-2", "title": "Deeper Art"},
        ],
    )
    stored = await get_playlist(client.app.state.db, USER_ID, meta["id"])
    listed = (await _ok(client, "/rest/getPlaylists"))["playlists"]["playlist"][0]
    detail = (await _ok(client, "/rest/getPlaylist", id=str(meta["id"])))["playlist"]
    for playlist, extra in ((listed, set()), (detail, {"entry"})):
        assert set(playlist) == PLAYLIST_KEYS | {"coverArt"} | extra
        assert playlist["id"] == str(meta["id"])
        assert playlist["name"] == "Pins"
        assert playlist["comment"] == ""
        assert playlist["owner"] == USERNAME
        assert playlist["public"] is False
        assert playlist["created"] == stored["created_at"]
        assert playlist["changed"] == stored["updated_at"]
        assert playlist["songCount"] == 2
        assert playlist["duration"] == 11  # NULL member counts 0
        assert playlist["coverArt"] == cover_song_id(first["id"])
        assert isinstance(playlist["readonly"], bool) and playlist["readonly"] is False


async def test_playlist_cover_art_absent_when_first_entry_unarted(client):
    plain = await _track(client, "local", "np-1", "Plain", album="NoCover")
    arted = await _track(
        client, "local", "np-2", "Arted", album="NoCover", artwork_url="http://ma.test/n2"
    )
    meta = await _create(client, "NoCover", items=[_item(plain), _item(arted)])
    listed = (await _ok(client, "/rest/getPlaylists"))["playlists"]["playlist"][0]
    detail = (await _ok(client, "/rest/getPlaylist", id=str(meta["id"])))["playlist"]
    for playlist, extra in ((listed, set()), (detail, {"entry"})):
        assert set(playlist) == PLAYLIST_KEYS | extra  # later member's artwork does not qualify
        assert "coverArt" not in playlist


# --- criterion 4: getPlaylists owner scoping + username --------------------------------


async def test_get_playlists_owner_scoped_order_and_username(client):
    await _create(client, "Zeta", user_id="bob")  # foreign: invisible (D6)
    await _create(client, "Zebra", user_id="bob")
    mine_b = await _create(client, "Mine B")
    mine_a = await _create(client, "Mine A")
    body = await _ok(client, "/rest/getPlaylists")
    listed = body["playlists"]["playlist"]
    assert [pl["id"] for pl in listed] == [str(mine_a["id"]), str(mine_b["id"])]  # ORDER BY name
    assert all(pl["owner"] == USERNAME for pl in listed)
    wrong_case = await _ok(client, "/rest/getPlaylists", username="ALIce")
    assert wrong_case["playlists"] == body["playlists"]  # casefold: own, not foreign
    await _fail(client, "/rest/getPlaylists", 50, username="bob")  # no adminRole (D3)


# --- criterion 5: 70 byte-equal, no existence leak -------------------------------------


async def test_get_playlist_unknown_and_foreign_are_byte_equal_70(client):
    mine = await _create(client, "Mine")
    foreign = await _create(client, "Foreign", user_id="bob")
    await _seed(client)
    control = client.get("/rest/getPlaylist", params=_query(id=str(mine["id"])))
    assert control.json()["subsonic-response"]["status"] == "ok"  # two-claim control
    unknown = client.get("/rest/getPlaylist", params=_query(id=str(999_999)))
    foreign_response = client.get("/rest/getPlaylist", params=_query(id=str(foreign["id"])))
    unknown_body = unknown.json()["subsonic-response"]
    foreign_body = foreign_response.json()["subsonic-response"]
    assert unknown_body["status"] == foreign_body["status"] == "failed"
    assert unknown_body["error"]["code"] == foreign_body["error"]["code"] == 70
    assert unknown_body == foreign_body  # byte-equal: no existence leak (D6)


async def test_get_playlist_malformed_id_and_missing_param(client):
    await _create(client, "Mine")
    await _fail(client, "/rest/getPlaylist", 10, id=None)  # require -> 10
    await _fail(client, "/rest/getPlaylist", 70, id="tr-1")  # foreign id shape (parse_song_id)
    await _fail(client, "/rest/getPlaylist", 70, id="-1")
    await _fail(client, "/rest/getPlaylist", 70, id="١٢")  # non-ASCII digits


# --- criterion 6: unauthenticated 40 ----------------------------------------------------


async def test_playlist_routes_unauthenticated_40(client):
    await _create(client, "Mine")
    await _fail(client, "/rest/getPlaylists", 40, p=None)
    await _fail(client, "/rest/getPlaylist", 40, p=None, id="1")


# --- criterion 7: zero MA + read-only tracks ---------------------------------------------


async def test_playlist_routes_touch_no_ma_and_leave_tracks_untouched(ma_app):
    client, mock = ma_app
    row = await _track(client, "spotify", "zm-1", "Zero", album="Z", duration=42)
    await _create(client, "Zero MA", items=[_item(row)])
    before = await _dump(client)
    await _assert_clean(client, mock, "/rest/getPlaylists")
    body = await _assert_clean(client, mock, "/rest/getPlaylist", id="1")
    assert body["playlist"]["songCount"] == 1  # the route really served the seeded row
    assert await _dump(client) == before  # byte-identical rows pre/post
