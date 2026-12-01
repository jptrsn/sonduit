"""Stateless versioned sync manifest (local-file-sync unit-03, intent-8 D3).

Pins the frozen contract of ``.ai-dlc/local-file-sync/unit-03-sync-manifest.md``:
``GET /api/sync/manifest`` behind ``authenticate_sync``, answering the frozen
envelope (``playlist_id``/``name``/``is_smart``/``updated_at``/``version``/
``changed``/``items``/``total_bytes``) over the repo's frozen membership
source (``app.db.get_items``) and U1's frozen eligibility rule
(``app/sync/eligibility.py``), with the frozen version builder
(``sha1("\\n".join(sorted("track_id|path_token|mtime")))``).

Invariant / requirement each group guards:
- **invariant 2** — zero rows written anywhere: byte-identical
  ``tracks``/``playlists``/``playlist_items``/``user_ratings`` dumps across
  every arm, and zero ``music/item_by_uri`` commands on the empty path;
- **invariant 12 / intent-8 facts 2-4** — ``sync``/``reason``/``path_token``/
  ``mtime`` per member, decided once by U1 (``sync: true`` ⟺ ``eligible()``),
  with the network-filesystem domains honestly ``not_local_file``;
- **invariant 30's lesson (D3)** — statelessness: the version is recomputed
  from the rows on every request (no memo, no server sync-state), so an
  identical DB rebuild answers the identical version;
- **invariant 33 / intent-8 D1** — every arm is credential-gated and owner-
  scoped via ``request.state.sync_user_id``; foreign and nonexistent playlist
  ids answer one indistinguishable 404 (the repo's no-existence-leak
  semantics, D6);
- **invariants 10/14** — bare + ``X-Ingress-Path`` duality;
- **invariant 8/19** — MA is reached only through the injected client, exactly
  one ``music/item_by_uri`` per distinct member row, and zero on the delta hit.

The scan root (``SONDUIT_MA_LOCAL_PATH``) is declared per test because U1
composes the file path as ``join(root, item_id)``: with a ``/media`` root every
``filesystem_local`` mapping is HA-served, so ``not_media_served`` is only
reachable with a root outside the media share — see
``test_share_root_members_answer_not_media_served``.
"""

import ast
import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import (
    add_items,
    create_playlist,
    get_items,
    get_or_insert_track,
    get_playlist,
    move_item,
    remove_item,
    update_rules,
    upsert_bootstrap,
)
from app.main import create_app
from app.subsonic import media_api
from app.sync import manifest as manifest_module
from app.sync.api import router as sync_router
from app.sync.manifest import ManifestItem, manifest_version, version_token
from tests import ma_fixtures
from tests.ma_fixtures import LOCAL, SPOTIFY, MockMA

USER_A = "usr-sync-a"
USER_B = "usr-sync-b"
KEY_A = "a" * 40
KEY_B = "b" * 40

MANIFEST = "/api/sync/manifest"
INGRESS = {"X-Ingress-Path": "/api/sonduit"}
MEDIA_ROOT = "/media"
SHARE_ROOT = "/share"

UNAUTHORIZED = {
    "error": {
        "type": "sync_unauthorized",
        "detail": "Valid sync credentials are required",
    }
}
BUDGET_UNSUPPORTED = {"error": {"type": "budget_unsupported"}}

# The four member kinds the frozen contract enumerates, as seeded identities.
# URIs resolve through ``tests/ma_fixtures._TRACKS_BY_URI``: f-1 is the
# eligible local file, spotify T1 the streaming member, local/f-2 the
# filesystem_local mapping outside the media share, and NO_SUCH is deliberately
# absent from that registry so MA answers its 404 arm (invariant 18's
# command-API failure shape).
ELIGIBLE = (LOCAL, "f-1")
STREAMING = (SPOTIFY, "T1")
OUTSIDE = ("local", "f-2")
MISSING = (LOCAL, "no-such-ma-item")

MEMBER_KEYS = {
    "track_id",
    "sync",
    "reason",
    "provider",
    "provider_item_id",
    "title",
    "artist",
    "album",
    "duration",
    "path_token",
    "mtime",
    # U4's size/sha256/selected/mtime_disk and the envelope's selected_bytes
    # are deliberately NOT here: in unmapped mode (the option empty) the
    # builder leaves them unset and the route serializes with
    # response_model_exclude_unset, so they are ABSENT — this suite therefore
    # still pins U3's exact unmapped shape. Their mapped arms are pinned in
    # test_sync_file_meta.py.
}
ENVELOPE_KEYS = {
    "playlist_id",
    "name",
    "is_smart",
    "updated_at",
    "version",
    "changed",
    "items",
    "total_bytes",
}


# --------------------------------------------------------------------- harness


@pytest.fixture(autouse=True)
def _shared_item_cache_cleared():
    """The manifest answers from the redirect surface's process-global cache;
    every test starts and ends empty so its MA-call counts are per-test
    claims (the ``test_subsonic_media.py`` precedent for the same dict)."""
    media_api._ITEM_CACHE.clear()
    yield
    media_api._ITEM_CACHE.clear()


@pytest.fixture()
def sync_app(tmp_path):
    """A client plus its MockMA, with the startup reconcile's calls cleared.

    Two credential rows, so the owner-scoping arms are driven by two
    identities over one playlist. Mirrors conftest's ``client`` (lifespan,
    temp-file DB, mocked MA); the mock is returned because the MA-call and
    zero-MA pins read its command log.
    """
    mock = MockMA()
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app) as client:
        _run(mock, "providers")
        yield client, mock


def _run(mock, *commands):
    """Drop the mock's recorded calls for the named commands (startup noise)."""
    mock.requests[:] = [
        (request, body) for request, body in mock.requests if body.get("command") not in commands
    ]


def _commands(mock, command):
    return [body for _, body in mock.requests if body.get("command") == command]


def _item_calls(mock):
    return _commands(mock, "music/item_by_uri")


def _bearer(key):
    return {"Authorization": f"Bearer {key}"}


async def _seed_credentials(db):
    await upsert_bootstrap(db, USER_A, "sync-a", "sesame-a", [KEY_A])
    await upsert_bootstrap(db, USER_B, "sync-b", "sesame-b", [KEY_B])


async def _index(db, provider, provider_item_id, **fields):
    """One ``tracks`` row through invariant 2's only write path."""
    row, _ = await get_or_insert_track(
        db, provider, provider_item_id, {"title": f"Title {provider_item_id}", **fields}
    )
    return row["id"]


async def _seed_static(db, user_id, name, members):
    """A static playlist over the given (provider, provider_item_id) members.

    Seeded through the repositories, not HTTP: the version pins need stable
    identities, and the repo path is the frozen writer (invariant 2's (a)
    trigger) — so track ids are the dense 1..N of insertion order.
    """
    for provider, provider_item_id in members:
        await _index(db, provider, provider_item_id)
    created = await create_playlist(db, user_id, name)
    await add_items(
        db,
        user_id,
        created["id"],
        [
            {"provider": provider, "provider_item_id": provider_item_id, "title": "seeded"}
            for provider, provider_item_id in members
        ],
    )
    return created["id"]


async def _dump(client, table):
    return await client.app.state.db.query(f"SELECT * FROM {table} ORDER BY rowid")


async def _snapshot(client):
    """Every table the manifest may not touch, dumped whole (invariant 2)."""
    return {
        table: await _dump(client, table)
        for table in ("tracks", "playlists", "playlist_items", "user_ratings")
    }


def _get(client, playlist_id, *, key=KEY_A, **params):
    return client.get(MANIFEST, params={"playlist_id": playlist_id, **params}, headers=_bearer(key))


# ------------------------------------------------------------------- the gate


async def test_manifest_is_credential_gated(sync_app):
    """Every /api/sync route calls the gate itself — no endpoint is exempt
    (invariant 33), and the refusal is the U2 body byte-for-byte."""
    client, _ = sync_app
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "PL", [ELIGIBLE])
    for headers in ({}, _bearer("c" * 40), {"Authorization": "Basic @@@@"}):
        response = client.get(MANIFEST, params={"playlist_id": playlist_id}, headers=headers)
        assert response.status_code == 401, (headers, response.status_code, response.text)
        assert response.json() == UNAUTHORIZED
    # Two-claim control: the same path answers 200 for a real credential, so
    # the 401s above are the gate speaking and not a 404 shadow.
    assert _get(client, playlist_id).status_code == 200


async def test_spoofed_remote_user_header_grants_nothing(sync_app):
    """Invariant 25 generalized: identity is the credential row, so a
    ``X-Remote-User-Id`` naming the OWNER cannot unlock a foreign playlist."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "PL", [ELIGIBLE])
    response = client.get(
        MANIFEST,
        params={"playlist_id": playlist_id},
        headers={**_bearer(KEY_B), "X-Remote-User-Id": USER_A},
    )
    assert response.status_code == 404
    assert response.json() == {
        "error": {"type": "playlist_not_found", "detail": f"playlist {playlist_id} not found"}
    }


async def test_router_exposes_both_sync_routes(sync_app):
    """The route table, pinned: the probe, the manifest, the file redirect and
    (since unit-06) the scrobble batch — all under the frozen prefix, which is
    what gives Ingress duality by construction. Unit-02's counterpart asserts
    the same table as `{"/api/sync/ping"}` and unit-05's extends it again — the
    extend-only update (the probe and the manifest stay, later routes join)."""
    client, _ = sync_app
    assert sync_router.prefix == "/api/sync"
    paths = {route.path for route in sync_router.routes}
    assert paths == {
        "/api/sync/ping",
        "/api/sync/manifest",
        "/api/sync/file/{track_id}",
        "/api/sync/scrobbles",
    }
    methods = {
        method
        for route in sync_router.routes
        for method in getattr(route, "methods", set())
        if route.path == "/api/sync/manifest"
    }
    assert methods == {"GET"}  # manifest is read-only: no write verb exists


# ------------------------------------------------- the four member-kind arms


async def test_mixed_playlist_reports_every_arm(sync_app, monkeypatch):
    """Build step 1: one seeded static playlist whose members span the four
    frozen kinds, asserted item-by-item (shape, reason, and the fact-4 mtime).

    The scan root is ``/media`` here, which is the only root under which an
    eligible member can exist: U1 composes ``join(root, item_id)``, so a
    ``/media`` root makes every ``filesystem_local`` mapping HA-served and
    ``not_media_served`` becomes unreachable (its own test below).
    """
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Mixed", [ELIGIBLE, STREAMING, MISSING])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    body = _get(client, playlist_id).json()
    assert set(body) == ENVELOPE_KEYS
    assert body["playlist_id"] == playlist_id
    assert body["name"] == "Mixed"
    assert body["is_smart"] is False
    assert body["updated_at"]  # the playlist's own stamp, not a build stamp
    assert body["changed"] is None
    assert body["total_bytes"] is None  # U4 fills it
    items = body["items"]
    assert [set(item) for item in items] == [MEMBER_KEYS] * 3

    by_uri = {(item["provider"], item["provider_item_id"]): item for item in items}
    eligible_item = by_uri[ELIGIBLE]
    assert eligible_item["sync"] is True
    assert eligible_item["reason"] is None
    assert eligible_item["path_token"] == "/media/local/Music/daft-punk/one.flac"
    assert eligible_item["mtime"] == "1730000000"  # the mapping's `details` (fact 4)

    streaming = by_uri[STREAMING]
    assert streaming["sync"] is False
    assert streaming["reason"] == "not_local_file"
    assert streaming["path_token"] is None and streaming["mtime"] is None

    gone = by_uri[MISSING]
    assert gone["sync"] is False
    assert gone["reason"] == "file_missing"
    assert gone["path_token"] is None and gone["mtime"] is None
    # Display fields come from the tracks row for every kind, including the
    # member MA has no item for — the manifest never drops a member.
    assert [item["title"] for item in items] == ["Title f-1", "Title T1", "Title no-such-ma-item"]


async def test_membership_order_is_position_order(sync_app, monkeypatch):
    """Membership is the frozen ``get_items`` answer, in ``position`` order,
    and the response carries the members once each (no dedup, no drops)."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    members = [ELIGIBLE, STREAMING, OUTSIDE, MISSING]
    playlist_id = await _seed_static(db, USER_A, "Order", members)
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    meta = await get_playlist(db, USER_A, playlist_id)
    expected = [row["id"] for row in await get_items(db, USER_A, meta)]
    assert [item["track_id"] for item in _get(client, playlist_id).json()["items"]] == expected


async def test_share_root_members_answer_not_media_served(sync_app, monkeypatch):
    """``not_media_served``: a ``filesystem_local`` mapping whose composed path
    is outside ``/media/`` (the operator declared a root outside the media
    share, intent-8 fact 7). U1's ``file_mapping`` still returns it — it IS a
    real file — so the reason is the media-share gate, not "no local file".
    """
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Share", [OUTSIDE])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", SHARE_ROOT)

    item = _get(client, playlist_id).json()["items"][0]
    assert item["sync"] is False
    assert item["reason"] == "not_media_served"
    assert item["path_token"] is None and item["mtime"] is None
    # The mapping really was found (otherwise the reason would be the other
    # arm): the harness sees the distinction, not just the expected word.
    mapping = manifest_module.file_mapping(ma_fixtures.LOCAL_TRACK_OUTSIDE, SHARE_ROOT)
    assert mapping is not None and mapping.url == "/share/nas/music/two.flac"


async def test_missing_scan_root_makes_everything_unsyncable(sync_app):
    """D-A1's honest refusal at the manifest surface: no declared root ⇒ zero
    eligible members, and every member still present with a reason (never a
    guessed root, never a dropped member)."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "NoRoot", [ELIGIBLE, STREAMING, OUTSIDE, MISSING])

    items = _get(client, playlist_id).json()["items"]
    assert [item["sync"] for item in items] == [False] * 4
    assert [item["reason"] for item in items] == [
        "not_local_file",  # the mapping exists but no root composes it
        "not_local_file",
        "not_local_file",
        "file_missing",
    ]
    assert all(item["path_token"] is None and item["mtime"] is None for item in items)


async def test_network_filesystem_domains_are_not_local_files(sync_app, monkeypatch):
    """Fact 3's scope guard at the manifest surface (invariant 12): the network
    domains are SEPARATE MA domains, so an SMB row answers ``not_local_file`` —
    it is not a local file, and reporting it as a media-share problem would be
    a lie about the share. Registered test-locally (the mock's own dispatch
    dict, monkeypatch.setitem: zero new machinery, restored afterwards)."""
    client, mock = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    uri = "smb--share://track/s-1"
    monkeypatch.setitem(
        ma_fixtures._TRACKS_BY_URI,
        uri,
        {
            "item_id": "s-1",
            "provider": "smb--share",
            "name": "SMB Track",
            "media_type": "track",
            "uri": uri,
            "duration": 100,
            "external_ids": [],
            "artists": [],
            "album": None,
            "metadata": {"images": []},
            "provider_mappings": [
                {
                    "item_id": "share/x.flac",
                    "provider_domain": "filesystem_smb",
                    "provider_instance": "smb--share",
                    "available": True,
                    "in_library": True,
                    "is_unique": False,
                    "audio_format": {},
                    "url": "smb://nas/share/x.flac",
                    "details": "1730000050",
                }
            ],
        },
    )
    playlist_id = await _seed_static(db, USER_A, "SMB", [("smb--share", "s-1")])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    item = _get(client, playlist_id).json()["items"][0]
    assert item["sync"] is False
    assert item["reason"] == "not_local_file"
    assert len(_item_calls(mock)) == 1  # the lookup really happened


async def test_unavailable_mapping_is_not_syncable_and_names_no_invented_token(
    sync_app, monkeypatch
):
    """The arm the frozen contract does not name: a ``filesystem_local``
    mapping under ``/media`` with ``available: false``. U1 gates
    ``eligible()`` on MA's own refusal, so ``sync`` is false — but neither
    named reason applies (it IS a local file and IS media-served), so
    ``reason`` stays null rather than inventing a token. Raised in the unit
    report; pinned here so the behaviour is visible rather than accidental."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    uri = f"{LOCAL}://track/unavail-1"
    monkeypatch.setitem(
        ma_fixtures._TRACKS_BY_URI,
        uri,
        {
            "item_id": "unavail-1",
            "provider": LOCAL,
            "name": "Offline Provider",
            "media_type": "track",
            "uri": uri,
            "duration": 120,
            "external_ids": [],
            "artists": [],
            "album": None,
            "metadata": {"images": []},
            "provider_mappings": [
                {
                    "item_id": "Music/offline.flac",
                    "provider_domain": "filesystem_local",
                    "provider_instance": LOCAL,
                    "available": False,
                    "in_library": True,
                    "is_unique": False,
                    "audio_format": {},
                    "url": None,
                    "details": "1730000060",
                }
            ],
        },
    )
    playlist_id = await _seed_static(db, USER_A, "Offline", [(LOCAL, "unavail-1")])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    item = _get(client, playlist_id).json()["items"][0]
    assert item["sync"] is False
    assert item["reason"] is None
    assert item["path_token"] is None and item["mtime"] is None


async def test_sync_flag_is_u1s_rule_and_never_rederived(sync_app, monkeypatch):
    """``sync: true`` ⟺ U1's ``eligible()`` (single source). Driven through the
    route only: the response is compared against what the frozen fixture
    implies, and the module's import surface is pinned so the rule cannot be
    re-derived (invariant 32)."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Rule", [ELIGIBLE, STREAMING, MISSING])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    items = _get(client, playlist_id).json()["items"]
    # A reason implies not-syncable, and the file tokens ride sync exactly. The
    # converse (not-syncable implies a reason) holds for these three arms and
    # fails only for the unnamed ``available: false`` arm, which its own test
    # pins — so this is not a biconditional the surface promises.
    for item in items:
        if item["reason"] is not None:
            assert item["sync"] is False
        assert (item["path_token"] is not None) is item["sync"]
        assert (item["mtime"] is not None) is item["sync"]
    assert [item["sync"] for item in items] == [True, False, False]

    source = Path(manifest_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.level == 1
    }
    # U4 extended this set with "file_meta" — the DELEGATION for the disk
    # half (stat/hash/cache), which exports no eligibility primitive, so the
    # rule still has exactly one home and nothing here can re-derive it.
    assert imported == {"eligibility", "file_meta"}
    names = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    assert {"eligible", "file_mapping", "is_ha_served", "ma_local_scan_root"} <= names
    # No re-derivation: no media-prefix literal, no string-prefix logic, no
    # reading MA's mapping fields directly.
    literals = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)}
    assert "/media/" not in literals and "/media" not in literals
    assert "startswith" not in source
    assert "provider_domain" not in source
    assert "provider_mappings" not in source


# ------------------------------------------------------------ version builder


async def test_version_is_stable_across_calls_and_rebuild(sync_app, monkeypatch):
    """Same DB ⇒ same version across two calls, and across a REBUILD: a fresh
    app over identically-seeded rows answers the identical hash (nothing
    process-local enters it — invariant 30's cold-process lesson)."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Stable", [ELIGIBLE, STREAMING, MISSING])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    first = _get(client, playlist_id).json()
    second = _get(client, playlist_id).json()
    assert first["version"] == second["version"]
    assert first["items"] == second["items"]

    rebuilt = MockMA()
    other_app = create_app(db_path=db.path.parent / "rebuild.db", ma_client=rebuilt.client())
    with TestClient(other_app) as other:
        await _seed_credentials(other.app.state.db)
        rebuilt_id = await _seed_static(
            other.app.state.db, USER_A, "Stable", [ELIGIBLE, STREAMING, MISSING]
        )
        monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
        rebuilt_body = _get(other, rebuilt_id).json()
    assert rebuilt_body["version"] == first["version"]


async def test_version_tracks_membership(sync_app, monkeypatch):
    """Add and remove a member ⇒ the version moves (and returns to the original
    hash when the member set is restored: membership, not history)."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Delta", [ELIGIBLE, STREAMING])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    base = _get(client, playlist_id).json()["version"]

    membership = await add_items(
        db, USER_A, playlist_id, [{"provider": LOCAL, "provider_item_id": "f-3", "title": "x"}]
    )
    added = _get(client, playlist_id).json()
    assert added["version"] != base
    assert len(added["items"]) == 3

    await remove_item(db, USER_A, playlist_id, membership[-1]["id"])  # the frozen writer
    assert _get(client, playlist_id).json()["version"] == base


async def test_version_tracks_the_mtime_token(sync_app, monkeypatch):
    """A fixture ``details`` change (MA's file-change token, fact 4) moves the
    version even though membership is untouched — that is what makes a
    re-scanned file visible to a client."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Mtime", [ELIGIBLE])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    before = _get(client, playlist_id).json()
    assert before["items"][0]["mtime"] == "1730000000"

    monkeypatch.setitem(ma_fixtures.LOCAL_TRACK["provider_mappings"][0], "details", "1730009999")
    media_api._ITEM_CACHE.clear()
    after = _get(client, playlist_id).json()
    assert after["items"][0]["mtime"] == "1730009999"
    assert after["version"] != before["version"]


async def test_version_ignores_display_fields(sync_app, monkeypatch):
    """A ``tracks.title`` change moves nothing the client must re-download: the
    frozen formula hashes only ``track_id|path_token|mtime``, so MA
    re-normalising a title cannot force a re-sync (documented in the builder's
    docstring as the deliberate narrowing of D3's looser wording)."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Display", [ELIGIBLE])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    before = _get(client, playlist_id).json()

    async with db.transaction():
        await db.execute("UPDATE tracks SET title = 'Renamed', artist = 'Someone'")
    after = _get(client, playlist_id).json()
    assert after["items"][0]["title"] == "Renamed"
    assert after["version"] == before["version"]


async def test_version_is_independent_of_membership_order(sync_app, monkeypatch):
    """Ordering-independence: reorder the members (a real ``move_item``, so
    only ``position`` moves) and the version is unchanged while ``items``
    order follows the new positions."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Shuffle", [ELIGIBLE, STREAMING, MISSING])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    before = _get(client, playlist_id).json()

    order = [item["track_id"] for item in before["items"]]
    await move_item(db, USER_A, playlist_id, order[0], len(order) - 1)
    after = _get(client, playlist_id).json()
    assert [item["track_id"] for item in after["items"]] == order[1:] + [order[0]]
    assert after["version"] == before["version"]


def test_version_builder_matches_the_frozen_formula():
    """The builder pinned to the contract's text rather than to itself: the
    sha1 of the sorted, "|"-joined, "\\n"-joined records, with a missing token
    spelled "-", over ALL members (both kinds), order-independent.

    The record is the FIVE-term form of invariant 34 as amended for U4:
    ``track_id|path_token|mtime|size|sha256``. The two U4 terms append
    unconditionally, so an unmapped member's token ends "|-|-" — the accepted
    one-time cost of the U4 merge, not a regression (the why lives in the
    invariant's WHY; do not "tidy" this back to three terms)."""
    items = [
        ManifestItem(9, None, None),
        ManifestItem(7, "/media/a.flac", "1730000000"),
        ManifestItem(4, "/media/b.flac", None, 2048, "a" * 64),
        ManifestItem(11, "/media/c.flac", "1730000001", 0, "b" * 64),
    ]
    records = [
        "7|/media/a.flac|1730000000|-|-",
        "9|-|-|-|-",
        "4|/media/b.flac|-|2048|" + "a" * 64,
        # A 0-byte file's size renders "-" (the contract's literal
        # ``{size or '-'}``); the sha256 term still pins the file exactly.
        "11|/media/c.flac|1730000001|-|" + "b" * 64,
    ]
    expected = hashlib.sha1("\n".join(sorted(records)).encode()).hexdigest()
    assert manifest_version(items) == expected
    assert manifest_version(list(reversed(items))) == expected
    assert version_token(items[0]) == "9|-|-|-|-"
    # Empty membership is the sha1 of the empty string, not of a stray record.
    assert manifest_version([]) == hashlib.sha1(b"").hexdigest()


# ------------------------------------------------------------------ delta arm


async def test_since_version_hit_returns_null_item_lists(sync_app, monkeypatch):
    """Build step 3's equal arm: ``changed`` AND ``items`` null, every other
    field present; an unequal ``since_version`` returns the full list."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "DeltaArm", [ELIGIBLE, STREAMING])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    full = _get(client, playlist_id).json()

    hit = _get(client, playlist_id, since_version=full["version"])
    assert hit.status_code == 200
    body = hit.json()
    assert set(body) == ENVELOPE_KEYS
    assert body["changed"] is None
    assert body["items"] is None
    for field in ("playlist_id", "name", "is_smart", "updated_at", "version", "total_bytes"):
        assert body[field] == full[field]

    miss = _get(client, playlist_id, since_version="0" * 40).json()
    assert miss["items"] == full["items"]
    assert miss["changed"] is None


async def test_since_version_hit_issues_no_ma_calls(sync_app, monkeypatch):
    """Build step 3's zero-MA pin: the delta answer costs MA nothing, because
    the per-member items come from the shared item cache.

    The two-claim control closes the loop: with the same ``since_version`` and
    the cache emptied, the SAME request does issue the calls — so the pin
    observes the cache working, not a build that never runs. The version is
    recomputed from the rows either way (there is no memo to hit; that is what
    makes the server stateless)."""
    client, mock = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Warm", [ELIGIBLE, STREAMING])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    version = _get(client, playlist_id).json()["version"]
    assert len(_item_calls(mock)) == 2  # one per member row, cache cold

    mock.requests.clear()
    hit = _get(client, playlist_id, since_version=version)
    assert hit.status_code == 200 and hit.json()["items"] is None
    assert _item_calls(mock) == []

    media_api._ITEM_CACHE.clear()
    mock.requests.clear()
    again = _get(client, playlist_id, since_version=version)
    assert again.status_code == 200 and again.json()["items"] is None
    assert len(_item_calls(mock)) == 2  # the harness can see a call when one happens


async def test_delta_hit_requeries_only_the_member_ma_lacks(sync_app, monkeypatch):
    """The documented exception to the delta arm's zero-MA claim: the cache is
    success-only, so a member MA has no item for is re-queried on every request
    including a delta hit — exactly one call for exactly that member, none for
    the resolvable ones.

    Caching the absence would make the zero-MA claim literal, and is refused for
    a correctness reason: ``file_missing`` would then be permanent per member
    (MA acquiring the file later could never surface until eviction or a
    restart), which is the worse lie for a sync contract. Inherited from U1's
    cache rule ("a None item is not cached: MA recovery re-queries")."""
    client, mock = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Absent", [ELIGIBLE, STREAMING, MISSING])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    version = _get(client, playlist_id).json()["version"]
    assert len(_item_calls(mock)) == 3  # one per member, cold

    mock.requests.clear()
    hit = _get(client, playlist_id, since_version=version)
    assert hit.status_code == 200 and hit.json()["items"] is None
    assert [body["args"]["uri"] for body in _item_calls(mock)] == [
        f"{LOCAL}://track/no-such-ma-item"
    ]


async def test_one_ma_call_per_member_row(sync_app, monkeypatch):
    """MA calls: exactly one ``music/item_by_uri`` per member row, with the
    member URIs actually asked for (invariant 8's single seam, invariant 19's
    per-request budget)."""
    client, mock = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Budget", [ELIGIBLE, STREAMING, MISSING])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    mock.requests.clear()
    _get(client, playlist_id)
    uris = sorted(body["args"]["uri"] for body in _item_calls(mock))
    assert uris == sorted(
        [
            f"{LOCAL}://track/f-1",
            f"{SPOTIFY}://track/T1",
            f"{LOCAL}://track/no-such-ma-item",
        ]
    )


async def test_empty_playlist_answers_without_touching_ma(sync_app):
    """Build step 6's zero-MA pin: an empty playlist is a complete 200 with no
    MA command at all — and it answers even with MA unreachable, because the
    build never enters its loop."""
    client, mock = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Empty", [])

    mock.requests.clear()
    body = _get(client, playlist_id).json()
    assert body["items"] == []
    assert body["changed"] is None
    assert body["total_bytes"] is None
    assert body["version"] == hashlib.sha1(b"").hexdigest()
    assert _item_calls(mock) == []

    # MA unreachable: an empty playlist still answers 200, because the build
    # never enters its fetch loop (no MA call is ever attempted).
    offline_app = create_app(
        db_path=db.path.parent / "offline.db", ma_client=MockMA(fail="connect").client()
    )
    with TestClient(offline_app) as offline:
        await _seed_credentials(offline.app.state.db)
        empty_id = await _seed_static(offline.app.state.db, USER_A, "Empty", [])
        response = _get(offline, empty_id)
        assert response.status_code == 200
        assert response.json()["items"] == []


# ----------------------------------------------------------- smart membership


async def test_smart_membership_equals_get_items_and_is_honest(sync_app, monkeypatch):
    """Build step 4: ``is_smart`` true, membership byte-equal to the frozen
    ``get_items`` answer (the compiler's order), with the computed staleness
    documented: two calls over an unchanged rule set agree."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    await _index(db, LOCAL, "smart-1", title="Alpha", artist="Nova")
    await _index(db, LOCAL, "smart-2", title="Beta", artist="Nova")
    await _index(db, LOCAL, "smart-3", title="Gamma", artist="Other")
    playlist_id = (
        await create_playlist(
            db,
            USER_A,
            "Smart",
            is_smart=True,
            rules={
                "logic": "ALL",
                "conditions": [{"field": "artist", "op": "contains", "value": "Nova"}],
            },
        )
    )["id"]
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    meta = await get_playlist(db, USER_A, playlist_id)
    expected = [row["id"] for row in await get_items(db, USER_A, meta)]
    first = _get(client, playlist_id).json()
    assert first["is_smart"] is True
    assert first["name"] == "Smart"
    assert [item["track_id"] for item in first["items"]] == expected
    assert len(expected) == 2  # the rule really filtered (smart-3 is "Other")
    assert _get(client, playlist_id).json() == first  # computed view is stable


async def test_smart_rule_mutation_changes_the_version(sync_app, monkeypatch):
    """Mutating the rule changes membership and therefore the version — the
    manifest is a view over the rule, evaluated per request (staleness is the
    documented request-time boundary, intent-6 D7's precedent)."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    await _index(db, LOCAL, "mut-1", title="Alpha", artist="Nova")
    await _index(db, LOCAL, "mut-2", title="Beta", artist="Other")
    rules = {"logic": "ALL", "conditions": [{"field": "artist", "op": "contains", "value": "Nova"}]}
    playlist_id = (await create_playlist(db, USER_A, "Smart", is_smart=True, rules=rules))["id"]
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    before = _get(client, playlist_id).json()
    assert [item["provider_item_id"] for item in before["items"]] == ["mut-1"]

    # ANY(Nova, Other) widens the computed membership to both rows: the rule is
    # re-evaluated per request, so the manifest follows it immediately.
    await update_rules(
        db,
        USER_A,
        playlist_id,
        {
            "logic": "ANY",
            "conditions": [
                {"field": "artist", "op": "contains", "value": "Nova"},
                {"field": "artist", "op": "contains", "value": "Other"},
            ],
        },
    )
    after = _get(client, playlist_id).json()
    assert sorted(item["provider_item_id"] for item in after["items"]) == ["mut-1", "mut-2"]
    assert after["version"] != before["version"]


# ------------------------------------------------------------- owner scoping


async def test_foreign_and_nonexistent_ids_answer_one_404(sync_app):
    """No existence leak (D6): a foreign id and a nonexistent id are one
    indistinguishable response — same status, same body shape, same type."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    mine = await _seed_static(db, USER_A, "Mine", [ELIGIBLE])
    foreign = await _seed_static(db, USER_B, "Theirs", [STREAMING])

    as_stranger = _get(client, foreign)
    nonexistent = _get(client, 999_999)
    assert as_stranger.status_code == nonexistent.status_code == 404
    assert as_stranger.json() == {
        "error": {"type": "playlist_not_found", "detail": f"playlist {foreign} not found"}
    }
    # One indistinguishable answer: same shape, same type, and the only
    # difference between the two bodies is the id the caller supplied.
    assert as_stranger.json()["error"]["type"] == nonexistent.json()["error"]["type"]
    assert (
        set(as_stranger.json()["error"]) == set(nonexistent.json()["error"]) == {"type", "detail"}
    )
    # Harness canary: the owner reads the very same id without difficulty.
    assert _get(client, mine).status_code == 200
    assert _get(client, foreign, key=KEY_B).status_code == 200


@pytest.mark.parametrize("playlist_id", ["0", "-1", "abc", "1.5", "true", '"5"', ""])
async def test_bad_playlist_ids_are_422(sync_app, playlist_id):
    """``playlist_id`` required, StrictInt, ≥ 1: nothing is coerced and nothing
    reaches the DB or MA (``true``/``"5"``/``1.5`` are the coercion arms
    StrictInt exists to refuse; a non-int-shaped ``max_bytes`` is the client's
    error too)."""
    client, mock = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    mock.requests.clear()
    response = client.get(MANIFEST, params={"playlist_id": playlist_id}, headers=_bearer(KEY_A))
    assert response.status_code == 422, (playlist_id, response.status_code, response.text)
    assert _item_calls(mock) == []


async def test_missing_playlist_id_is_422(sync_app):
    client, _ = sync_app
    await _seed_credentials(client.app.state.db)
    response = client.get(MANIFEST, headers=_bearer(KEY_A))
    assert response.status_code == 422


# ------------------------------------------------------------- max_bytes arm


@pytest.mark.parametrize("max_bytes", ["0", "1", "999999999", "-1"])
async def test_max_bytes_supplied_is_400_budget_unsupported(sync_app, max_bytes):
    """The frozen refusal: any supplied ``max_bytes`` is an honest 400 with the
    exact body (U4 replaces it when the media map gives sizes meaning), and it
    happens BEFORE any playlist read or MA call."""
    client, mock = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Budget", [ELIGIBLE])
    mock.requests.clear()
    response = _get(client, playlist_id, max_bytes=max_bytes)
    assert response.status_code == 400, response.text
    assert response.json() == BUDGET_UNSUPPORTED
    assert _item_calls(mock) == []


async def test_max_bytes_empty_value_is_still_supplied(sync_app):
    """``?max_bytes=`` supplies the parameter; FastAPI's int parse of the empty
    string is a 422 — the malformed-value arm belongs to validation, while any
    integer is the budget refusal. Both arms are pinned so the boundary between
    them is a decision on record, not an accident."""
    client, _ = sync_app
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Budget", [ELIGIBLE])
    assert _get(client, playlist_id, max_bytes="").status_code == 422


async def test_max_bytes_refusal_is_after_the_gate(sync_app):
    """Order frozen: an unauthenticated ``max_bytes`` request is a 401, not a
    400 — the gate never leaks option support to an anonymous caller."""
    client, _ = sync_app
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Budget", [ELIGIBLE])
    response = client.get(MANIFEST, params={"playlist_id": playlist_id, "max_bytes": "100"})
    assert response.status_code == 401
    assert response.json() == UNAUTHORIZED


# ------------------------------------------------------ invariant 2 (no writes)


async def test_manifest_writes_no_rows_on_any_arm(sync_app, monkeypatch):
    """Invariant 2 across every arm: eligible, streaming, missing-MA, smart,
    delta, 404, 422, 400 — the four mutable tables dump byte-identical
    before and after."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(
        db, USER_A, "ReadOnly", [ELIGIBLE, STREAMING, OUTSIDE, MISSING]
    )
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)
    before = await _snapshot(client)

    assert _get(client, playlist_id).status_code == 200
    version = _get(client, playlist_id).json()["version"]
    assert _get(client, playlist_id, since_version=version).status_code == 200
    assert _get(client, 999_999).status_code == 404
    assert _get(client, playlist_id, key=KEY_B).status_code == 404
    assert _get(client, 0).status_code == 422
    assert _get(client, playlist_id, max_bytes="10").status_code == 400
    assert client.get(MANIFEST, params={"playlist_id": playlist_id}).status_code == 401
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", SHARE_ROOT)
    assert _get(client, playlist_id).status_code == 200

    assert await _snapshot(client) == before


async def test_manifest_reads_no_write_path(sync_app):
    """The static twin of the pin above: the builder imports no writer, so the
    "zero rows written anywhere" claim is about its import surface too."""
    source = Path(manifest_module.__file__).read_text(encoding="utf-8")
    for writer in ("get_or_insert_track", "add_items", "update_playback_stats", "INSERT"):
        assert writer not in source


# ------------------------------------------------------------------- duality


async def test_manifest_is_ingress_dual(sync_app, monkeypatch):
    """Invariants 10/14: identical status AND body for the bare path, the bare
    path carrying the header, and the full prefixed path carrying it — for the
    200, the 401, the 404 and the 400 arms."""
    client, _ = sync_app
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Dual", [ELIGIBLE])
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", MEDIA_ROOT)

    arms = [
        ({"playlist_id": playlist_id}, _bearer(KEY_A)),
        ({"playlist_id": playlist_id}, {}),
        ({"playlist_id": 999_999}, _bearer(KEY_A)),
        ({"playlist_id": playlist_id, "max_bytes": "10"}, _bearer(KEY_A)),
    ]
    for params, headers in arms:
        bare = client.get(MANIFEST, params=params, headers=headers)
        header_on_bare = client.get(MANIFEST, params=params, headers={**headers, **INGRESS})
        prefixed = client.get(
            f"/api/sonduit{MANIFEST}", params=params, headers={**headers, **INGRESS}
        )
        assert bare.status_code == header_on_bare.status_code == prefixed.status_code, params
        assert bare.json() == header_on_bare.json() == prefixed.json(), params


async def test_manifest_still_404s_under_a_foreign_prefix(sync_app):
    """The middleware stays segment-aware; the new route did not change it."""
    client, _ = sync_app
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "P", [])
    response = client.get(
        f"/api/sonduit-extra{MANIFEST}",
        params={"playlist_id": playlist_id},
        headers={**_bearer(KEY_A), **INGRESS},
    )
    assert response.status_code == 404
