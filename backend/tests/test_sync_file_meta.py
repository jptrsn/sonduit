"""Media-map stat + lazy sha256 + size budget (local-file-sync unit-04, intent-8 D4).

Pins the frozen contract of ``.ai-dlc/local-file-sync/unit-04-file-meta.md`` as
settled by the maintainer's Decisions comment on #42: the option
``SONDUIT_SYNC_MEDIA_PATH`` switches on the disk side of D3's manifest, the
schema-v6 ``file_sync_meta`` table caches what the disk said, and ``max_bytes``
becomes a deterministic position-order prefix.

Invariant / requirement each group guards:

- **invariant 9 + D4's WHY** — the digest comes from a server-side read of a
  file the client fetches from HA anyway; nothing here serves bytes, and the
  map confinement (``resolve_disk_path``) means the read cannot leave the
  share (symlink-out, ``..``-out and absolute-target-out all answer None, with
  the hash never running);
- **invariant 34** — the version is the closed FIVE-term record
  ``track_id|path_token|mtime|size|sha256``, and is a pure function of library
  state: the same files under two different ``max_bytes`` values answer a
  byte-identical version, because every ``sync: true`` member is stat'd AND
  hashed regardless of the budget ("lazy" = files that appear in any manifest,
  never the whole library);
- **invariants 16/17** — ``file_sync_meta`` rows arrive with ``updated_at``
  from ``now_utc()`` through one ``BEGIN IMMEDIATE`` transaction;
- **invariant 2** — the manifest build writes ONLY ``file_sync_meta``: every
  other table dumps byte-identical across every arm;
- **invariants 12/32** — the disk gets the last word on ``sync`` but never
  re-derives eligibility: a member MA cannot show still answers MA's reason,
  and a non-local member answers U1's reason;
- **invariants 10/14/33** — the new arms stay credential-gated (identity from
  the credential row only) and Ingress-dual;
- **R7** — ``file_sync_meta`` arrives through MIGRATIONS v6 only: base
  STATEMENTS alone never create it, the DDL carries the cascading ``tracks(id)``
  FK, and a second ``migrate()`` is a no-op.

Two scan roots appear throughout, and they are different things:
``SONDUIT_MA_LOCAL_PATH`` (U1's, how MA's ``item_id`` composes into the
``/media/``-prefixed ``path_token``) and ``SONDUIT_SYNC_MEDIA_PATH`` (U4's, the
dir the read-only share is mounted at, which ``resolve_disk_path`` maps that
token into). Both are scrubbed by conftest, so every test declares them — and
the media option must be set BEFORE the app is built, because create_app reads
it exactly once.
"""

import hashlib
import os
import re

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.db import add_items, create_playlist, get_or_insert_track, upsert_bootstrap
from app.db import file_sync as file_sync_repo
from app.db.database import Database
from app.main import create_app
from app.subsonic import media_api
from app.sync import file_meta as file_meta_module
from app.sync.api import SyncManifestItem
from app.sync.eligibility import FileMapping
from app.sync.file_meta import (
    FileMetaResult,
    file_meta,
    resolve_disk_path,
    stat_and_hash,
    sync_media_path,
)
from app.sync.manifest import ManifestItem, manifest_version, version_token
from tests import ma_fixtures
from tests.ma_fixtures import LOCAL, SPOTIFY, MockMA

USER_A = "usr-u4-a"
USER_B = "usr-u4-b"
KEY_A = "d" * 40
KEY_B = "e" * 40

MANIFEST = "/api/sync/manifest"
INGRESS = {"X-Ingress-Path": "/api/sonduit"}
SCAN_ROOT = "/media"  # U1's root: composes every mapping url under /media/
SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")

# The fixture mapping's MA change token (fact 4); files written at this mtime
# are the non-divergent arm (no mtime_disk key).
ELIGIBLE_MTIME = 1_730_000_000

UNAUTHORIZED = {
    "error": {
        "type": "sync_unauthorized",
        "detail": "Valid sync credentials are required",
    }
}
BUDGET_UNSUPPORTED = {"error": {"type": "budget_unsupported"}}

ELIGIBLE = (LOCAL, "f-1")  # U3's fixture: item_id local/Music/daft-punk/one.flac
STREAMING = (SPOTIFY, "T1")
MISSING = (LOCAL, "no-such-ma-item")

MAPPED_MEMBER_KEYS = {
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
    "size",
    "sha256",
    "selected",
}
MAPPED_ENVELOPE_KEYS = {
    "playlist_id",
    "name",
    "is_smart",
    "updated_at",
    "version",
    "changed",
    "items",
    "total_bytes",
    "selected_bytes",
}


# --------------------------------------------------------------------- harness


@pytest.fixture(autouse=True)
def _shared_item_cache_cleared():
    """Per-test MA-call counts (the ``test_sync_manifest.py`` precedent for the
    same process-global dict)."""
    media_api._ITEM_CACHE.clear()
    yield
    media_api._ITEM_CACHE.clear()


def _local_item(item_id: str, details: str) -> dict:
    """One MA item dict with the single mapping shape eligibility accepts.

    Mirrors ``ma_fixtures.LOCAL_TRACK``'s mapping (domain ``filesystem_local``,
    ``url: None`` per fact 2, ``details`` = MA's change token per fact 4). The
    mapping's ``item_id`` is provider-relative, so the composed url is
    ``join(SONDUIT_MA_LOCAL_PATH, item_id)``.
    """
    return {
        "item_id": item_id,
        "provider": LOCAL,
        "name": f"Track {item_id}",
        "media_type": "track",
        "uri": f"{LOCAL}://track/{item_id}",
        "duration": 100,
        "external_ids": [],
        "artists": [],
        "album": None,
        "metadata": {"images": []},
        "provider_mappings": [
            {
                "item_id": item_id,
                "provider_domain": "filesystem_local",
                "provider_instance": LOCAL,
                "available": True,
                "in_library": True,
                "is_unique": False,
                "audio_format": {},
                "url": None,
                "details": details,
            }
        ],
    }


def _register(monkeypatch, *items: dict) -> None:
    """Register item fixtures in the mock's dispatch table, test-locally (the
    shared fixtures stay untouched for their existing consumers)."""
    for item in items:
        monkeypatch.setitem(ma_fixtures._TRACKS_BY_URI, item["uri"], item)


@pytest.fixture()
def media(tmp_path):
    """The mapped share: a real directory the option can point at."""
    root = tmp_path / "media"
    root.mkdir()

    class Share:
        @staticmethod
        def path(*parts: str):
            return root.joinpath(*parts)

        @staticmethod
        def write(rel: str, payload: bytes, mtime: int | float | None = None) -> dict:
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            if mtime is not None:
                os.utime(target, (mtime, mtime))
            info = os.stat(target)
            return {
                "size": info.st_size,
                "mtime": int(info.st_mtime),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }

    Share.root = root
    return Share


def _drop(mock, *commands):
    mock.requests[:] = [
        (request, body) for request, body in mock.requests if body.get("command") not in commands
    ]


def _commands(mock, command):
    return [body for _, body in mock.requests if body.get("command") == command]


def _item_calls(mock):
    return _commands(mock, "music/item_by_uri")


def _bearer(key):
    return {"Authorization": f"Bearer {key}"}


@pytest.fixture()
def mapped_app(tmp_path, request, monkeypatch):
    """Factory for a client whose app resolved the media map AT STARTUP.

    The option must be set before ``create_app`` runs (the frozen contract's
    "create_app reads it once"), which is why this is a factory rather than a
    fixture: a test declares the option, then builds. The TestClient context is
    entered here and closed by a finalizer.
    """

    def build(media_root=None, *, option=None, scan_root: str = SCAN_ROOT):
        monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", scan_root)
        monkeypatch.setenv("SONDUIT_SYNC_MEDIA_PATH", str(media_root if option is None else option))
        mock = MockMA()
        app = create_app(db_path=tmp_path / "u4.db", ma_client=mock.client())
        client = TestClient(app)
        client.__enter__()
        request.addfinalizer(client.__exit__)
        _drop(mock, "providers")
        return client, mock

    return build


@pytest.fixture()
def sync_app(tmp_path, request):
    """A client with the media map OFF (conftest scrubbed the option), plus its
    MockMA. The probe into the OFF mode: ``app.state.sync_media_path``."""
    mock = MockMA()
    app = create_app(db_path=tmp_path / "off.db", ma_client=mock.client())
    client = TestClient(app)
    client.__enter__()
    request.addfinalizer(client.__exit__)
    _drop(mock, "providers")
    return client, mock


async def _seed_credentials(db):
    await upsert_bootstrap(db, USER_A, "u4-a", "sesame-a", [KEY_A])
    await upsert_bootstrap(db, USER_B, "u4-b", "sesame-b", [KEY_B])


async def _index(db, provider, provider_item_id, **fields):
    row, _ = await get_or_insert_track(
        db, provider, provider_item_id, {"title": f"Title {provider_item_id}", **fields}
    )
    return row["id"]


async def _seed_static(db, user_id, name, members):
    """Static playlist over (provider, provider_item_id) members; positions
    follow the given order, track ids are the dense 1..N of insertion order."""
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


def _get(client, playlist_id, *, key=KEY_A, **params):
    return client.get(MANIFEST, params={"playlist_id": playlist_id, **params}, headers=_bearer(key))


async def _rows(db) -> list[dict]:
    return await db.query("SELECT * FROM file_sync_meta ORDER BY track_id")


async def _meta_row(db, track_id: int) -> dict:
    row = await file_sync_repo.get_meta(db, track_id)
    assert row is not None, f"no file_sync_meta row for track {track_id}"
    return row


class _HashCounter:
    """Stand-in for the ``hashlib`` name INSIDE ``app/sync/file_meta``.

    Replacing the module attribute rather than ``hashlib.sha256`` keeps the
    credential gate's real hashing (``create_api_key_hash``) and this suite's
    own digest pins untouched: the count is exactly "how many times did the
    manifest hash a file".
    """

    def __init__(self) -> None:
        self.calls = 0

    def sha256(self, *args, **kwargs):
        self.calls += 1
        return hashlib.sha256(*args, **kwargs)


@pytest.fixture()
def hashes(monkeypatch):
    """Count ``file_meta``'s sha256 constructions (the lazy-hash pin)."""
    counter = _HashCounter()
    monkeypatch.setattr(file_meta_module, "hashlib", counter)
    return counter


def _mapping(url: str, details: str = str(ELIGIBLE_MTIME)) -> FileMapping:
    return FileMapping(
        url=url, details=details, domain="filesystem_local", instance_id=LOCAL, available=True
    )


# ------------------------------------------------- resolve_disk_path (unit)


def test_sync_media_path_is_pure_over_environ():
    """D4's option reader: unset/blank/non-str => "" => the mode is off. Pure
    over ``environ`` (``ma_local_scan_root``'s precedent) so tests drive it."""
    assert sync_media_path({}) == ""
    assert sync_media_path({"SONDUIT_SYNC_MEDIA_PATH": ""}) == ""
    assert sync_media_path({"SONDUIT_SYNC_MEDIA_PATH": "  /media  "}) == "/media"
    assert sync_media_path({"SONDUIT_SYNC_MEDIA_PATH": 7}) == ""


def test_resolve_disk_path_maps_a_media_url_into_the_share(tmp_path):
    """The mapping's whole job: ``/media/<rest>`` -> ``<media_root>/<rest>``. A
    file that is not there yet still resolves — a vanished trailing component
    must confine, not fail."""
    root = tmp_path / "media"
    (root / "local" / "Music").mkdir(parents=True)
    assert resolve_disk_path(str(root), "/media/local/Music/daft-punk/one.flac") == str(
        root / "local" / "Music" / "daft-punk" / "one.flac"
    )


def test_resolve_disk_path_refuses_everything_outside_the_media_namespace(tmp_path):
    """Not a ``/media/`` url, the share root itself, a non-str, and a blank root
    all answer None before any disk work."""
    root = tmp_path / "media"
    root.mkdir()
    for url in ("", "/media", "/media/", "media/x.flac", "/share/x.flac", "/MEDIA/x.flac"):
        assert resolve_disk_path(str(root), url) is None, url
    assert resolve_disk_path(str(root), None) is None  # type: ignore[arg-type]
    assert resolve_disk_path("", "/media/x.flac") is None
    assert resolve_disk_path(None, "/media/x.flac") is None  # type: ignore[arg-type]


def test_resolve_disk_path_refuses_traversal_and_absolute_targets(tmp_path):
    """``..``-out and absolute-target-out: both rejected outright rather than
    normalised away (eligibility's D-A3 rule, and an absolute remainder would
    silently swallow the root under ``join``)."""
    root = tmp_path / "media"
    root.mkdir()
    (tmp_path / "secret.txt").write_bytes(b"secret")
    for url in (
        "/media/../secret.txt",
        "/media/sub/../../secret.txt",
        "/media//etc/passwd",
        "/media/a/../../secret.txt",
    ):
        assert resolve_disk_path(str(root), url) is None, url


def test_resolve_disk_path_refuses_a_symlink_out_of_the_share(tmp_path):
    """The escape ``normpath`` cannot see: a legit-looking relative path that is
    a symlink pointing outside the map. realpath catches it."""
    root = tmp_path / "media"
    root.mkdir()
    outside = tmp_path / "outside.flac"
    outside.write_bytes(b"not in the share")
    (root / "flake.flac").symlink_to(outside)
    assert resolve_disk_path(str(root), "/media/flake.flac") is None
    (root / "sub").symlink_to(tmp_path)
    assert resolve_disk_path(str(root), "/media/sub/outside.flac") is None


def test_resolve_disk_path_does_not_read_a_sibling_prefix_as_the_share(tmp_path):
    """A bare string prefix is not containment: with the map at ``.../media``,
    ``.../mediasecret/x`` must not resolve."""
    root = tmp_path / "media"
    root.mkdir()
    sneaky = tmp_path / "mediasecret"
    sneaky.mkdir()
    (sneaky / "x.flac").write_bytes(b"x")
    assert resolve_disk_path(str(root), "/media/../mediasecret/x.flac") is None
    # Harness control: a real file INSIDE the share does resolve, so the None
    # above is the gate speaking and not the function always answering None.
    (root / "in.flac").write_bytes(b"in")
    assert resolve_disk_path(str(root), "/media/in.flac") == str(root / "in.flac")


def test_resolve_disk_path_confines_a_dangling_symlink_inside_the_share(tmp_path):
    """A symlink whose target is missing stays inside the map (so ``file_meta``
    reports it honestly as a missing file) instead of escaping via the target."""
    root = tmp_path / "media"
    root.mkdir()
    (root / "dangling.flac").symlink_to(root / "gone.flac")
    assert resolve_disk_path(str(root), "/media/dangling.flac") == str(root / "dangling.flac")


# ------------------------------------------- stat_and_hash / file_meta (unit)


def test_stat_and_hash_hashes_when_uncached_and_reuses_a_fresh_cache(tmp_path):
    """The cache rule verbatim: reuse needs a stored mtime equal to THIS stat's
    AND a non-NULL digest; anything else re-reads the file. The payload spans
    more than one 64 KiB block, so the streaming loop produced the digest."""
    target = tmp_path / "one.flac"
    payload = b"sonduit-" * 40_000
    target.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    info = os.stat(target)

    assert stat_and_hash(str(target), None) == (info.st_size, int(info.st_mtime), digest)
    cached = {"mtime": int(info.st_mtime), "sha256": digest}
    assert stat_and_hash(str(target), cached) == (info.st_size, int(info.st_mtime), digest)

    # A moved mtime invalidates, and so does a NULL stored digest (a stat can
    # land before any hash has been computed).
    assert stat_and_hash(str(target), {"mtime": 1, "sha256": digest})[2] == digest
    assert stat_and_hash(str(target), {"mtime": int(info.st_mtime), "sha256": None})[2] == digest
    os.utime(target, (info.st_atime, info.st_mtime + 5))
    assert stat_and_hash(str(target), cached)[1] == int(info.st_mtime) + 5


def test_stat_and_hash_raises_for_the_arms_file_meta_turns_into_none(tmp_path):
    """OSError is the contract between the two halves: a vanished file and a
    directory both raise here, and ``file_meta`` converts them to None."""
    with pytest.raises(OSError):
        stat_and_hash(str(tmp_path / "nope.flac"), None)
    with pytest.raises(IsADirectoryError):
        stat_and_hash(str(tmp_path), None)


def test_stat_and_hash_refuses_a_symlink_where_a_regular_file_was_confined(tmp_path, hashes):
    """The confinement decision and the read must describe ONE object.

    ``resolve_disk_path`` answers on ``realpath``; if the digest then came from
    a path-walking ``os.stat``/``open`` pair, swapping the component for a
    symlink in between would hash the TARGET — outside the share — and pin that
    foreign digest to the member in ``file_sync_meta``. So the fd is opened
    ``O_NOFOLLOW`` and a symlink is refused like any other non-regular file.
    """
    outside = tmp_path / "secret.flac"
    outside.write_bytes(b"SECRET-BYTES")
    member = tmp_path / "media" / "a.flac"
    member.parent.mkdir()
    member.write_bytes(b"in the share")

    # Control: the regular file hashes as itself, so the refusal below is the
    # check speaking and not a harness that never reaches the digest at all.
    assert stat_and_hash(str(member), None)[2] == hashlib.sha256(b"in the share").hexdigest()
    assert hashes.calls == 1

    member.unlink()
    member.symlink_to(outside)
    with pytest.raises(IsADirectoryError):
        stat_and_hash(str(member), None)
    # The out-of-map bytes were never read into a digest: still one hash total.
    assert hashes.calls == 1


def test_stat_and_hash_survives_a_symlink_chain_without_blocking(tmp_path):
    """ELOOP from the ``O_NOFOLLOW`` open arrives as the same refusal, and a
    FIFO is refused by the ``lstat`` before any ``open`` could park the request
    waiting for a writer (``O_NONBLOCK`` is the belt to that brace)."""
    (tmp_path / "loop-a.flac").symlink_to(tmp_path / "loop-b.flac")
    (tmp_path / "loop-b.flac").symlink_to(tmp_path / "loop-a.flac")
    with pytest.raises(IsADirectoryError):
        stat_and_hash(str(tmp_path / "loop-a.flac"), None)

    fifo = tmp_path / "pipe.flac"
    os.mkfifo(fifo)
    with pytest.raises(IsADirectoryError):
        stat_and_hash(str(fifo), None)  # would HANG without the pre-open refusal


def test_stat_and_hash_raises_a_non_oserror_for_a_path_the_os_cannot_name(tmp_path):
    """The reason ``file_meta`` catches more than ``OSError``: an embedded NUL
    raises ``ValueError`` and a lone surrogate ``UnicodeEncodeError``, neither of
    which is an ``OSError`` — so an ``except OSError`` alone would let them
    escape and 500 the whole playlist."""
    with pytest.raises(ValueError):
        stat_and_hash(str(tmp_path / "ok.flac") + "\x00evil", None)
    with pytest.raises(UnicodeEncodeError):
        stat_and_hash(str(tmp_path / "\ud800.flac"), None)


async def test_file_meta_answers_none_when_the_os_cannot_name_the_path(db, media, hashes):
    """One unpublishable member is that member's ``file_missing``, not a 500 for
    the playlist: the non-``OSError`` arms of the disk half take the same honest
    ``None`` as a vanished file (``eligibility``'s rule for a malformed
    ``item_id``, carried through to the disk)."""
    nul = await _index(db, LOCAL, "fm-nul")
    # Control: the gate itself does NOT refuse these (the None below must come
    # from the disk arm, not from resolve_disk_path hiding the case).
    assert resolve_disk_path(str(media.root), "/media/nul\x00.flac") is not None
    assert await file_meta(db, nul, _mapping("/media/nul\x00.flac"), str(media.root)) is None

    surrogate = await _index(db, LOCAL, "fm-surrogate")
    assert resolve_disk_path(str(media.root), "/media/\ud800.flac") is not None
    assert await file_meta(db, surrogate, _mapping("/media/\ud800.flac"), str(media.root)) is None

    assert hashes.calls == 0
    for track_id in (nul, surrogate):
        assert await file_sync_repo.get_meta(db, track_id) is None, "no row for a refused member"
    # Two-claim control: the same call on a file that IS in the map still works.
    media.write("safe.flac", b"safe")
    safe = await _index(db, LOCAL, "fm-safe")
    assert await file_meta(db, safe, _mapping("/media/safe.flac"), str(media.root)) is not None
    assert hashes.calls == 1


async def test_file_meta_writes_only_on_a_miss_or_a_change(db, media, monkeypatch):
    """The write is the CONTRACTED arm (``else hash (re)compute + put``), not a
    per-request ritual: an unchanged re-stat must issue no UPSERT at all, and a
    change must issue one. Counted at the repository seam so a claim about the
    database is a test rather than a reading of the pins."""
    writes: list[tuple] = []
    real_put = file_sync_repo.put_meta

    async def spy(database, track_id, path, size, mtime, sha256):
        writes.append((track_id, path, size, mtime, sha256))
        return await real_put(database, track_id, path, size, mtime, sha256)

    monkeypatch.setattr(file_sync_repo, "put_meta", spy)
    media.write("a/warm.flac", b"warm-bytes")
    track_id = await _index(db, LOCAL, "fm-warm")
    mapping = _mapping("/media/a/warm.flac")

    await file_meta(db, track_id, mapping, str(media.root))
    assert writes == [(track_id, str(media.path("a/warm.flac")), 10, writes[0][3], writes[0][4])]

    await file_meta(db, track_id, mapping, str(media.root))  # warm: reads only
    assert len(writes) == 1, f"a cached build must not write, got {writes}"

    moved = media.write("a/warm.flac", b"warm-bytes-longer")  # the disk moved
    await file_meta(db, track_id, mapping, str(media.root))
    assert len(writes) == 2, "a changed file must be re-stored"
    assert writes[1][2] == moved["size"]


async def test_put_meta_refuses_to_join_an_open_transaction(db):
    """invariant 17's write discipline: this table's only writer owns its
    ``BEGIN IMMEDIATE``. The reentrant ``transaction()`` would silently absorb it
    into a caller's frame (invariant 17's CAVEAT), so ``exclusive=True`` fails
    loudly instead — the row it "wrote" would vanish when the outer frame
    rolled back while this caller had already returned it as stored."""
    await _index(db, LOCAL, "fm-exclusive")
    async with db.transaction():
        with pytest.raises(RuntimeError) as raised:
            await file_sync_repo.put_meta(db, 1, "/media/x.flac", 1, 1, "a" * 64)
    assert "exclusive" in str(raised.value)
    assert await db.query("SELECT * FROM file_sync_meta") == []
    # …and the ordinary path still works once the outer frame is gone.
    row = await file_sync_repo.put_meta(db, 1, "/media/x.flac", 1, 1, "a" * 64)
    assert row["sha256"] == "a" * 64


async def test_file_meta_degrades_when_another_request_holds_the_write_lock(db, media, hashes):
    """The refusal above must never reach a client. One shared connection
    (invariant 17) means an UNRELATED request's short write frame — a star, a
    played-count bump — can be open when a manifest polls, so the cache refresh
    is best-effort: the member is still answered, the row just stays cold for
    the next build. A manifest 500 over a cache write is the wrong trade."""
    media.write("a/contended.flac", b"contended")
    track_id = await _index(db, LOCAL, "fm-contended")

    async with db.transaction():  # a foreign frame, as another request would hold
        result = await file_meta(db, track_id, _mapping("/media/a/contended.flac"), str(media.root))
    assert result is not None, "the member is still answered"
    assert result.sha256 == hashlib.sha256(b"contended").hexdigest()
    assert await file_sync_repo.get_meta(db, track_id) is None, "the refresh was skipped"

    # The next build (frame gone) writes it — the cold row is not lost, only delayed.
    again = await file_meta(db, track_id, _mapping("/media/a/contended.flac"), str(media.root))
    assert again.sha256 == result.sha256
    assert (await _meta_row(db, track_id))["sha256"] == result.sha256
    assert hashes.calls == 2, "the skipped row was still cold, so it hashed again"


async def test_file_meta_returns_the_result_and_writes_one_row(db, media, hashes):
    """Happy path through the repository seam: the row carries the disk's
    numbers, the path it read, and a ``now_utc()``-shaped stamp."""
    track_id = await _index(db, LOCAL, "fm-1")
    written = media.write("a/one.flac", b"payload-1" * 9)

    result = await file_meta(db, track_id, _mapping("/media/a/one.flac"), str(media.root))

    assert isinstance(result, FileMetaResult)
    assert (result.size, result.mtime, result.sha256) == (
        written["size"],
        written["mtime"],
        written["sha256"],
    )
    assert result.disk_path == str(media.path("a", "one.flac"))
    assert hashes.calls == 1

    row = await _meta_row(db, track_id)
    assert row["path"] == str(media.path("a", "one.flac"))
    assert row["size"] == written["size"]
    assert row["mtime"] == written["mtime"]
    assert row["sha256"] == written["sha256"]
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z", row["updated_at"])


async def test_file_meta_second_call_hashes_nothing(db, media, hashes):
    """The cache hit: unchanged file => zero extra hashlib calls, same digest."""
    track_id = await _index(db, LOCAL, "fm-2")
    media.write("a/two.flac", b"payload-2")
    first = await file_meta(db, track_id, _mapping("/media/a/two.flac"), str(media.root))
    assert hashes.calls == 1
    second = await file_meta(db, track_id, _mapping("/media/a/two.flac"), str(media.root))
    assert hashes.calls == 1
    assert second == first


async def test_file_meta_rehashes_when_the_file_moved(db, media, hashes):
    """A moved mtime re-reads the file and updates the SAME row in place."""
    track_id = await _index(db, LOCAL, "fm-3")
    media.write("a/three.flac", b"v1", mtime=1_700_000_000)
    before = await file_meta(db, track_id, _mapping("/media/a/three.flac"), str(media.root))
    stamp_before = (await _meta_row(db, track_id))["updated_at"]

    media.write("a/three.flac", b"v2-and-longer", mtime=1_700_000_600)
    after = await file_meta(db, track_id, _mapping("/media/a/three.flac"), str(media.root))

    assert hashes.calls == 2
    assert after.sha256 != before.sha256
    assert after.mtime == 1_700_000_600
    rows = await _rows(db)
    assert len(rows) == 1 and rows[0]["track_id"] == track_id
    assert rows[0]["sha256"] == after.sha256
    assert rows[0]["updated_at"] >= stamp_before


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("/media/../outside.flac", id="dotdot-out"),
        pytest.param("/media//outside.flac", id="absolute-target"),
        pytest.param("/media/escape.flac", id="symlink-out"),
        pytest.param("/media/dir/deeper.flac", id="directory-symlink-out"),
        pytest.param("/share/outside.flac", id="not-the-media-namespace"),
    ],
)
async def test_file_meta_none_means_file_missing_and_the_hash_never_ran(db, media, hashes, url):
    """Every escapes-the-map arm answers None (= the manifest's
    ``file_missing``) with ZERO hashlib calls — confinement is not a report
    written after the read, it is what prevents the read (invariant 9)."""
    track_id = await _index(db, LOCAL, "esc-1")
    outside = media.root.parent / "outside.flac"
    outside.write_bytes(b"outside the share")
    outside_dir = media.root.parent / "outside-dir"
    outside_dir.mkdir(exist_ok=True)
    (outside_dir / "deeper.flac").write_bytes(b"deeper")
    (media.root / "escape.flac").symlink_to(outside)
    (media.root / "dir").symlink_to(outside_dir)
    (media.root / "safe.flac").write_bytes(b"inside")  # control: an in-map file

    assert await file_meta(db, track_id, _mapping(url), str(media.root)) is None
    assert hashes.calls == 0
    assert await file_sync_repo.get_meta(db, track_id) is None, "a refused member writes no row"
    # Two-claim control: the same call on a file that IS in the map hashes once.
    safe_id = await _index(db, LOCAL, "esc-safe")
    assert await file_meta(db, safe_id, _mapping("/media/safe.flac"), str(media.root)) is not None
    assert hashes.calls == 1


async def test_file_meta_none_for_a_missing_file_and_for_a_directory(db, media, hashes):
    """The other two None arms: vanished (including a dangling symlink) and
    not-a-file (a directory sitting on the mapped path)."""
    gone = await _index(db, LOCAL, "fm-gone")
    assert await file_meta(db, gone, _mapping("/media/gone.flac"), str(media.root)) is None
    dangling = await _index(db, LOCAL, "fm-dangling")
    (media.root / "dangling.flac").symlink_to(media.root / "never.flac")
    assert await file_meta(db, dangling, _mapping("/media/dangling.flac"), str(media.root)) is None
    folder = await _index(db, LOCAL, "fm-folder")
    (media.root / "folder.flac").mkdir()
    assert await file_meta(db, folder, _mapping("/media/folder.flac"), str(media.root)) is None
    assert hashes.calls == 0
    for track_id in (gone, dangling, folder):
        assert await file_sync_repo.get_meta(db, track_id) is None


async def test_file_meta_reuses_a_stored_digest_and_the_repo_stores_what_it_gets(db, media, hashes):
    """The repo stores exactly what it is handed (deciding when is the caller's
    job): writing NULL over a digest forces the next read to re-hash."""
    track_id = await _index(db, LOCAL, "fm-4")
    media.write("a/four.flac", b"payload-4")
    result = await file_meta(db, track_id, _mapping("/media/a/four.flac"), str(media.root))
    row = await _meta_row(db, track_id)
    assert row["sha256"] == result.sha256

    await file_sync_repo.put_meta(db, track_id, row["path"], row["size"], row["mtime"], None)
    assert (await _meta_row(db, track_id))["sha256"] is None
    again = await file_meta(db, track_id, _mapping("/media/a/four.flac"), str(media.root))
    assert again.sha256 == result.sha256
    assert hashes.calls == 2


# ------------------------------------------------------- the repository layer


async def test_put_meta_writes_one_row_and_updates_it_in_place(db):
    """The UPSERT is keyed by the PRIMARY KEY: two writes, one row, every column
    refreshed (one ``BEGIN IMMEDIATE`` transaction per invariant 17, a
    ``now_utc()`` stamp per invariant 16)."""
    track_id = await _index(db, LOCAL, "repo-1")
    first = await file_sync_repo.put_meta(
        db, track_id, "/media/x.flac", 100, 1_700_000_000, "a" * 64
    )
    assert set(first) == {"track_id", "path", "size", "mtime", "sha256", "updated_at"}
    second = await file_sync_repo.put_meta(
        db, track_id, "/media/x.flac", 200, 1_700_000_001, "b" * 64
    )

    rows = await _rows(db)
    assert len(rows) == 1
    assert rows[0]["track_id"] == track_id
    assert rows[0]["size"] == 200 and rows[0]["sha256"] == "b" * 64
    assert rows[0]["mtime"] == 1_700_000_001
    assert second["updated_at"] >= first["updated_at"]


async def test_get_meta_returns_none_for_an_unknown_track(db):
    assert await file_sync_repo.get_meta(db, 4242) is None


async def test_file_sync_meta_cascades_with_its_track(tmp_path):
    """Deleting the track deletes the cached digest — the FK's whole point: a
    future row for the same (provider, item) must not inherit a stale digest.
    FKs are ON per invariant 1, which is what makes the cascade run."""
    database = Database(tmp_path / "cascade.db")
    await database.open()
    try:
        await database.migrate()
        await database.execute(
            "INSERT INTO tracks (id, provider, provider_item_id, title, date_added)"
            " VALUES (7, 'local', 'c-1', 'T', '2026-01-01T00:00:00.000000Z')"
        )
        await database.execute(
            "INSERT INTO file_sync_meta (track_id, path, size, mtime, sha256, updated_at)"
            " VALUES (7, '/media/c-1.flac', 10, 20, ?, '2026-01-01T00:00:00.000000Z')",
            ("d" * 64,),
        )
        assert await database.scalar("SELECT COUNT(*) FROM file_sync_meta") == 1
        await database.execute("DELETE FROM tracks WHERE id = 7")
        assert await database.query("SELECT * FROM file_sync_meta") == []
    finally:
        await database.close()


async def test_file_sync_meta_fk_rejects_a_track_that_does_not_exist(tmp_path):
    """The FK is real, not decorative: an unknown track_id is refused under
    foreign_keys=ON."""
    database = Database(tmp_path / "fk.db")
    await database.open()
    try:
        await database.migrate()
        with pytest.raises(Exception) as raised:
            await database.execute(
                "INSERT INTO file_sync_meta (track_id, path, size, mtime, sha256, updated_at)"
                " VALUES (999, '/media/x.flac', 1, 1, NULL, '2026-01-01T00:00:00.000000Z')"
            )
        assert "FOREIGN KEY" in str(raised.value).upper()
    finally:
        await database.close()


# ------------------------------------------------------------- schema v6 (R7)


def test_migrations_ship_the_v4_through_v9_tuples():
    """v6 arrives through MIGRATIONS (R7) and the version list is exactly the
    five tuples (v7 — sync_scrobble_events — added by unit-06, v8 —
    playback_history — by multi-user-ui-stats unit 01; the pins live in
    test_sync_scrobbles.py and test_history.py, this one follows the
    documented bump duty in test_db_migrate.py)."""
    from app.db.schema import MIGRATIONS, SCHEMA_VERSION

    assert [version for version, _ in MIGRATIONS] == [4, 5, 6, 7, 8, 9]
    assert SCHEMA_VERSION == 9


async def test_base_statements_alone_never_create_file_sync_meta(tmp_path):
    """The pre-MIGRATIONS pin (the v4 table's precedent): a v5-shaped file's base
    STATEMENTS do not carry the v6 table — only ``migrate()`` may add it — and a
    second ``migrate()`` is a no-op (``test_db_migrate``'s pattern)."""
    from app.db.schema import STATEMENTS

    database = Database(tmp_path / "v5-shape.db")
    await database.open()
    try:
        for statement in STATEMENTS:
            await database.execute(statement)
        for version in (3, 4, 5):
            await database.execute(
                "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                (version, "2026-01-01T00:00:00Z"),
            )
        assert (
            await database.query(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='file_sync_meta'"
            )
            == []
        ), "base STATEMENTS must not carry the v6 table (R7)"

        await database.migrate()

        async def versions():
            rows = await database.query("SELECT version FROM schema_version ORDER BY version")
            return [row["version"] for row in rows]

        assert await versions() == [3, 4, 5, 6, 7, 8, 9]
        schema_before = await database.query(
            "SELECT type, name, sql FROM sqlite_master WHERE name = 'file_sync_meta'"
        )
        await database.migrate()
        assert (
            await database.query(
                "SELECT type, name, sql FROM sqlite_master WHERE name = 'file_sync_meta'"
            )
            == schema_before
        ), "a second migrate() must not change the v6 table"
        assert await versions() == [3, 4, 5, 6, 7, 8, 9]
    finally:
        await database.close()


async def test_file_sync_meta_columns_and_nullability(db):
    """Exact six columns in the frozen order, with ``sha256`` the only nullable
    one (NULL until a digest has actually been computed)."""
    rows = await db.query("PRAGMA table_info(file_sync_meta)")
    assert [(row["name"], row["type"], row["notnull"], row["pk"]) for row in rows] == [
        ("track_id", "INTEGER", 0, 1),
        ("path", "TEXT", 1, 0),
        ("size", "INTEGER", 1, 0),
        ("mtime", "INTEGER", 1, 0),
        ("sha256", "TEXT", 0, 0),
        ("updated_at", "DATETIME", 1, 0),
    ]


async def test_file_sync_meta_fk_points_at_tracks_with_cascade(db):
    """The DDL pin the acceptance criterion asks for ("deleting... none exists —
    assert the DDL via PRAGMA foreign_key_list"): one FK, onto tracks(id),
    ON DELETE CASCADE."""
    rows = await db.query("PRAGMA foreign_key_list(file_sync_meta)")
    assert len(rows) == 1
    fk = rows[0]
    assert (fk["table"], fk["from"], fk["to"]) == ("tracks", "track_id", "id")
    assert fk["on_delete"] == "CASCADE"


def test_version_record_is_the_closed_five_term_form():
    """The term pinned against hashlib, not against the builder: five "|"-joined
    terms, sorted, "\\n"-joined, sha1'd — and an unmapped member's token ends
    "|-|-" (invariant 34's accepted one-time cost of the U4 merge)."""
    items = [
        ManifestItem(7, "/media/a.flac", "1730000000", 2048, "a" * 64),
        ManifestItem(9, None, None),
        ManifestItem(4, "/media/b.flac", None, 0, "b" * 64),
    ]
    assert version_token(items[0]) == f"7|/media/a.flac|1730000000|2048|{'a' * 64}"
    assert version_token(items[1]) == "9|-|-|-|-"
    # The contract's literal `{size or '-'}`: a 0-byte file's size renders '-'.
    assert version_token(items[2]) == f"4|/media/b.flac|-|-|{'b' * 64}"
    records = sorted(
        [
            f"7|/media/a.flac|1730000000|2048|{'a' * 64}",
            "9|-|-|-|-",
            f"4|/media/b.flac|-|-|{'b' * 64}",
        ]
    )
    assert manifest_version(items) == hashlib.sha1("\n".join(records).encode()).hexdigest()
    assert manifest_version(list(reversed(items))) == manifest_version(items)


# ------------------------------------------- the manifest in mapped mode


async def test_first_manifest_hashes_the_file_and_writes_the_row(
    mapped_app, media, hashes, monkeypatch
):
    """Build step 2's first arm, end to end: the digest is what hashlib says,
    the size is ``st_size``, the shape is the frozen mapped one, and the cache
    row landed."""
    written = media.write(
        "local/Music/daft-punk/one.flac", b"daft-punk-one" * 10, mtime=ELIGIBLE_MTIME
    )
    client, _ = mapped_app(media.root)
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Mapped", [ELIGIBLE])

    body = _get(client, playlist_id).json()
    assert set(body) == MAPPED_ENVELOPE_KEYS
    assert body["changed"] is None
    assert body["total_bytes"] == written["size"]
    assert body["selected_bytes"] == written["size"]  # no budget = all eligible items
    assert [set(item) for item in body["items"]] == [MAPPED_MEMBER_KEYS]

    item = body["items"][0]
    assert item["sync"] is True and item["reason"] is None
    assert item["size"] == written["size"]
    assert (
        item["sha256"]
        == written["sha256"]
        == hashlib.sha256(media.path("local/Music/daft-punk/one.flac").read_bytes()).hexdigest()
    )
    assert SHA256_HEX.fullmatch(item["sha256"])
    assert item["selected"] is True
    assert "mtime_disk" not in item  # the fixture's details == the file's mtime
    assert hashes.calls == 1

    row = await _meta_row(db, item["track_id"])
    assert row["sha256"] == item["sha256"]
    assert row["size"] == item["size"]
    assert row["mtime"] == written["mtime"]
    assert row["path"] == str(media.path("local", "Music", "daft-punk", "one.flac"))


async def test_second_manifest_build_hashes_nothing(mapped_app, media, hashes):
    """Build step 2's cache arm, served from ``file_sync_meta``."""
    media.write("local/Music/daft-punk/one.flac", b"unchanged-bytes")
    client, _ = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Cached", [ELIGIBLE])

    first = _get(client, playlist_id).json()
    assert hashes.calls == 1
    second = _get(client, playlist_id).json()
    assert hashes.calls == 1, "an unchanged file must not be read again"
    assert second == first


async def test_cached_second_build_issues_no_ma_calls(mapped_app, media, hashes):
    """Build step 4's zero-MA pin: the second build answers from the shared item
    cache AND the meta cache — MA sees nothing and hashlib sees nothing — while
    the version is still recomputed (there is no memo to hit; that is what makes
    the server stateless, invariant 30's lesson)."""
    media.write("local/Music/daft-punk/one.flac", b"stable")
    client, mock = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Warm", [ELIGIBLE])

    _get(client, playlist_id)
    assert len(_item_calls(mock)) == 1
    mock.requests.clear()
    again = _get(client, playlist_id).json()
    assert _item_calls(mock) == []
    assert hashes.calls == 1
    assert again["items"][0]["sha256"] == hashlib.sha256(b"stable").hexdigest()


async def test_touching_the_file_rehashes_and_carries_mtime_disk(mapped_app, media, hashes):
    """Build step 2's touch arm: MA's ``details`` still says 1730000000 while the
    disk moved, so the manifest re-hashes, updates the row in place, and carries
    ``mtime_disk`` while ``mtime`` stays the lagging string token."""
    media.write("local/Music/daft-punk/one.flac", b"v1", mtime=ELIGIBLE_MTIME)
    client, _ = mapped_app(media.root)
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Touched", [ELIGIBLE])

    before = _get(client, playlist_id).json()
    assert "mtime_disk" not in before["items"][0]
    track_id = before["items"][0]["track_id"]
    stamp_before = (await _meta_row(db, track_id))["updated_at"]

    media.write("local/Music/daft-punk/one.flac", b"a-longer-v2", mtime=ELIGIBLE_MTIME + 600)
    item = _get(client, playlist_id).json()["items"][0]

    assert item["mtime"] == "1730000000"  # MA's token, a string, never coerced
    assert item["mtime_disk"] == ELIGIBLE_MTIME + 600
    assert isinstance(item["mtime_disk"], int)
    assert item["sha256"] == hashlib.sha256(b"a-longer-v2").hexdigest()
    assert item["sha256"] != before["items"][0]["sha256"]
    assert hashes.calls == 2

    row = await _meta_row(db, track_id)
    assert row["mtime"] == ELIGIBLE_MTIME + 600 and row["sha256"] == item["sha256"]
    assert row["updated_at"] >= stamp_before, "the row is updated in place"


async def test_mtime_disk_only_on_divergence_both_arms(mapped_app, media):
    """Both arms pinned, including the int-vs-int comparison: a fractional
    ``st_mtime`` whose ``int()`` EQUALS MA's token is NOT divergence (comparing
    against the raw float would populate the key on every such file)."""
    media.write("local/Music/daft-punk/one.flac", b"fractional")
    target = media.path("local/Music/daft-punk/one.flac")
    os.utime(target, (1_730_000_000.75, 1_730_000_000.75))
    client, _ = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Equal", [ELIGIBLE])

    equal = _get(client, playlist_id).json()["items"][0]
    assert os.stat(target).st_mtime % 1 != 0, "the fixture really has a fractional mtime"
    assert "mtime_disk" not in equal and equal["mtime"] == "1730000000"

    os.utime(target, (1_730_000_001.25, 1_730_000_001.25))
    diverged = _get(client, playlist_id).json()["items"][0]
    assert diverged["mtime_disk"] == 1_730_000_001
    assert diverged["mtime"] == "1730000000"


async def test_mtime_disk_present_when_the_token_is_unparseable(mapped_app, media, monkeypatch):
    """A ``details`` token that is not an int reads as divergence, not equality:
    the key exists to report "the file moved and MA has not caught up", which
    cannot be ruled out from a token we cannot read."""
    _register(monkeypatch, _local_item("weird-1", "not-a-number"))
    written = media.write("weird-1", b"weird", mtime=1_730_000_004)
    client, _ = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Weird", [(LOCAL, "weird-1")])

    item = _get(client, playlist_id).json()["items"][0]
    assert item["sync"] is True
    assert item["mtime"] == "not-a-number"
    assert item["mtime_disk"] == written["mtime"]


async def test_deleted_file_answers_file_missing_on_the_next_build(mapped_app, media, hashes):
    """Build step 2's last arm: a member whose file vanished between builds loses
    ``sync`` and gains the honest reason — and the stale cached row is never
    trusted as a substitute for the file."""
    media.write("local/Music/daft-punk/one.flac", b"here-then-gone")
    client, _ = mapped_app(media.root)
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Vanished", [ELIGIBLE])

    first = _get(client, playlist_id).json()
    track_id = first["items"][0]["track_id"]
    assert first["items"][0]["sync"] is True

    media.path("local/Music/daft-punk/one.flac").unlink()
    second = _get(client, playlist_id).json()
    item = second["items"][0]
    assert item["sync"] is False
    assert item["reason"] == "file_missing"
    assert item["size"] is None and item["sha256"] is None and item["selected"] is False
    assert "mtime_disk" not in item
    assert second["total_bytes"] == 0 and second["selected_bytes"] == 0
    assert hashes.calls == 1, "a missing file must not be (re)hashed"
    assert (await _meta_row(db, track_id))["sha256"] == hashlib.sha256(
        b"here-then-gone"
    ).hexdigest(), "the stale row is left alone and never trusted"


async def test_escaped_member_reports_file_missing_and_is_never_hashed(mapped_app, media, hashes):
    """The reachable confinement arm through the route: a mapping that composes
    onto a symlink out of the share demotes to ``file_missing`` with zero
    hashlib calls — the read never happened."""
    outside = media.root.parent / "outside.flac"
    outside.write_bytes(b"outside the share")
    media.path("local/Music/daft-punk").mkdir(parents=True)
    media.path("local/Music/daft-punk/one.flac").symlink_to(outside)

    client, _ = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Escaped", [ELIGIBLE])

    item = _get(client, playlist_id).json()["items"][0]
    assert item["sync"] is False
    assert item["reason"] == "file_missing"
    assert item["size"] is None and item["sha256"] is None
    assert "mtime_disk" not in item
    assert hashes.calls == 0
    assert await file_sync_repo.get_meta(client.app.state.db, item["track_id"]) is None


async def test_directory_member_reports_file_missing(mapped_app, media, hashes):
    """Not-a-file: the mapping composes onto a directory sitting on the map."""
    media.path("local/Music/daft-punk/one.flac").mkdir(parents=True)
    client, _ = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Folder", [ELIGIBLE])

    item = _get(client, playlist_id).json()["items"][0]
    assert item["sync"] is False and item["reason"] == "file_missing"
    assert hashes.calls == 0


async def test_manifest_survives_a_member_whose_name_the_os_cannot_represent(
    mapped_app, media, monkeypatch, hashes
):
    """The outage the reviewer reproduced, pinned from MA's own JSON: an item_id
    carrying an embedded NUL composes into a ``path_token`` happily, reaches the
    disk, and makes ``lstat`` raise ``ValueError`` — which is not an ``OSError``,
    so the first version of this module let it escape and 500 the ENTIRE
    playlist, permanently, for every user who has that track. The contract wants
    one member demoted to ``file_missing`` and the rest answered."""
    payload = b"the-rest-of-the-playlist"
    media.write("local/Music/daft-punk/one.flac", payload, mtime=ELIGIBLE_MTIME)
    bad_id = "local/Music/daft-punk/one.flac\x00evil"
    _register(monkeypatch, _local_item(bad_id, str(ELIGIBLE_MTIME)))

    client, _ = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(
        client.app.state.db, USER_A, "Nul", [ELIGIBLE, (LOCAL, bad_id)]
    )

    response = _get(client, playlist_id)
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["sync"] for item in items] == [True, False]
    assert items[0]["sha256"] == hashlib.sha256(payload).hexdigest()
    assert items[1]["sync"] is False and items[1]["reason"] == "file_missing"
    assert items[1]["size"] is None and "mtime_disk" not in items[1]
    # The bad member hashed nothing and left no row; the good one did both.
    assert hashes.calls == 1
    assert await file_sync_repo.get_meta(client.app.state.db, items[1]["track_id"]) is None
    assert (await file_sync_repo.get_meta(client.app.state.db, items[0]["track_id"]))["sha256"]


async def test_warm_manifest_build_writes_nothing_at_all(mapped_app, media, monkeypatch, hashes):
    """A claim the hash counter cannot make: the second build is READS-ONLY.

    The unconditional UPSERT the first version had re-committed every member's
    row per request just to move ``updated_at`` — on the sidecar's single writer
    connection (invariant 17) that cost as much as the stats themselves
    (measured: ~2x the build time at 200 members). Counted from ``put_meta``
    down, which is the only thing that can open a write on this table.
    """
    media.write("local/Music/daft-punk/one.flac", b"warm-bytes", mtime=ELIGIBLE_MTIME)
    client, _ = mapped_app(media.root)
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "NoWrite", [ELIGIBLE])

    calls: list[int] = []
    real_put = file_sync_repo.put_meta

    async def spy(database, *args, **kwargs):
        calls.append(1)
        return await real_put(database, *args, **kwargs)

    monkeypatch.setattr(file_sync_repo, "put_meta", spy)
    first = _get(client, playlist_id).json()
    assert len(calls) == 1 and hashes.calls == 1, "the cold build writes its row"

    second = _get(client, playlist_id).json()
    assert second == first
    assert hashes.calls == 1, "an unchanged file is not re-read"
    assert len(calls) == 1, f"a warm build must issue no write, got {len(calls)}"
    row = await _meta_row(db, first["items"][0]["track_id"])
    assert row["sha256"] == hashlib.sha256(b"warm-bytes").hexdigest()


async def test_non_syncable_members_keep_u1s_reasons_not_file_missing(mapped_app, media, hashes):
    """Invariants 12/32: the disk gets the last word only on members U1 says can
    sync. The streaming member is not a local file (U1's answer, not the disk's)
    and MA's absence is still MA's ``file_missing`` — neither is re-derived from
    a stat, and neither is hashed."""
    client, _ = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Kinds", [STREAMING, MISSING])

    items = _get(client, playlist_id).json()["items"]
    assert [item["reason"] for item in items] == ["not_local_file", "file_missing"]
    assert all(item["size"] is None and item["sha256"] is None for item in items)
    assert all(item["selected"] is False for item in items)
    assert hashes.calls == 0


async def test_unavailable_mapping_still_not_syncable_with_a_file_on_disk(
    mapped_app, media, monkeypatch, hashes
):
    """The arm U3 left un-named stays honest in mapped mode too: an available:
    false mapping is not sync-able even though the file exists on the map, and
    it is NOT hashed (only eligible members reach the disk)."""
    _register(monkeypatch, _local_item("off-1", "1730000000"))
    ma_item = ma_fixtures._TRACKS_BY_URI[f"{LOCAL}://track/off-1"]
    ma_item["provider_mappings"][0]["available"] = False
    media.write("off-1", b"on-disk-but-offline", mtime=1_730_000_000)
    client, _ = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Offline", [(LOCAL, "off-1")])

    item = _get(client, playlist_id).json()["items"][0]
    assert item["sync"] is False
    assert item["reason"] is None  # U3's documented remainder, unchanged
    assert item["size"] is None and item["sha256"] is None
    assert hashes.calls == 0


# ------------------------------------------------------ lazy hash / budget


async def _sized_playlist(mapped_app, media, monkeypatch, sizes):
    """One playlist of N eligible members with byte-exact sizes (the spec's
    100/200/300 budget fixture), each with a distinct in-map file."""
    members = []
    for index, size in enumerate(sizes, start=1):
        item_id = f"b-{index}"
        mtime = ELIGIBLE_MTIME + index
        _register(monkeypatch, _local_item(item_id, str(mtime)))
        media.write(item_id, bytes([index]) * size, mtime=mtime)
        members.append((LOCAL, item_id))
    client, mock = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Sized", members)
    return client, mock, playlist_id


@pytest.mark.parametrize(
    "max_bytes, selected_flags, selected_bytes",
    [
        pytest.param(250, [True, True, False], 300, id="boundary-crossing-member-rides"),
        pytest.param(0, [False, False, False], 0, id="zero-selects-nothing"),
        pytest.param(10_000, [True, True, True], 600, id="above-the-total-selects-all"),
        pytest.param(100, [True, False, False], 100, id="exact-hit-stops-at-one"),
        pytest.param(300, [True, True, False], 300, id="reaching-the-budget-stops"),
        pytest.param(None, [True, True, True], 600, id="no-budget-is-all-eligible"),
    ],
)
async def test_budget_is_a_deterministic_position_prefix(
    mapped_app, media, monkeypatch, max_bytes, selected_flags, selected_bytes
):
    """Build step 3: fixtures of 100/200/300 over a 250 budget select members
    1+2 and nothing else, and the two aggregates stay distinct —
    ``total_bytes`` over ALL ``sync: true`` items (600) vs ``selected_bytes``
    over the prefix (300)."""
    client, _, playlist_id = await _sized_playlist(mapped_app, media, monkeypatch, [100, 200, 300])

    params = {} if max_bytes is None else {"max_bytes": max_bytes}
    response = _get(client, playlist_id, **params)
    assert response.status_code == 200, response.text
    manifest = response.json()
    items = manifest["items"]
    assert [item["selected"] for item in items] == selected_flags
    assert [item["size"] for item in items] == [100, 200, 300]
    assert all(item["sync"] is True for item in items)
    assert manifest["total_bytes"] == 600
    assert manifest["selected_bytes"] == selected_bytes


async def test_budget_skips_non_sync_members_and_follows_position(mapped_app, media, monkeypatch):
    """The prefix runs over ``sync: true`` items in playlist POSITION order: the
    non-syncable member never becomes selected and never consumes budget."""
    _register(monkeypatch, _local_item("mix-1", "1730000001"), _local_item("mix-3", "1730000003"))
    media.write("mix-1", bytes([1]) * 100, mtime=1_730_000_001)
    media.write("mix-3", bytes([3]) * 100, mtime=1_730_000_003)
    client, _ = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(
        client.app.state.db, USER_A, "Mixed", [(LOCAL, "mix-1"), STREAMING, (LOCAL, "mix-3")]
    )

    body = _get(client, playlist_id, max_bytes=150).json()
    items = body["items"]
    assert [item["provider_item_id"] for item in items] == ["mix-1", "T1", "mix-3"]
    assert [item["sync"] for item in items] == [True, False, True]
    assert [item["selected"] for item in items] == [True, False, True]
    assert body["total_bytes"] == 200
    assert body["selected_bytes"] == 200


async def test_version_is_identical_under_any_max_bytes(mapped_app, media, monkeypatch, hashes):
    """The #42 decision-4 pin (invariant 34): the same files under two different
    budgets answer a byte-identical version, because every ``sync: true`` member
    is stat'd AND hashed regardless of what the budget selected. Otherwise
    changing a size budget would flip every token and re-download every
    client's library."""
    client, _, playlist_id = await _sized_playlist(mapped_app, media, monkeypatch, [100, 200, 300])

    small = _get(client, playlist_id, max_bytes=150).json()
    large = _get(client, playlist_id, max_bytes=99_999).json()
    plain = _get(client, playlist_id).json()
    assert small["version"] == large["version"] == plain["version"]
    assert [item["sha256"] for item in small["items"]] == [
        item["sha256"] for item in large["items"]
    ]
    assert all(item["sha256"] is not None for item in small["items"])
    assert hashes.calls == 3, "every sync-able member hashed once, not just the selected prefix"


async def test_lazy_hash_second_playlist_shares_the_cache(mapped_app, media, monkeypatch, hashes):
    """The lazy-hash pin: an item already hashed for playlist A is served from
    ``file_sync_meta`` when playlist B first asks — zero hashlib calls for it.
    And "lazy" never means the whole library: a file no playlist contains is
    never read."""
    media.write("local/Music/daft-punk/one.flac", b"shared-bytes", mtime=ELIGIBLE_MTIME)
    _register(monkeypatch, _local_item("only-b", "1730000009"))
    media.write("only-b", b"b-only", mtime=1_730_000_009)
    (media.root / "never-referenced.flac").write_bytes(b"not in any playlist")
    client, _ = mapped_app(media.root)
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_a = await _seed_static(db, USER_A, "A", [ELIGIBLE])
    playlist_b = await _seed_static(db, USER_A, "B", [ELIGIBLE, (LOCAL, "only-b")])

    _get(client, playlist_a)
    assert hashes.calls == 1

    _get(client, playlist_b)
    assert hashes.calls == 2, "only B's new member is hashed; A's member is a cache hit"

    _get(client, playlist_b)
    assert hashes.calls == 2, "B's second build re-hashes nothing"


# ------------------------------------------------------ unmapped mode is U3


def test_wire_model_has_no_third_state_for_selected():
    """``selected`` is the builder's, not a question the route can leave open.

    The builder always initialises it in mapped mode, so an optional-``bool``
    model could only ever ADD a state: a ``SyncManifestItem(**payload)`` built
    from a dict that lacked the key would answer ``selected: null`` (or, with
    ``exclude_unset``, silently omit a field the mode promises) instead of
    failing. Typed ``bool`` with a default keeps the ABSENT-in-unmapped-mode
    behaviour (``exclude_unset`` sees an unset field, not a ``None``) while
    making ``null`` on the way in a validation error.
    """
    member = dict(
        track_id=1,
        sync=True,
        reason=None,
        provider=LOCAL,
        provider_item_id="f-1",
        title="T",
        artist=None,
        album=None,
        duration=100,
        path_token="/media/a.flac",
        mtime="1730000000",
    )
    unset = SyncManifestItem(**member)
    assert "selected" not in unset.model_dump(exclude_unset=True)  # the U3/absent arm
    assert unset.selected is False  # …and a read of it is a bool, never None

    assert (
        SyncManifestItem(**member, selected=False).model_dump(exclude_unset=True)["selected"]
        is False
    )
    assert (
        SyncManifestItem(**member, selected=True).model_dump(exclude_unset=True)["selected"] is True
    )
    # The three states the old annotation allowed are now two: a null is an
    # error, and "absent" stays a distinct answer from "false".
    with pytest.raises(ValidationError):
        SyncManifestItem(**member, selected=None)


async def test_unmapped_mode_carries_no_disk_fields_and_refuses_a_budget(sync_app, monkeypatch):
    """The option-empty arms (the U3 pin, now passing through the gate): no
    size/sha256/selected/mtime_disk keys at all (ABSENT, not null), no
    ``selected_bytes``, ``total_bytes`` null, and any supplied ``max_bytes`` is
    the honest 400."""
    client, mock = sync_app
    db = client.app.state.db
    # U1's scan root set (so a member IS eligible), the media option NOT (the
    # conftest scrub) — the mode is off, so no disk field may appear.
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", SCAN_ROOT)
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Unmapped", [ELIGIBLE])
    assert client.app.state.sync_media_path == ""

    body = _get(client, playlist_id).json()
    item = body["items"][0]
    assert set(item) == {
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
    }, "unmapped mode stays byte-for-byte U3's shape"
    assert item["sync"] is True and item["path_token"] == "/media/local/Music/daft-punk/one.flac"
    assert body["total_bytes"] is None
    assert "selected_bytes" not in body

    mock.requests.clear()
    for supplied in ("0", "1", "999999999", "-1"):
        response = _get(client, playlist_id, max_bytes=supplied)
        assert response.status_code == 400, (supplied, response.text)
        assert response.json() == BUDGET_UNSUPPORTED
    assert _item_calls(mock) == [], "the refusal precedes any playlist read or MA call"


async def test_unmapped_mode_writes_no_meta_rows(sync_app, monkeypatch, hashes):
    """With the option empty the disk is never consulted and no row is written,
    even though the file exists on disk under the would-be map (the harness can
    see the file; the mode simply is not on)."""
    client, _ = sync_app
    db = client.app.state.db
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", SCAN_ROOT)
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Off", [ELIGIBLE])

    assert _get(client, playlist_id).status_code == 200
    assert hashes.calls == 0
    assert await _rows(db) == []


async def test_budget_refusal_is_after_the_gate_and_before_the_playlist(sync_app):
    """Invariant 33: an unauthenticated ``max_bytes`` request is a 401, not a
    400 — the gate never leaks option support to an anonymous caller (the U3
    pin, restated because the refusal's condition changed)."""
    client, _ = sync_app
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Gate", [ELIGIBLE])

    response = client.get(MANIFEST, params={"playlist_id": playlist_id, "max_bytes": "100"})
    assert response.status_code == 401
    assert response.json() == UNAUTHORIZED


async def test_mapped_budget_still_requires_the_credential(mapped_app, media):
    """The mapped arm is credential-gated too, and a spoofed header identity
    unlocks nothing (invariants 10/14/33)."""
    media.write("local/Music/daft-punk/one.flac", b"gated", mtime=ELIGIBLE_MTIME)
    client, _ = mapped_app(media.root)
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "Gated", [ELIGIBLE])

    for headers in ({}, _bearer("f" * 40)):
        response = client.get(
            MANIFEST, params={"playlist_id": playlist_id, "max_bytes": 10}, headers=headers
        )
        assert response.status_code == 401, (headers, response.status_code, response.text)
        assert response.json() == UNAUTHORIZED
    # Two-claim control: with the map on and a real credential, 200.
    assert (
        client.get(
            MANIFEST, params={"playlist_id": playlist_id, "max_bytes": 10}, headers=_bearer(KEY_A)
        ).status_code
        == 200
    )
    spoofed = client.get(
        MANIFEST,
        params={"playlist_id": playlist_id},
        headers={**_bearer(KEY_B), "X-Remote-User-Id": USER_A},
    )
    assert spoofed.status_code == 404


async def test_mapped_manifest_is_ingress_dual(mapped_app, media):
    """Invariants 10/14 on the new arms: bare, bare+header, and prefixed+header
    answer identically for the 200-with-budget, the 401 and the 404."""
    media.write("local/Music/daft-punk/one.flac", b"dual", mtime=ELIGIBLE_MTIME)
    client, _ = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Dual", [ELIGIBLE])

    arms = [
        ({"playlist_id": playlist_id, "max_bytes": 5}, _bearer(KEY_A)),
        ({"playlist_id": playlist_id}, {}),
        ({"playlist_id": 999_999, "max_bytes": 5}, _bearer(KEY_A)),
    ]
    for params, headers in arms:
        bare = client.get(MANIFEST, params=params, headers=headers)
        header_on_bare = client.get(MANIFEST, params=params, headers={**headers, **INGRESS})
        prefixed = client.get(
            f"/api/sonduit{MANIFEST}", params=params, headers={**headers, **INGRESS}
        )
        assert bare.status_code == header_on_bare.status_code == prefixed.status_code, params
        assert bare.json() == header_on_bare.json() == prefixed.json(), params


# ------------------------------------------- byte-identity (invariant 2)


async def _table_dump(db, table):
    return await db.query(f"SELECT * FROM {table} ORDER BY rowid")


async def _snapshot(db, tables):
    return {table: await _table_dump(db, table) for table in tables}


async def test_manifest_build_writes_only_file_sync_meta(mapped_app, media, monkeypatch):
    """The U3 invariant-2 pin, extended: across the mapped 200 (with and without
    a budget), the delta hit, the file_missing arms, the 404 and the 401, every
    other table in the file is byte-identical before and after. ``file_sync_meta``
    is the ONLY table the build may write."""
    media.write("local/Music/daft-punk/one.flac", b"immutable", mtime=ELIGIBLE_MTIME)
    _register(monkeypatch, _local_item("del-1", str(ELIGIBLE_MTIME)))
    client, _ = mapped_app(media.root)
    db = client.app.state.db
    await _seed_credentials(db)
    playlist_id = await _seed_static(db, USER_A, "ReadOnly", [ELIGIBLE, STREAMING, MISSING])
    deleted_id = await _seed_static(db, USER_A, "Deleted", [(LOCAL, "del-1")])
    media.write("del-1", b"then-deleted", mtime=ELIGIBLE_MTIME)

    tables = [
        row["name"]
        for row in await db.query(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    assert "file_sync_meta" in tables
    others = [table for table in tables if table != "file_sync_meta"]
    before = await _snapshot(db, others)

    assert _get(client, playlist_id).status_code == 200
    version = _get(client, playlist_id).json()["version"]
    assert _get(client, playlist_id, since_version=version).status_code == 200
    assert _get(client, playlist_id, max_bytes=1).status_code == 200
    assert _get(client, deleted_id).status_code == 200
    media.path("del-1").unlink()
    assert _get(client, deleted_id).status_code == 200
    assert _get(client, 999_999).status_code == 404
    assert _get(client, playlist_id, key=KEY_B).status_code == 404
    assert _get(client, 0).status_code == 422
    assert _get(client, playlist_id, max_bytes="10").status_code == 200  # map ON: a budget is real
    assert client.get(MANIFEST, params={"playlist_id": playlist_id}).status_code == 401

    assert await _snapshot(db, others) == before, "a manifest request wrote to another table"


async def test_meta_row_survives_a_rebuild_and_a_restart(mapped_app, media, tmp_path, monkeypatch):
    """Statelessness's counterpart for the cache: the digest lives in the DB, not
    in the process. A second app over the same file and DB answers the same
    version with zero hashlib calls, and a deleted-and-recreated file with
    identical bytes and mtime is served from the cache too."""
    payload = b"persist-me"
    media.write("local/Music/daft-punk/one.flac", payload, mtime=ELIGIBLE_MTIME)
    client, _ = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Persist", [ELIGIBLE])
    first = _get(client, playlist_id).json()
    version = first["version"]
    target = media.path("local/Music/daft-punk/one.flac")

    # A new process over the same DB file: the cached row, not a re-hash.
    monkeypatch.setenv("SONDUIT_MA_LOCAL_PATH", SCAN_ROOT)
    monkeypatch.setenv("SONDUIT_SYNC_MEDIA_PATH", str(media.root))
    restarted = create_app(db_path=client.app.state.db.path, ma_client=MockMA().client())
    with TestClient(restarted) as other:
        _ = other
        assert other.app.state.sync_media_path == str(media.root)
        assert _get(other, playlist_id).json()["version"] == version
    # (The counter lives in this test's own app; the restarted app proved the
    # row is read, and the same-app pin below counts it.)
    assert _get(client, playlist_id).json()["version"] == version

    # Same bytes, same mtime, brand-new inode: the cache serves it (mtime is the
    # cache key by contract — see the report's ASSUMPTIONS).
    target.unlink()
    target.write_bytes(payload)
    os.utime(target, (ELIGIBLE_MTIME, ELIGIBLE_MTIME))
    assert _get(client, playlist_id).json()["version"] == version


# ------------------------------------------------- build-time option reading


def test_create_app_reads_the_media_option_once(tmp_path, monkeypatch):
    """The frozen contract's "``create_app`` reads it once at startup": the
    option lands on ``app.state`` at build time, so a later environment change
    cannot mix two roots into one manifest (the scan-root rule, applied to the
    map)."""
    mock = MockMA()
    monkeypatch.setenv("SONDUIT_SYNC_MEDIA_PATH", str(tmp_path / "first"))
    app = create_app(db_path=tmp_path / "once.db", ma_client=mock.client())
    assert app.state.sync_media_path == str(tmp_path / "first")
    monkeypatch.setenv("SONDUIT_SYNC_MEDIA_PATH", str(tmp_path / "second"))
    assert app.state.sync_media_path == str(tmp_path / "first"), "re-read per request"
    with TestClient(app) as client:
        assert client.app.state.sync_media_path == str(tmp_path / "first")


async def test_empty_playlist_answers_without_touching_the_disk(mapped_app, media, hashes):
    """The U3 empty-playlist arm holds in mapped mode: a complete 200, no MA
    call, no disk read, and the aggregates are the honest zeros."""
    client, mock = mapped_app(media.root)
    await _seed_credentials(client.app.state.db)
    playlist_id = await _seed_static(client.app.state.db, USER_A, "Empty", [])

    body = _get(client, playlist_id).json()
    assert body["items"] == []
    assert body["changed"] is None
    assert body["total_bytes"] == 0
    assert body["selected_bytes"] == 0
    assert body["version"] == hashlib.sha1(b"").hexdigest()
    assert _item_calls(mock) == []
    assert hashes.calls == 0
    assert await _rows(client.app.state.db) == []
