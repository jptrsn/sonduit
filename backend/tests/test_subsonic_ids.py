"""ids.py + catalog.py (unit-02-rest-catalog Step 1).

Pins the frozen id contract (determinism, MB-preferred collapse, normalize
edges, first_seen), the binding grouping ruling, and parse_song_id's code 70.
Guards invariants 2/4: grouping is query-time only — cross-provider collapse
never merges the ``tracks`` rows in storage.
"""

import hashlib

import pytest
from fastapi.testclient import TestClient

from app.db.repositories import get_or_insert_track
from app.main import create_app
from app.subsonic.catalog import (
    build_album_groups,
    build_artist_groups,
    fetch_albums,
    fetch_artists,
)
from app.subsonic.envelope import SubsonicError
from app.subsonic.ids import (
    album_id,
    artist_id,
    cover_album_id,
    cover_artist_id,
    cover_song_id,
    normalize,
    parse_song_id,
    song_id,
)
from tests.ma_fixtures import MockMA

ALBUM_SHA1 = hashlib.sha1(b"the album|band").hexdigest()[:16]
ARTIST_SHA1 = hashlib.sha1(b"band").hexdigest()[:16]


async def _seed(client, provider, item, title, **fields):
    row, created = await get_or_insert_track(
        client.app.state.db, provider, item, {"title": title, **fields}
    )
    assert created is True
    return row


async def _set(client, track_id, **columns):
    """Ordering fixtures: date_added/play_count/last_played are insertion
    stamps, so ordered fixtures rewrite them with raw SQL (invariant 5)."""
    assignments = ", ".join(f"{name} = ?" for name in columns)
    await client.app.state.db.execute(
        f"UPDATE tracks SET {assignments} WHERE id = ?",
        (*columns.values(), track_id),
    )


async def _seed_album(client, provider, prefix, album, artist, **shared):
    """One album, two member rows: a duration-less first member and a 200s
    second with play_count 5 and a last_played stamp."""
    r1 = await _seed(
        client, provider, f"{prefix}-1", f"{prefix} one", album=album, artist=artist, **shared
    )
    r2 = await _seed(
        client,
        provider,
        f"{prefix}-2",
        f"{prefix} two",
        album=album,
        artist=artist,
        duration=200,
        **shared,
    )
    await _set(client, r1["id"], play_count=2, last_played="2026-01-05T00:00:00.000000Z")
    await _set(client, r2["id"], play_count=3, last_played="2026-01-09T00:00:00.000000Z")
    return r1, r2


async def _seed_fixture(client):
    """Two albums of one artist: mb-anchored "Alpha", sha1-keyed "Beta"."""
    a1, a2 = await _seed_album(
        client,
        "spotify",
        "a",
        "Alpha",
        "Band",
        mb_album_id="mbA",
        mb_artist_id="mbAr",
    )
    b1, b2 = await _seed_album(client, "local", "b", "Beta", "Band")
    return a1, a2, b1, b2


# --- determinism -----------------------------------------------------------------


async def test_ids_are_byte_equal_across_calls_and_across_a_second_client(client, tmp_path):
    await _seed_fixture(client)
    first_albums = await fetch_albums(client.app.state.db)
    second_albums = await fetch_albums(client.app.state.db)

    def view(albums):
        return [(a.id, a.artist_id, a.name, a.song_count) for a in albums]

    assert view(first_albums) == view(second_albums)

    app = create_app(db_path=tmp_path / "second.db", ma_client=MockMA().client())
    with TestClient(app) as other:
        await _seed_fixture(other)
        fresh = await fetch_albums(other.app.state.db)
        assert view(fresh) == view(first_albums), "ids must not depend on process/DB state"

    rows_a = [row for album in first_albums for row in album.tracks]
    rows_b = [dict(row) for row in rows_a]
    again = build_artist_groups(build_album_groups(rows_b))
    assert [g.id for g in again] == [g.id for g in build_artist_groups(build_album_groups(rows_a))]


# --- MB-preferred collapse (invariant 4 at the rows) ------------------------------


async def test_cross_provider_rows_sharing_mb_ids_collapse_to_one_album_one_artist(client):
    await _seed(
        client,
        "spotify",
        "s1",
        "Track",
        album="  Abbey   Road ",
        artist="The Beatles",
        mb_album_id="mbAl1",
        mb_artist_id="mbAr1",
    )
    await _seed(
        client,
        "local",
        "l1",
        "Track",
        album="abbey road",
        artist="the  BEATLES",
        mb_album_id="mbAl1",
        mb_artist_id="mbAr1",
    )

    albums = await fetch_albums(client.app.state.db)
    assert len(albums) == 1, "same mb_album_id must collapse regardless of name spelling"
    assert albums[0].id == "al-mb-mbAl1"
    assert albums[0].song_count == 2

    artists = await fetch_artists(client.app.state.db)
    assert len(artists) == 1
    assert artists[0].id == "ar-mb-mbAr1"
    assert artists[0].album_count == 1

    count = await client.app.state.db.scalar("SELECT COUNT(*) FROM tracks")
    assert count == 2, "query-time collapse must never merge rows in storage (invariant 4)"


async def test_same_album_name_but_different_mb_ids_never_merge(client):
    await _seed(
        client,
        "spotify",
        "s1",
        "One",
        album="Divider",
        artist="Band",
        mb_album_id="mbA",
        mb_artist_id="mbAr",
    )
    await _seed(
        client,
        "local",
        "l1",
        "Two",
        album="Divider",
        artist="Band",
        mb_album_id="mbB",
        mb_artist_id="mbAr",
    )

    albums = await fetch_albums(client.app.state.db)
    assert [a.id for a in albums] == ["al-mb-mbA", "al-mb-mbB"]
    assert [a.song_count for a in albums] == [1, 1]


# --- no-MB collapse by normalize ----------------------------------------------------


async def test_whitespace_and_case_variants_collapse_to_the_documented_sha1_id(client):
    await _seed(client, "local", "b1", "One", album="  The   Album ", artist="Band")
    await _seed(client, "local", "b2", "Two", album="the album", artist="Band")

    albums = await fetch_albums(client.app.state.db)
    assert len(albums) == 1
    assert albums[0].id == f"al-{ALBUM_SHA1}"
    assert albums[0].song_count == 2

    artists = await fetch_artists(client.app.state.db)
    assert len(artists) == 1
    assert artists[0].id == f"ar-{ARTIST_SHA1}"


async def test_different_first_seen_artist_splits_the_same_album_name(client):
    await _seed(client, "local", "b1", "One", album="Shared", artist="Band")
    await _seed(client, "local", "b2", "Two", album="Shared", artist="Solo")

    albums = await fetch_albums(client.app.state.db)
    assert len(albums) == 2
    assert len({a.id for a in albums}) == 2


# --- normalize edges -----------------------------------------------------------------


def test_normalize_collapses_tabs_newlines_and_case():
    assert normalize("  The\tAlbum\n") == "the album"
    assert normalize("A \t\n B") == "a b"
    assert normalize("MiXeD Case") == "mixed case"


def test_id_builders_are_normalize_invariant_and_mb_preferred():
    assert song_id(7) == "tr-7"
    assert album_id("The Album", "Band") == album_id("  the\talbum ", "BAND") == f"al-{ALBUM_SHA1}"
    assert artist_id("Band") == artist_id(" BAND\n") == f"ar-{ARTIST_SHA1}"
    assert album_id("x", "y", "mb-al") == "al-mb-mb-al"
    assert artist_id("x", "mb-ar") == "ar-mb-mb-ar"


# --- first_seen ----------------------------------------------------------------------


async def test_first_seen_member_supplies_name_artist_and_aggregates(client):
    f1 = await _seed(client, "local", "f1", "Real One", album="  Raw   Album ", artist="Real Band")
    f2 = await _seed(
        client,
        "local",
        "f2",
        "Later",
        album="raw album",
        artist="Real Band  ",
        duration=60,
        mb_album_id="mbF",
    )
    await _set(client, f1["id"], play_count=2, last_played="2026-01-02T00:00:00.000000Z")
    await _set(client, f2["id"], play_count=3, date_added="2025-01-01T00:00:00.000000Z")

    albums = await fetch_albums(client.app.state.db)
    assert len(albums) == 1
    album = albums[0]
    assert album.name == "  Raw   Album ", "name is the lowest-id member's stored value"
    assert album.artist == "Real Band"
    assert album.id == "al-mb-mbF", "first non-null mb_album_id among members wins"
    assert album.song_count == 2
    assert album.duration == 60, "Σ COALESCE(duration, 0)"
    assert album.play_count == 5, "Σ play_count"
    assert album.created == "2025-01-01T00:00:00.000000Z", "created = MIN(date_added)"
    assert album.last_played == "2026-01-02T00:00:00.000000Z", "MAX(last_played)"


# --- coverArt --------------------------------------------------------------------------


async def test_cover_art_ids_and_absence(client):
    await _seed(client, "local", "c1", "One", album="Covers", artist="Band")
    await _seed(client, "local", "c2", "Two", album="Covers", artist="Band")
    await _seed(
        client, "local", "c3", "Lone", album="Single", artist="Solo", artwork_url="http://ma/1"
    )

    albums = {a.name: a for a in await fetch_albums(client.app.state.db)}
    covers = albums["Covers"]
    assert covers.cover_art is None, "no member artwork_url means no album coverArt"
    assert albums["Single"].cover_art == f"ca-al-{albums['Single'].id.removeprefix('al-')}"

    artwork_rows = [row for row in albums["Single"].tracks if row["artwork_url"] is not None]
    assert len(artwork_rows) == 1
    assert cover_song_id(artwork_rows[0]["id"]) == f"ca-tr-{artwork_rows[0]['id']}"
    assert cover_album_id("al-x") == "ca-al-x"
    assert cover_artist_id("ar-y") == "ca-ar-y"

    artists = {a.name: a for a in await fetch_artists(client.app.state.db)}
    assert artists["Solo"].cover_art == albums["Single"].cover_art, "first album's cover"
    assert artists["Band"].cover_art is None


# --- parse_song_id ----------------------------------------------------------------


def test_parse_song_id_accepts_decimal_tr_ids():
    assert parse_song_id("tr-7") == 7
    assert parse_song_id("tr-0") == 0
    assert parse_song_id("tr-07") == 7, "pinned: leading zeros are plain decimal"


@pytest.mark.parametrize(
    "value",
    [
        "tr-",
        "7",
        "tr-7x",
        "tr--7",
        "tr- 7",
        "tr-+7",
        "tr-7/..",
        "al-mb-x",
        "ar-mb-x",
        "ca-tr-7",
        "",
    ],
)
def test_parse_song_id_rejects_malformed_and_foreign_shapes_with_70(value):
    with pytest.raises(SubsonicError) as excinfo:
        parse_song_id(value)
    assert excinfo.value.code == 70
    assert excinfo.value.message == "Wrong ID sent from the client"


# --- parse_song_id: oversized digits (carried item (d), 2026-11-04) -------------


@pytest.mark.parametrize(
    "value",
    [
        "tr-" + "9" * 400,  # past int()'s ~4300-digit ValueError cap
        "tr-9223372036854775808",  # 2**63: over the SQLite INTEGER ceiling
        "tr-" + "9" * 30,  # comfortably over the ceiling, under the cap
    ],
)
def test_parse_song_id_bounds_oversized_digits_with_70(value):
    """(d): unbounded int() meant ValueError past ~4300 digits and
    OverflowError at the SQL bind between 2**63 and that cap — both 500s.
    An id over the SQLite INTEGER ceiling can never be issued, so it is
    the same wrong-id answer as any malformed shape (code 70), decided in
    the shared parser so EVERY call site is bounded before any bind."""
    with pytest.raises(SubsonicError) as excinfo:
        parse_song_id(value)
    assert excinfo.value.code == 70


def test_parse_song_id_accepts_the_ceiling_itself():
    assert parse_song_id("tr-9223372036854775807") == 2**63 - 1
