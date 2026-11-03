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

Round-1 review pins: ``SONG_PAYLOAD_KEYS`` is the repo's ``ADD_ITEM_KEYS``
(the hand-copy cannot drift); the write trio's ``require`` gates answer 10 for
a missing ``playlistId`` and 70 for a malformed one; a BLANK ``username`` is a
present-but-foreign username (50, not "absent"); a repeated
``songIndexToRemove`` removes its track ONCE; and ``getPlaylists`` answers
duration/coverArt from the pinned SQL/compiler with a ``get_items`` decoy in
place (the no-N+1 boundary).
"""

import pytest
from fastapi.testclient import TestClient

from app.db import playlists as playlist_repo
from app.db.playlists import (
    PlaylistKindError,
    create_playlist,
    get_items,
    get_playlist,
    remove_item,
)
from app.db.repositories import get_or_insert_track, set_starred, set_user_rating
from app.db.subsonic_credentials import upsert_bootstrap
from app.main import create_app
from app.subsonic.envelope import SubsonicError
from app.subsonic.ids import cover_song_id, song_id
from app.subsonic.playlists_api import SONG_PAYLOAD_KEYS, _parse_playlist_id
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


# --- the (a)-trigger projection IS the repo's key set (the hand-copy cannot drift) ------


def test_song_payload_keys_equal_the_repo_add_item_keys():
    # SONG_PAYLOAD_KEYS is a hand-ordered tuple mirroring the repo's frozenset
    # (the ORDER is what makes a song payload deterministic; the SET must stay
    # equal, or create/update silently drops or invents a trigger-(a) field
    # against _validate_item_payload's unknown-field rejection).
    assert set(SONG_PAYLOAD_KEYS) == set(playlist_repo.ADD_ITEM_KEYS)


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


async def test_get_playlists_blank_username_is_50(client):
    # ``require``-style blank-means-absent does NOT apply here: ``username`` is
    # optional, so a BLANK one is a presented (empty) username — not own, so
    # the D3 branch answers 50 exactly like a foreign one.
    await _create(client, "Mine")
    body = await _ok(client, "/rest/getPlaylists")  # absent-username control
    assert [pl["name"] for pl in body["playlists"]["playlist"]] == ["Mine"]
    await _fail(client, "/rest/getPlaylists", 50, username="")


async def test_get_playlists_never_materializes_items_through_get_items(client, monkeypatch):
    # The documented deviation's boundary (the no-N+1 pin): the list handler
    # takes duration/coverArt from the pinned SUM/LIMIT-1 SQL (static) and the
    # frozen compiler (smart) — NEVER a per-playlist ``get_items``. The decoy
    # makes any such call explode instead of merely going uncounted; the
    # payloads below are byte-equal to the get_items-backed getPlaylist
    # captured BEFORE the patch, so the list path is pinned CORRECT and
    # item-free at once. Local to this test (monkeypatch undoes it at teardown).
    first = await _track(
        client,
        "local",
        "nn-1",
        "First",
        album="NoN",
        duration=40,
        artwork_url="http://ma.test/n1",
    )
    second = await _track(client, "local", "nn-2", "Second", album="NoN", duration=5)
    static_meta = await _create(client, "A Static", items=[_item(first), _item(second)])
    rated = await _track(
        client,
        "local",
        "nn-3",
        "Rated",
        album="NoN",
        duration=7,
        artwork_url="http://ma.test/n3",
    )
    await set_user_rating(client.app.state.db, rated["id"], USER_ID, 90)
    await _track(client, "local", "nn-4", "Unrated", album="NoN", duration=999)
    smart_meta = await _create(client, "Smart", is_smart=True, rules=SMART_RULES)
    by_id = {}
    for meta in (static_meta, smart_meta):
        detail = (await _ok(client, "/rest/getPlaylist", id=str(meta["id"])))["playlist"]
        by_id[str(meta["id"])] = {k: v for k, v in detail.items() if k != "entry"}

    def _decoy(*args, **kwargs):
        raise AssertionError("getPlaylists must not call get_items (no per-playlist N+1)")

    monkeypatch.setattr(playlist_repo, "get_items", _decoy)
    listed = (await _ok(client, "/rest/getPlaylists"))["playlists"]["playlist"]
    assert [pl["id"] for pl in listed] == [str(static_meta["id"]), str(smart_meta["id"])]
    for pl in listed:
        assert pl == by_id[pl["id"]]  # duration/coverArt from the pinned SQL/compiler
    static_pl, smart_pl = listed
    assert (static_pl["duration"], static_pl["songCount"]) == (45, 2)
    assert static_pl["coverArt"] == cover_song_id(first["id"])  # first stored member's
    assert (smart_pl["duration"], smart_pl["songCount"]) == (7, 1)  # compiler rows only
    assert smart_pl["coverArt"] == cover_song_id(rated["id"])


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
    # Round-2 teeth: int("١٢") == 12 and nothing here is seeded at playlist
    # id 12, so the HTTP 70 cannot tell the isascii guard from an
    # isdigit()-only one — assert the guard directly (ok control: the ASCII
    # form parses).
    assert _parse_playlist_id("12") == 12
    with pytest.raises(SubsonicError) as excinfo:
        _parse_playlist_id("١٢")
    assert excinfo.value.code == 70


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


# ======================= Step 2: the write trio (U4-P3/P4/P5) =========================


def _query_list(extra):
    """Auth pairs PLUS a list of (key, value) tuples — the only way requests
    sends REPEATED params (songId*/songIndexToRemove*)."""
    base = {"v": "1.16.1", "c": "test", "u": USERNAME, "p": PASSWORD}
    return [(k, v) for k, v in base.items()] + extra


async def _ok_multi(client, path, extra):
    await _seed(client)
    response = client.get(path, params=_query_list(extra))
    assert response.status_code == 200, response.status_code
    body = response.json()["subsonic-response"]
    assert body["status"] == "ok", body
    return body


async def _fail_multi(client, path, code, extra):
    await _seed(client)
    control = client.get("/rest/ping", params=_query())
    assert control.json()["subsonic-response"]["status"] == "ok"  # two-claim control
    response = client.get(path, params=_query_list(extra))
    assert response.status_code == 200
    body = response.json()["subsonic-response"]
    assert body["status"] == "failed"
    assert body["error"]["code"] == code, body["error"]
    return body


async def _playlist_count(client):
    return int(await client.app.state.db.scalar("SELECT COUNT(*) FROM playlists") or 0)


async def _playlist_row(client, playlist_id):
    return await client.app.state.db.query("SELECT * FROM playlists WHERE id = ?", (playlist_id,))


async def _member_rows(client, playlist_id):
    return await client.app.state.db.query(
        "SELECT * FROM playlist_items WHERE playlist_id = ? ORDER BY position", (playlist_id,)
    )


# --- criterion 3: create trigger (a) + invariant 3 (date_added exactly once) ---------


async def test_create_playlist_lazy_inserts_members_and_readd_is_noop(client):
    a = await _track(client, "local", "x-1", "Xy", duration=12)
    b = await _track(client, "spotify", "x-2", "Why", duration=8)
    body = await _ok_multi(
        client,
        "/rest/createPlaylist",
        [("name", "Lazy"), ("songId", song_id(a["id"])), ("songId", song_id(b["id"]))],
    )
    playlist = body["playlist"]
    assert set(playlist) == PLAYLIST_KEYS | {"entry"}  # 1.14 create-returns-playlist
    assert playlist["name"] == "Lazy"
    assert playlist["songCount"] == 2
    assert playlist["duration"] == 20
    assert [e["id"] for e in playlist["entry"]] == [song_id(a["id"]), song_id(b["id"])]
    assert [e["track"] for e in playlist["entry"]] == [0, 1]
    meta = await get_playlist(client.app.state.db, USER_ID, int(playlist["id"]))
    items = await get_items(client.app.state.db, USER_ID, meta)
    assert [it["id"] for it in items] == [a["id"], b["id"]]  # membership rows exist
    tracks_before = await _dump(client)
    added = {r["id"]: r["date_added"] for r in tracks_before}
    assert added[a["id"]] is not None
    # Invariant 3: re-adding an existing member (the repo no-op) reuses the
    # lazy-inserted row unchanged — date_added never restamped, the whole
    # tracks dump byte-equal across the re-add.
    updated = (
        await _ok_multi(
            client,
            "/rest/updatePlaylist",
            [("playlistId", playlist["id"]), ("songIdToAdd", song_id(a["id"]))],
        )
    )["playlist"]
    assert updated["songCount"] == 2
    after = await _dump(client)
    assert after == tracks_before
    assert {r["id"]: r["date_added"] for r in after} == added


# --- create validation -----------------------------------------------------------------


async def test_create_playlist_name_and_songid_validation(client):
    a = await _track(client, "local", "v-1", "Vee", duration=4)
    await _fail(client, "/rest/createPlaylist", 10)  # name required
    body = await _fail(client, "/rest/createPlaylist", 0, name="   ")  # repo ValueError
    assert body["error"]["message"] == "name must be a non-empty string"  # verbatim
    body = await _fail(client, "/rest/createPlaylist", 0, name="x" * 201)
    assert body["error"]["message"] == "name must be 1-200 characters"  # verbatim
    before = await _playlist_count(client)
    await _fail(client, "/rest/createPlaylist", 70, name="Bad", songId="7")  # malformed
    await _fail(client, "/rest/createPlaylist", 70, name="Ghost", songId=song_id(999_999))
    # Validate-first pin: a MID-LIST miss (valid + unknown) creates NOTHING.
    await _fail_multi(
        client,
        "/rest/createPlaylist",
        70,
        [("name", "Half"), ("songId", song_id(a["id"])), ("songId", song_id(999_999))],
    )
    assert await _playlist_count(client) == before  # no playlist, no partial state
    # Duplicate songIds dedup first-wins (the repo's (provider, item) rule).
    body = await _ok_multi(
        client,
        "/rest/createPlaylist",
        [("name", "Dupes"), ("songId", song_id(a["id"])), ("songId", song_id(a["id"]))],
    )
    assert body["playlist"]["songCount"] == 1
    assert [e["id"] for e in body["playlist"]["entry"]] == [song_id(a["id"])]
    # Same provider_item_id under a DIFFERENT provider is a distinct row —
    # the repo dedups by (provider, provider_item_id), never item alone.
    twin = await _track(client, "qobuz", "v-1", "Vee Too", duration=6)
    body = await _ok_multi(
        client,
        "/rest/createPlaylist",
        [("name", "Twins"), ("songId", song_id(a["id"])), ("songId", song_id(twin["id"]))],
    )
    assert body["playlist"]["songCount"] == 2
    # No songId at all -> the empty playlist (songCount 0, duration 0, []).
    body = await _ok(client, "/rest/createPlaylist", name="Empty")
    assert body["playlist"]["songCount"] == 0
    assert body["playlist"]["duration"] == 0
    assert body["playlist"]["entry"] == []


# --- criterion 4: removals resolve against the ORIGINAL positions ---------------------


async def _seed_order(client):
    a = await _track(client, "local", "uo-a", "Ay", duration=10)
    b = await _track(client, "local", "uo-b", "Bee", duration=20)
    c = await _track(client, "local", "uo-c", "Cee", duration=30)
    d = await _track(client, "local", "uo-d", "Dee", duration=40)
    meta = await _create(client, "Order", items=[_item(a), _item(b), _item(c)])
    return meta, (a, b, c, d)


async def test_update_playlist_removals_hit_original_positions_then_add(client):
    meta, (a, b, c, d) = await _seed_order(client)
    tracks_before = await _dump(client)  # D is pre-indexed: membership-only moves
    body = await _ok_multi(
        client,
        "/rest/updatePlaylist",
        [
            ("playlistId", str(meta["id"])),
            ("songIndexToRemove", "1"),
            ("songIndexToRemove", "0"),
            ("songIdToAdd", song_id(d["id"])),
        ],
    )
    playlist = body["playlist"]
    # The spec criterion: 1&0 remove ORIGINAL positions 1 and 0 (Bee, Ay) —
    # an ascending live-index implementation would remove Ay, then Cee from
    # the shifted [Bee, Cee], answering [Bee, Dee] instead.
    assert [e["title"] for e in playlist["entry"]] == ["Cee", "Dee"]
    assert [e["id"] for e in playlist["entry"]] == [song_id(c["id"]), song_id(d["id"])]
    assert [e["track"] for e in playlist["entry"]] == [0, 1]  # dense after removals+add
    assert playlist["songCount"] == 2
    assert playlist["duration"] == 70
    items = await _items(client, meta["id"])
    assert [it["id"] for it in items] == [c["id"], d["id"]]
    assert [it["position"] for it in items] == [0, 1]
    # Response entries == post-state (the getPlaylist byte-equal shared builder).
    detail = (await _ok(client, "/rest/getPlaylist", id=str(meta["id"])))["playlist"]
    assert detail == playlist
    assert await _dump(client) == tracks_before  # invariant 2: membership-only writes


async def _items(client, playlist_id):
    meta = await get_playlist(client.app.state.db, USER_ID, playlist_id)
    assert meta is not None
    return await get_items(client.app.state.db, USER_ID, meta)


async def test_update_playlist_duplicate_song_index_to_remove_removes_once(client):
    # A repeated index is one removal, not two: ``_resolve_removals`` keys its
    # resolution by TRACK, so ``1&1`` collapses to the single track at original
    # position 1 and the second remove_item never fires (a second one would
    # raise PlaylistItemNotFound -> 70, since that track is already gone).
    meta, (a, _b, c, _d) = await _seed_order(client)
    body = await _ok_multi(
        client,
        "/rest/updatePlaylist",
        [
            ("playlistId", str(meta["id"])),
            ("songIndexToRemove", "1"),
            ("songIndexToRemove", "1"),
        ],
    )
    playlist = body["playlist"]
    assert [e["title"] for e in playlist["entry"]] == ["Ay", "Cee"]
    assert [e["id"] for e in playlist["entry"]] == [song_id(a["id"]), song_id(c["id"])]
    assert [e["track"] for e in playlist["entry"]] == [0, 1]  # dense over the two survivors
    assert playlist["songCount"] == 2
    assert playlist["duration"] == 40  # 10 + 30 (Bee counted out once)
    items = await _items(client, meta["id"])
    assert [it["id"] for it in items] == [a["id"], c["id"]]
    assert [it["position"] for it in items] == [0, 1]
    assert (await _ok(client, "/rest/getPlaylist", id=str(meta["id"])))["playlist"] == playlist


# --- update errors ---------------------------------------------------------------------


async def test_update_playlist_index_errors_are_70_validate_first(client):
    meta, (_a, _b, _c, _d) = await _seed_order(client)
    members = await _member_rows(client, meta["id"])
    row = await _playlist_row(client, meta["id"])
    await _fail(
        client, "/rest/updatePlaylist", 70, playlistId=str(meta["id"]), songIndexToRemove="5"
    )
    await _fail(
        client, "/rest/updatePlaylist", 70, playlistId=str(meta["id"]), songIndexToRemove="-1"
    )
    await _fail(
        client, "/rest/updatePlaylist", 70, playlistId=str(meta["id"]), songIndexToRemove="abc"
    )
    await _fail(
        client, "/rest/updatePlaylist", 70, playlistId=str(meta["id"]), songIndexToRemove="١٢"
    )
    # Mid-list mix [valid, out-of-range]: ALL indices resolve before the
    # first remove_item — the valid member (Bee) is still there.
    await _fail_multi(
        client,
        "/rest/updatePlaylist",
        70,
        [("playlistId", str(meta["id"])), ("songIndexToRemove", "1"), ("songIndexToRemove", "999")],
    )
    assert await _member_rows(client, meta["id"]) == members
    assert await _playlist_row(client, meta["id"]) == row  # no repo call touched it
    # Unknown songIdToAdd mix: 70 BEFORE any add — the valid id is not added.
    d = await _track(client, "local", "uo-e", "Eee", duration=5)
    await _fail_multi(
        client,
        "/rest/updatePlaylist",
        70,
        [
            ("playlistId", str(meta["id"])),
            ("songIdToAdd", song_id(d["id"])),
            ("songIdToAdd", song_id(999_999)),
        ],
    )
    assert await _member_rows(client, meta["id"]) == members
    assert await _playlist_row(client, meta["id"]) == row


async def test_update_playlist_missing_playlist_id_is_10_with_ok_update_control(client):
    # updatePlaylist's own require-gate (the deletePlaylist/getPlaylist 10-pins
    # don't cover it): a MISSING playlistId is error 10, never a parse 70 or a
    # repo call. Same-test control (two-claim): the route answers a well-formed
    # update, so the 10 below is the missing param and not a broken harness.
    meta, _ = await _seed_order(client)
    body = await _ok(client, "/rest/updatePlaylist", playlistId=str(meta["id"]), name="Renamed")
    assert body["playlist"]["name"] == "Renamed"
    before = await _member_rows(client, meta["id"])
    await _fail(client, "/rest/updatePlaylist", 10)  # playlistId absent -> require -> 10
    assert await _member_rows(client, meta["id"]) == before  # nothing was written


async def test_update_playlist_malformed_playlist_id_is_70(client):
    # Mirrors the deletePlaylist malformed pin (and getPlaylist's): the foreign
    # ``tr-`` shape is a WRONG id (70), not a malformed request — and it is
    # refused before the owner check leaves any trace.
    meta, _ = await _seed_order(client)
    row = await _playlist_row(client, meta["id"])
    members = await _member_rows(client, meta["id"])
    await _fail(client, "/rest/updatePlaylist", 70, playlistId="tr-1")
    await _fail(client, "/rest/updatePlaylist", 70, playlistId="-1")
    await _fail(client, "/rest/updatePlaylist", 70, playlistId="١٢")  # non-ASCII digits
    # Round-2 teeth (same trap as getPlaylist's id pin): int("١٢") == 12 and
    # no playlist exists at 12 here, so the HTTP 70 is equally answered by an
    # isdigit()-only guard — assert the shared guard directly (ok control).
    assert _parse_playlist_id("12") == 12
    with pytest.raises(SubsonicError) as excinfo:
        _parse_playlist_id("١٢")
    assert excinfo.value.code == 70
    assert await _playlist_row(client, meta["id"]) == row
    assert await _member_rows(client, meta["id"]) == members


async def test_update_playlist_missing_and_foreign_are_byte_equal_70(client):
    mine, _ = await _seed_order(client)
    foreign = await _create(client, "Foreign", user_id="bob")
    await _seed(client)
    control = client.get("/rest/updatePlaylist", params=_query(playlistId=str(mine["id"])))
    assert control.json()["subsonic-response"]["status"] == "ok"  # two-claim control
    unknown = client.get("/rest/updatePlaylist", params=_query(playlistId="999999"))
    foreign_response = client.get(
        "/rest/updatePlaylist", params=_query(playlistId=str(foreign["id"]))
    )
    unknown_body = unknown.json()["subsonic-response"]
    foreign_body = foreign_response.json()["subsonic-response"]
    assert unknown_body["status"] == foreign_body["status"] == "failed"
    assert unknown_body["error"]["code"] == foreign_body["error"]["code"] == 70
    assert unknown_body == foreign_body  # no existence leak (D6)


async def test_update_playlist_smart_refused_up_front_with_state_untouched(client):
    x = await _track(client, "local", "us-1", "Ex", duration=5)
    await set_user_rating(client.app.state.db, x["id"], USER_ID, 80)
    meta = await _create(client, "Smart", is_smart=True, rules=SMART_RULES)
    row = await _playlist_row(client, meta["id"])
    body = await _fail_multi(
        client,
        "/rest/updatePlaylist",
        0,
        [
            ("playlistId", str(meta["id"])),
            ("name", "Renamed"),
            ("comment", "c"),
            ("public", "true"),
            ("songIdToAdd", song_id(x["id"])),
            ("songIndexToRemove", "0"),
        ],
    )
    assert "smart_playlist_readonly" in body["error"]["message"]  # error_type carried
    # The upfront refusal ran before ANY repo mutation: name and updated_at
    # (and every other column) byte-identical; no membership rows exist or
    # appeared (a smart membership is a computed view).
    assert await _playlist_row(client, meta["id"]) == row
    assert await _member_rows(client, meta["id"]) == []
    # The spec-demanded repo assertion: remove_item on smart raises
    # PlaylistKindError carrying the error_type the call site maps to 0.
    with pytest.raises(PlaylistKindError) as excinfo:
        await remove_item(client.app.state.db, USER_ID, meta["id"], x["id"])
    assert excinfo.value.error_type == "smart_playlist_readonly"


async def test_update_playlist_rename_and_invalid_name(client):
    meta, (_a, _b, _c, d) = await _seed_order(client)
    body = await _ok(client, "/rest/updatePlaylist", playlistId=str(meta["id"]), name="Renamed")
    assert body["playlist"]["name"] == "Renamed"
    rows = await _playlist_row(client, meta["id"])
    assert rows[0]["name"] == "Renamed"
    # Invalid name ABORTS FIRST (rename is the first mutation): 0 verbatim,
    # and the combined songIdToAdd is absent afterwards.
    members = await _member_rows(client, meta["id"])
    body = await _fail(
        client,
        "/rest/updatePlaylist",
        0,
        playlistId=str(meta["id"]),
        name="   ",
        songIdToAdd=song_id(d["id"]),
    )
    assert body["error"]["message"] == "name must be a non-empty string"  # verbatim
    assert await _member_rows(client, meta["id"]) == members
    rows = await _playlist_row(client, meta["id"])
    assert rows[0]["name"] == "Renamed"  # the failed request changed nothing else


# --- criterion 7: comment/public are accepted-IGNORED (no repo call) -------------------


async def test_update_playlist_comment_and_public_are_no_ops(client):
    meta, (_a, _b, _c, _d) = await _seed_order(client)
    row = await _playlist_row(client, meta["id"])
    members = await _member_rows(client, meta["id"])
    body = await _ok(
        client, "/rest/updatePlaylist", playlistId=str(meta["id"]), comment="x", public="true"
    )
    assert body["playlist"]["comment"] == ""  # the fact-6 payload is untouched too
    assert body["playlist"]["public"] is False
    # NO repo call touched the row: byte-identical ALL columns, updated_at
    # included (a mutation would have re-stamped it).
    assert await _playlist_row(client, meta["id"]) == row
    assert await _member_rows(client, meta["id"]) == members


# --- criterion 6: delete cascades memberships, tracks survive --------------------------


async def test_delete_playlist_missing_playlist_id_is_10_with_ok_delete_control(client):
    # deletePlaylist's require-gate is its own (the update/get pins don't cover
    # it): no playlistId is error 10 — and it deletes nothing. Same-test
    # control (two-claim): a well-formed delete of another playlist succeeds.
    doomed = await _create(client, "Doomed")
    other = await _create(client, "Other")
    await _seed(client)
    response = client.get("/rest/deletePlaylist", params=_query(playlistId=str(other["id"])))
    assert response.json()["subsonic-response"]["status"] == "ok"
    assert await get_playlist(client.app.state.db, USER_ID, other["id"]) is None
    await _fail(client, "/rest/deletePlaylist", 10)  # playlistId absent -> require -> 10
    assert await get_playlist(client.app.state.db, USER_ID, doomed["id"]) is not None


async def test_delete_playlist_empty_success_cascade_and_no_existence_leak(client):
    a = await _track(client, "local", "dp-a", "Keep", duration=8)
    b = await _track(client, "local", "dp-b", "Also Keep", duration=9)
    meta = await _create(client, "Doomed", items=[_item(a), _item(b)])
    foreign = await _create(client, "Foreign", user_id="bob")
    tracks_before = await _dump(client)
    await _seed(client)
    control = client.get("/rest/ping", params=_query())
    assert control.json()["subsonic-response"]["status"] == "ok"  # two-claim control
    response = client.get("/rest/deletePlaylist", params=_query(playlistId=str(meta["id"])))
    assert response.status_code == 200
    body = response.json()["subsonic-response"]
    assert body["status"] == "ok"
    # Exact envelope key set: the empty success carries no payload keys.
    assert set(body) == {"status", "version", "type", "serverVersion", "openSubsonic", "serverUrl"}
    assert await get_playlist(client.app.state.db, USER_ID, meta["id"]) is None
    assert await _member_rows(client, meta["id"]) == []  # memberships cascade with the row
    assert await _dump(client) == tracks_before  # tracks rows SURVIVE (invariant 2)
    # Missing (already deleted) vs foreign: one byte-equal 70 (no leak).
    missing = client.get("/rest/deletePlaylist", params=_query(playlistId=str(meta["id"])))
    foreign_response = client.get(
        "/rest/deletePlaylist", params=_query(playlistId=str(foreign["id"]))
    )
    missing_body = missing.json()["subsonic-response"]
    foreign_body = foreign_response.json()["subsonic-response"]
    assert missing_body["status"] == foreign_body["status"] == "failed"
    assert missing_body["error"]["code"] == foreign_body["error"]["code"] == 70
    assert missing_body == foreign_body
    await _fail(client, "/rest/deletePlaylist", 70, playlistId="tr-1")  # malformed shape
    assert await _dump(client) == tracks_before  # every 70 left tracks byte-identical


# --- auth gate + zero MA ----------------------------------------------------------------


async def test_write_routes_unauthenticated_40_create_writes_nothing(client):
    before = await _playlist_count(client)
    await _fail(client, "/rest/createPlaylist", 40, p=None, name="Nope", songId=song_id(1))
    mine = await _create(client, "Mine")
    await _fail(client, "/rest/updatePlaylist", 40, p=None, playlistId=str(mine["id"]), name="Nope")
    await _fail(client, "/rest/deletePlaylist", 40, p=None, playlistId=str(mine["id"]))
    assert await _playlist_count(client) == before + 1  # only the seeded "Mine" exists


async def test_write_routes_touch_no_ma(ma_app):
    client, mock = ma_app
    a = await _track(client, "local", "zm-a", "Zed", duration=9)
    b = await _track(client, "local", "zm-b", "Wun", duration=6)
    body = await _ok_multi(
        client,
        "/rest/createPlaylist",
        [("name", "Zero"), ("songId", song_id(a["id"])), ("songId", song_id(b["id"]))],
    )
    pid = body["playlist"]["id"]
    assert mock.requests == []  # create: MA zero
    tracks_before = await _dump(client)
    await _ok_multi(
        client,
        "/rest/updatePlaylist",
        [
            ("playlistId", pid),
            ("songIndexToRemove", "0"),
            ("songIndexToRemove", "1"),
            ("songIdToAdd", song_id(a["id"])),
            ("songIdToAdd", song_id(b["id"])),
        ],
    )
    assert mock.requests == []  # update: MA zero
    assert await _dump(client) == tracks_before  # existing rows: no rewrite
    await _ok(client, "/rest/deletePlaylist", playlistId=pid)
    assert mock.requests == []  # delete: MA zero
    assert await _dump(client) == tracks_before  # tracks survive the cascade


# =================== Round-2 review pins =================================


# --- F1: one duration cast at the payload choke point (list == detail, int) -----------


async def test_playlist_duration_is_one_int_when_a_member_duration_is_a_float(client):
    # Round-2 F1: MA media_duration floats flow through the trigger-(a)
    # insertion untouched (the INTEGER-affinity column stores REAL when a
    # float arrives), and the OpenSubsonic playlist table types ``duration``
    # as int. Members {10.5, 5} sum to 15.5 on BOTH paths, so the cast must
    # live at the single ``_playlist`` choke point: list and detail answer the
    # byte-equal payload AND the int 15 — never list=15 (int), detail=15.5.
    half = await _track(client, "local", "fd-1", "Half", album="Floats", duration=10.5)
    assert isinstance(half["duration"], float)  # round-trips as REAL (not coerced)
    whole = await _track(client, "local", "fd-2", "Whole", album="Floats", duration=5)
    meta = await _create(client, "Floats", items=[_item(half), _item(whole)])
    listed = (await _ok(client, "/rest/getPlaylists"))["playlists"]["playlist"][0]
    detail = (await _ok(client, "/rest/getPlaylist", id=str(meta["id"])))["playlist"]
    assert isinstance(half["duration"], float)  # still REAL in the row post-seeding
    assert listed["duration"] == detail["duration"]  # the list-vs-detail equality
    assert isinstance(listed["duration"], int) and isinstance(detail["duration"], int)
    assert listed["duration"] == 15  # int(10.5 + 5) == 15 on both paths
    assert listed == {k: v for k, v in detail.items() if k != "entry"}


# --- F2: the songIndexToRemove ASCII guard, with position 12 SEEDED --------------------


async def test_update_playlist_non_ascii_song_index_to_remove_is_70_with_position_12_present(
    client,
):
    # Round-2 teeth for _resolve_removals' isascii guard: int("١٢") == 12, so
    # against a 3-member playlist BOTH the real guard and an isdigit()-only
    # one answer 70 (out of range) — the old pin was toothless. Seed 13
    # members so ORIGINAL position 12 EXISTS: the real guard rejects "١٢"
    # with 70 and writes nothing; an isdigit()-only guard would resolve it to
    # the member at position 12 and answer ok-with-a-removal. Two-sided
    # control: the ASCII "12" is the same numeric value and DOES remove
    # original position 12 (the harness sees the member the 70 preserved).
    members = [
        await _track(client, "local", f"ax-{i}", f"Ay{i}", duration=i + 1) for i in range(13)
    ]
    meta = await _create(client, "Thirteen", items=[_item(t) for t in members])
    before = await _member_rows(client, meta["id"])
    assert len(before) == 13  # position 12 exists (the control for the 70 below)
    await _fail_multi(
        client,
        "/rest/updatePlaylist",
        70,
        [("playlistId", str(meta["id"])), ("songIndexToRemove", "١٢")],
    )
    assert await _member_rows(client, meta["id"]) == before  # nothing removed
    body = await _ok_multi(
        client,
        "/rest/updatePlaylist",
        [("playlistId", str(meta["id"])), ("songIndexToRemove", "12")],
    )
    assert [e["title"] for e in body["playlist"]["entry"]] == [f"Ay{i}" for i in range(12)]


# =================== Round-3 review pins =================================
#
# Oversized all-digit params are CLIENT INPUT, never a server fault: past
# 4300 digits ``int()`` raises ValueError (sys.set_int_max_str_digits) and
# past 2**63-1 the SQLite INTEGER bind raises OverflowError. Both must
# answer the code-70 failure envelope (D1), not a plain-text 500. Each
# negative carries its ok control (two-claim rule) and its byte-identical
# state assertion.


async def test_get_playlist_oversized_digit_id_is_70_envelope(client):
    # "1"*100 binds OverflowError at get_playlist (int() itself succeeds);
    # "1"*5000 crashes int() before any bind. Both are wrong ids, both 70.
    mine = await _create(client, "Mine")
    control = await _ok(client, "/rest/getPlaylist", id=str(mine["id"]))
    assert control["playlist"]["id"] == str(mine["id"])  # control: the harness sees it
    for huge in ("1" * 100, "1" * 5000):
        response = client.get("/rest/getPlaylist", params=_query(id=huge))
        assert response.status_code == 200, (len(huge), response.status_code)
        assert response.headers["content-type"].startswith("application/json")
        body = response.json()["subsonic-response"]
        assert body["status"] == "failed"
        assert body["error"]["code"] == 70, (len(huge), body.get("error"))


async def test_update_playlist_oversized_playlist_id_is_70_state_untouched(client):
    # "1"*400 parses (under the 4300-digit cap) and would OverflowError at
    # the get_playlist bind; the bound rejects it to 70 BEFORE any repo call.
    meta, _ = await _seed_order(client)
    row = await _playlist_row(client, meta["id"])
    members = await _member_rows(client, meta["id"])
    body = await _ok(client, "/rest/updatePlaylist", playlistId=str(meta["id"]), comment="ctrl")
    assert body["playlist"]["comment"] == ""  # ok control: the route answers (pinned no-op)
    await _fail_multi(
        client,
        "/rest/updatePlaylist",
        70,
        [("playlistId", "1" * 400), ("songIndexToRemove", "0")],
    )
    assert await _playlist_row(client, meta["id"]) == row  # byte-identical
    assert await _member_rows(client, meta["id"]) == members


async def test_delete_playlist_oversized_playlist_id_is_70_playlist_survives(client):
    mine = await _create(client, "Survivor")
    await _fail(client, "/rest/deletePlaylist", 70, playlistId="1" * 400)
    body = await _ok(client, "/rest/getPlaylist", id=str(mine["id"]))  # control: it SURVIVES
    assert body["playlist"]["name"] == "Survivor"


async def test_update_playlist_oversized_song_index_to_remove_is_70_members_unchanged(client):
    # "1"*5000 passes the isascii+isdigit gate (all ASCII digits) and crashes
    # int() inside _resolve_removals; "1"*100 already answers 70 at the
    # range pre-check, so only the >4300-digit case is the regression here.
    meta, _ = await _seed_order(client)
    members = await _member_rows(client, meta["id"])
    await _fail(
        client,
        "/rest/updatePlaylist",
        70,
        playlistId=str(meta["id"]),
        songIndexToRemove="1" * 5000,
    )
    assert await _member_rows(client, meta["id"]) == members  # byte-equal
    body = await _ok_multi(
        client,
        "/rest/updatePlaylist",
        [("playlistId", str(meta["id"])), ("songIndexToRemove", "0")],
    )
    assert body["playlist"]["songCount"] == 2  # ok control: real removals still work


async def test_update_playlist_oversized_song_id_to_add_is_70_members_unchanged(client):
    # tr-<400 nines>: parse_song_id's int() succeeds (regex + cap both pass)
    # and get_track_by_id binds OverflowError; tr-<5000 nines>: its int()
    # raises ValueError. U4 must not 500 on the shared unbounded parser.
    meta, _ = await _seed_order(client)
    members = await _member_rows(client, meta["id"])
    for huge in ("tr-" + "9" * 400, "tr-" + "9" * 5000):
        await _fail_multi(
            client,
            "/rest/updatePlaylist",
            70,
            [("playlistId", str(meta["id"])), ("songIdToAdd", huge)],
        )
        assert await _member_rows(client, meta["id"]) == members  # byte-equal
    a = await _track(client, "local", "os-1", "Ok", duration=4)
    body = await _ok_multi(
        client,
        "/rest/updatePlaylist",
        [("playlistId", str(meta["id"])), ("songIdToAdd", song_id(a["id"]))],
    )
    assert body["playlist"]["songCount"] == 4  # ok control: a valid add still lands


async def test_create_playlist_oversized_song_id_is_70_creates_nothing(client):
    # Validate-first already guarantees nothing is written on a 70; this pins
    # that the oversized id is a 70 (not a 500) with the count unchanged.
    before = await _playlist_count(client)
    await _fail(client, "/rest/createPlaylist", 70, name="Huge", songId="tr-" + "9" * 400)
    assert await _playlist_count(client) == before  # nothing created
    body = await _ok(client, "/rest/createPlaylist", name="Ok")  # ok control: create works
    assert body["playlist"]["name"] == "Ok"
    assert await _playlist_count(client) == before + 1


async def test_get_playlist_id_at_sqlite_int_ceiling_is_70_on_both_sides(client):
    # The BOUND pin: 2**63-1 is NOT rejected by the bound — it answers 70 via
    # get_playlist-None (no playlist seeded there); 2**63 answers 70 via the
    # bound (pre-fix it would OverflowError the bind). Both envelopes 70.
    await _fail(client, "/rest/getPlaylist", 70, id=str(2**63 - 1))
    await _fail(client, "/rest/getPlaylist", 70, id=str(2**63))
    # Direct unit teeth on the bound (ok control: the ceiling itself parses).
    assert _parse_playlist_id("9223372036854775807") == 9223372036854775807
    with pytest.raises(SubsonicError) as excinfo:
        _parse_playlist_id("9223372036854775808")
    assert excinfo.value.code == 70
