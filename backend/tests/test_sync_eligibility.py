"""File eligibility (local-file-sync unit-01, intent-8 facts 2/3/4/7 + D5,
amended 2026-11-25 — B3 fork closed via option (a'), human-approved:
``.agent/reports/pr53-b3-fork-a-amendment-proposal.md``).

The single expression of the rule every later unit of this intent imports:
an item is a sync-eligible local file iff MA handed out a
``filesystem_local``-domain provider mapping (fact 3 — the local-disk
provider domain; the network-filesystem domains are DISTINCT domains and
excluded, which is also invariant 12's scope guard) whose ``item_id`` is a
relative path composing inside the operator-declared scan root (fact 7 —
``SONDUIT_MA_LOCAL_PATH``; MA never exposes the root: ``setup_data`` is not
serialized, live-verified on the add-on 2026-11-25), whose ``available`` is
true (MA's own reader refuses otherwise, @2.10.13:1429), AND whose COMPOSED
path sits in HA's ``/media/`` namespace (inherited intent-6 fact 11 — the
only namespace HA's ``LocalMediaView`` serves, invariant 9's literal:
sonduit never touches bytes, it only decides who can).

Written test-first (the unit is TDD): these tests are the specification of
``app/sync/eligibility.py``.

Fact-2 provenance (``.ai-dlc/local-file-sync/intent.md`` "Verified external
facts" 2, live-verified on the HA add-on 2026-11-25): the serialized item
has **no top-level ``url``** and its track mapping carries ``url: null`` —
the path is composed from ``item_id`` (``file_item.relative_path``,
provider-relative), never read from the mapping. MA's change token is
``provider_mappings[*].details`` (fact 4: ``str(int(st_mtime))``).
"""

import ast
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from app.sync.eligibility import (
    FILESYSTEM_LOCAL_DOMAIN,
    FileMapping,
    eligible,
    file_mapping,
    is_ha_served,
    ma_local_scan_root,
)

# The verbatim local-disk provider domain (intent-8 fact 3:
# providers/filesystem_local/manifest.json @2.10.13).
LOCAL = "filesystem_local"
# The network/remote provider domains are separate domains in MA (fact 3),
# so they are never a local file — invariant 12's scope guard.
NON_LOCAL_DOMAINS = [
    "filesystem_smb",
    "filesystem_nfs",
    "filesystem_google_drive",
    "filesystem_onedrive",
    "webdav",
]

# The operator-declared scan root (fact 7): in the HA add-on the media share
# is mounted at /media, so that is the only root under which anything is
# HA-servable (inherited intent-6 fact 11).
SCAN_ROOT = "/media"
# Live-verified track identity (2.10.13 add-on, 2026-11-25): item_id is the
# provider-relative file path ("SonduitTest/ForkTest/0Alpha.mp3"); the
# composed path of THESE values is what redirects.
ITEM_ID = "local/Music/daft-punk/one.flac"
MEDIA_URL = "/media/local/Music/daft-punk/one.flac"
DETAILS = "1730000000"  # fact 4: str(int(st_mtime))


def _mapping(**overrides):
    """One raw ProviderMapping dict as the 2.10.13 wire carries a TRACK
    mapping: the live-verified ``url: null`` (fact 2 — ``_parse_track_impl``
    @2437 passes no ``url=``), a relative ``item_id``, an int-string
    ``details``.

    Every field is present by default so a test that overrides one field
    proves it read the right one. The path is COMPOSED from ``item_id`` +
    the scan root — a test that wants a specific composed url sets
    ``item_id``, never a path field.
    """
    mapping = {
        "item_id": ITEM_ID,
        "provider_domain": LOCAL,
        "provider_instance": "local--1",
        "available": True,
        "in_library": True,
        "is_unique": False,
        "audio_format": {},
        "url": None,
        "details": DETAILS,
    }
    mapping.update(overrides)
    return mapping


def _real_track_mapping(**overrides):
    """A TRACK mapping exactly as MA 2.10.13 serializes one (review F1,
    live-verified): ``_parse_track_impl`` (``providers/filesystem_local/
    __init__.py:2437``) constructs ``ProviderMapping(item_id,
    provider_domain, provider_instance, audio_format, details, in_library)``
    — no ``url=`` — and the wire carries ``"url": null``. ``item_id`` is
    ``file_item.relative_path`` — provider-relative, not a ``/media/`` path
    (live-verified: ``"SonduitTest/ForkTest/0Alpha.mp3"``)."""
    mapping = {
        "item_id": "Music/daft-punk/get-lucky.flac",
        "provider_domain": LOCAL,
        "provider_instance": "local--1",
        "available": True,
        "in_library": True,
        "is_unique": None,
        "audio_format": {"content_type": "flac", "sample_rate": 44100},
        "url": None,
        "details": DETAILS,
    }
    mapping.update(overrides)
    return mapping


def _item(**overrides):
    """A serialized Track as fact 2 describes it: no top-level ``url``."""
    item = {
        "item_id": "f-1",
        "provider": "local--1",
        "name": "Midnight City",
        "media_type": "track",
        "uri": "local--1://track/f-1",
        "is_playable": True,
        "provider_mappings": [_mapping()],
    }
    item.update(overrides)
    return item


def _composed(item_id: str) -> str:
    return f"{SCAN_ROOT}/{item_id}"


# --- the qualifying case: composed from item_id + declared root (facts 2/4/7) -----------


def test_file_mapping_composes_the_declared_root_with_the_item_id():
    """AC 1 (D-A2): url is ``posixpath.join(scan_root, item_id)`` — the
    mapping's own path field (``url: null`` on the wire) contributes
    nothing; details/domain/instance_id/available are the qualifying
    mapping's own values, byte-for-byte."""
    mapping = file_mapping(_item(), SCAN_ROOT)
    assert mapping == FileMapping(
        url=MEDIA_URL, details=DETAILS, domain=LOCAL, instance_id="local--1", available=True
    )
    assert isinstance(mapping, FileMapping)
    assert (mapping.url, mapping.details, mapping.domain, mapping.instance_id) == (
        MEDIA_URL,
        DETAILS,
        LOCAL,
        "local--1",
    )


@pytest.mark.parametrize("root", ["", None, 7, ["x"], {}])
def test_no_scan_root_declared_means_nothing_is_eligible(root):
    """D-A1: an unset/empty/non-str scan root ⇒ None everywhere — the honest
    refusal, never a guessed root."""
    assert file_mapping(_item(), root) is None  # type: ignore[arg-type]
    assert eligible(_item(), root) is None  # type: ignore[arg-type]
    assert file_mapping(_item()) is None  # defaulted
    assert eligible(_item()) is None


def test_ma_local_scan_root_reads_the_option_and_defaults_empty():
    """The option reader (fact 7, ``_playback_events_enabled`` precedent):
    pure over environ; missing or non-str ⇒ ``""`` (⇒ nothing eligible)."""
    assert ma_local_scan_root({"SONDUIT_MA_LOCAL_PATH": "/media"}) == "/media"
    assert ma_local_scan_root({}) == ""
    assert ma_local_scan_root({"SONDUIT_MA_LOCAL_PATH": 7}) == ""


def test_filesystem_local_domain_constant_is_verbatim():
    """Fact 3 verbatim — a rename here silently qualifies the wrong provider
    (or none) against a real MA."""
    assert FILESYSTEM_LOCAL_DOMAIN == "filesystem_local"


def test_file_mapping_is_a_frozen_value():
    """The contract says ``@dataclass(frozen=True)``: the eligibility result
    is a value shared across the media-redirect and manifest paths, so it
    must not be mutable by a consumer."""
    mapping = file_mapping(_item(), SCAN_ROOT)
    with pytest.raises(FrozenInstanceError):
        mapping.url = "/media/elsewhere.flac"  # type: ignore[misc]


# --- the never-read pin: the mapping's path field cannot influence anything --------------


def test_mapping_url_literals_are_absent_from_the_module():
    """Invariant 32's hard pin (AST, not grep): eligibility never reads a
    mapping path field — no ``.get("url")``/``["url"]`` (or any other
    Constant equal to the field name) appears in the module at all. A
    re-introduced read of the serialized path (the B3 drift pattern) fails
    here, not in production."""
    source = (Path(__file__).parent.parent / "app" / "sync" / "eligibility.py").read_text()
    offenders = [
        node.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant) and node.value == "url"
    ]
    assert offenders == []


def test_a_path_value_in_the_mapping_field_changes_nothing():
    """The behavioural twin of the AST pin: a mapping carrying a
    filesystem-looking path in its (wire-null) path field composes from
    ``item_id`` alone, and a mapping whose path field looks servable but
    whose ``item_id`` escapes still answers None."""
    mapping = file_mapping(_item(provider_mappings=[_mapping(url="/etc/passwd")]), SCAN_ROOT)
    assert mapping is not None
    assert mapping.url == MEDIA_URL
    escaping = _mapping(url=MEDIA_URL, item_id="../x.flac")
    assert file_mapping(_item(provider_mappings=[escaping]), SCAN_ROOT) is None


# --- determinism: the (instance_id, item_id, details) total key (D-A4) -------------------


def test_two_calls_on_the_same_item_return_identical_values():
    """AC 2 (determinism pin): no dict-identity or set-ordering dependence —
    the same item answers the same value every time (a manifest ``version``
    hash downstream is only stable if this holds)."""
    item = _item()
    first = file_mapping(item, SCAN_ROOT)
    second = file_mapping(item, SCAN_ROOT)
    assert first == second
    assert (first.url, first.details, first.domain, first.instance_id) == (
        second.url,
        second.details,
        second.domain,
        second.instance_id,
    )


def test_first_pick_is_by_instance_id_not_list_order():
    """AC 2 (ordering rule): the winner is the LOWEST ``(instance_id,
    item_id)``, NOT the first entry in MA's list — the list order is MA's
    and is not a contract. Here the list-leading mapping is outvoted."""
    item = _item(
        provider_mappings=[
            _mapping(item_id="z1", provider_instance="zz-local"),
            _mapping(item_id="a9", provider_instance="aa-local"),
            _mapping(item_id="a1", provider_instance="aa-local"),
        ]
    )
    assert file_mapping(item, SCAN_ROOT) == FileMapping(
        url=_composed("a1"), details=DETAILS, domain=LOCAL, instance_id="aa-local", available=True
    )
    # And it is stable across calls even though the list order is "wrong".
    assert file_mapping(item, SCAN_ROOT) == file_mapping(item, SCAN_ROOT)


def test_item_id_breaks_the_instance_id_tie():
    """The sort key is the PAIR first: same instance, so ``item_id`` decides
    (again against list order)."""
    item = _item(
        provider_mappings=[
            _mapping(item_id="z.flac", provider_instance="i-a"),
            _mapping(item_id="a.flac", provider_instance="i-a"),
        ]
    )
    assert file_mapping(item, SCAN_ROOT) is not None
    assert file_mapping(item, SCAN_ROOT).url == _composed("a.flac")


def test_exact_tie_on_instance_and_item_id_is_settled_by_details():
    """D-A4: the pick key is TOTAL — ``(instance_id, item_id, details)``.
    ``min()`` returns the FIRST minimum, so with only the pair two mappings
    sharing both fields (reachable from the DB's ``JSON_GROUP_ARRAY``
    projection, no ordering guarantee) would be settled by MA's list order —
    the dependence this rule exists to remove. Same item, two mappings
    differing only in ``details``, both list orders must agree, and the
    winner is the value (lowest ``details``), not "whichever came first"."""

    def pair(reversed_: bool) -> dict:
        a = _mapping(item_id="same", provider_instance="i-a", details="1730000000")
        b = _mapping(item_id="same", provider_instance="i-a", details="1730000001")
        return _item(provider_mappings=[b, a] if reversed_ else [a, b])

    forward, backward = pair(False), pair(True)
    assert file_mapping(forward, SCAN_ROOT) == file_mapping(backward, SCAN_ROOT)
    assert file_mapping(forward, SCAN_ROOT) is not None
    assert file_mapping(forward, SCAN_ROOT).details == "1730000000"
    # Stable across repeated calls too (the manifest version hash depends on it).
    assert file_mapping(backward, SCAN_ROOT) == file_mapping(backward, SCAN_ROOT)


def test_non_local_mappings_do_not_block_a_local_one():
    """A remote-domain mapping in the same item is simply not a candidate —
    the local one still qualifies (MA routinely carries two mappings for a
    track that exists on disk and on a streamer)."""
    item = _item(
        provider_mappings=[
            _mapping(provider_domain="webdav", provider_instance="webdav--1"),
            _mapping(provider_instance="local--1"),
        ]
    )
    assert file_mapping(item, SCAN_ROOT) is not None
    assert file_mapping(item, SCAN_ROOT).url == MEDIA_URL
    assert file_mapping(item, SCAN_ROOT).instance_id == "local--1"


def test_details_may_be_absent_and_the_mapping_still_qualifies():
    """``details`` is typed ``str | None``: an absent (or non-str) token is
    None, never a crash and never a disqualified file — the composed path is
    the eligibility input, the token is unit 03's mtime metadata (and the
    D-A4 tie-breaker's ``or ""`` arm)."""
    item = _item(provider_mappings=[_mapping(details=None)])
    assert file_mapping(item, SCAN_ROOT) == FileMapping(
        url=MEDIA_URL, details=None, domain=LOCAL, instance_id="local--1", available=True
    )
    item = _item(provider_mappings=[_mapping(details=1730000000)])
    assert file_mapping(item, SCAN_ROOT) is not None
    assert file_mapping(item, SCAN_ROOT).details is None


# --- the domain gate: only filesystem_local is a local file (fact 3, invariant 12) ------


@pytest.mark.parametrize("domain", NON_LOCAL_DOMAINS)
def test_non_local_provider_domain_is_never_a_file_mapping(domain):
    """AC 1 (fact 3): ``filesystem_smb``/``filesystem_nfs``/
    ``filesystem_google_drive``/``filesystem_onedrive``/``webdav`` are
    separate MA provider domains — an ``item_id`` from one of them is still
    not a locally-served file (invariant 12: offline sync covers
    local-library files only)."""
    item = _item(provider_mappings=[_mapping(provider_domain=domain)])
    assert file_mapping(item, SCAN_ROOT) is None
    assert eligible(item, SCAN_ROOT) is None


def test_domain_is_an_exact_match_not_a_prefix():
    """A domain merely *shaped* like the local one is not it (``startswith``
    would qualify a hypothetical ``filesystem_local_smb``)."""
    for domain in ("filesystem_locally", "filesystem", "filesystem_local_", ""):
        item = _item(provider_mappings=[_mapping(provider_domain=domain)])
        assert file_mapping(item, SCAN_ROOT) is None


# --- the traversal guard (D-A3): item_id composes or fails, never escapes ----------------


@pytest.mark.parametrize(
    "item_id",
    [
        "/etc/passwd",  # absolute: would swallow the root under join()
        "/media/poison.flac",  # absolute AND servable-looking: still refused
        "../escape.flac",
        "local/../../etc/passwd",  # composition would land inside — refused anyway
        "local/../x.flac",
    ],
)
def test_item_ids_that_escape_the_root_are_refused(item_id):
    """D-A3: absolute, ``..``-segmented, or root-escaping ``item_id`` ⇒ None
    (MA's ``relative_path`` never looks like this, so one means a re-typed
    or hostile input). ``..`` is rejected by segment, not normpath-ed away."""
    item = _item(provider_mappings=[_mapping(item_id=item_id)])
    assert file_mapping(item, SCAN_ROOT) is None
    assert eligible(item, SCAN_ROOT) is None


# --- never raises: the malformed-input arms (AC 1) --------------------------------------

MALFORMED_ITEMS = [
    pytest.param({}, id="missing-key"),
    pytest.param({"provider_mappings": None}, id="none"),
    pytest.param({"provider_mappings": "not-a-list"}, id="string"),
    pytest.param({"provider_mappings": {"item_id": "f-1"}}, id="dict-not-list"),
    pytest.param({"provider_mappings": 7}, id="int"),
    pytest.param({"provider_mappings": []}, id="empty-list"),
    pytest.param({"provider_mappings": [None, "x", 7, []]}, id="entries-not-dicts"),
    pytest.param({"provider_mappings": [{}]}, id="entry-missing-everything"),
    pytest.param(
        {"provider_mappings": [{"provider_domain": LOCAL, "item_id": ITEM_ID}]},
        id="no-instance",
    ),
    pytest.param(
        {"provider_mappings": [{"item_id": ITEM_ID, "provider_instance": "local--1"}]},
        id="no-domain",
    ),
    pytest.param(
        {"provider_mappings": [{"provider_domain": LOCAL, "provider_instance": "local--1"}]},
        id="no-item-id",
    ),
    pytest.param(
        {
            "provider_mappings": [
                {"provider_domain": LOCAL, "provider_instance": "local--1", "item_id": ""}
            ]
        },
        id="empty-item-id",
    ),
    pytest.param(
        {
            "provider_mappings": [
                {"provider_domain": LOCAL, "provider_instance": "local--1", "item_id": None}
            ]
        },
        id="null-item-id",
    ),
    pytest.param(
        {
            "provider_mappings": [
                {"provider_domain": LOCAL, "provider_instance": "local--1", "item_id": 7}
            ]
        },
        id="non-str-item-id",
    ),
    pytest.param(
        {
            "provider_mappings": [
                {
                    "provider_domain": LOCAL,
                    "provider_instance": None,
                    "item_id": ITEM_ID,
                }
            ]
        },
        id="null-instance",
    ),
    pytest.param(
        {
            "provider_mappings": [
                {
                    "provider_domain": None,
                    "provider_instance": "local--1",
                    "item_id": ITEM_ID,
                }
            ]
        },
        id="null-domain",
    ),
    pytest.param(
        {
            "provider_mappings": [
                {
                    "provider_domain": 5,
                    "provider_instance": "local--1",
                    "item_id": ITEM_ID,
                }
            ]
        },
        id="non-str-domain",
    ),
    pytest.param(
        {
            "provider_mappings": [
                {"provider_domain": LOCAL, "provider_instance": 1, "item_id": ITEM_ID}
            ]
        },
        id="non-str-instance",
    ),
    pytest.param(
        {
            "provider_mappings": [
                {"provider_domain": LOCAL, "provider_instance": "l", "url": MEDIA_URL}
            ]
        },
        id="servable-url-no-item-id",  # the B3 drift shape: refused (never read)
    ),
]


@pytest.mark.parametrize("item", MALFORMED_ITEMS)
def test_malformed_provider_mappings_answer_none_and_never_raise(item):
    """AC 1: None, never an exception — this dict is MA's raw serialization
    (invariant 18: MA is reached only through the client, which returns MA's
    JSON unchanged), so a field MA omits or re-types must degrade to "not a
    local file", not a 500 on the Subsonic surface."""
    assert file_mapping(item, SCAN_ROOT) is None
    assert eligible(item, SCAN_ROOT) is None


def test_a_valid_mapping_alongside_garbage_still_qualifies():
    """One bad entry does not poison the item: the rule filters, it does not
    validate the whole list."""
    item = _item(provider_mappings=[None, "junk", {"provider_domain": LOCAL}, _mapping()])
    assert file_mapping(item, SCAN_ROOT) is not None
    assert file_mapping(item, SCAN_ROOT).url == MEDIA_URL


def test_non_dict_item_answers_none():
    """Defense in depth on the entry point: the signature says ``dict`` but
    the caller hands it whatever MA serialized."""
    for bad in (None, "x", 7, [], ["provider_mappings"]):
        assert file_mapping(bad, SCAN_ROOT) is None  # type: ignore[arg-type]
        assert eligible(bad, SCAN_ROOT) is None  # type: ignore[arg-type]


# --- the real-MA arm (review F1, closed by the amendment) -------------------------------


def test_real_ma_track_mapping_qualifies_when_root_is_declared():
    """The arm review F1 found MISSING: a mapping with the EXACT 2.10.13
    track field set (``url: null`` on the wire, live-verified) qualifies —
    the composed root + ``item_id`` is the path source (fact 7), so
    B3-closed sonduit redirects for a real MA item. Before the amendment
    this same item answered the honest error 0 forever (the bug the
    fabricated mapping ``url`` had been masking)."""
    item = _item(provider_mappings=[_real_track_mapping()])
    mapping = file_mapping(item, SCAN_ROOT)
    assert mapping == FileMapping(
        url="/media/Music/daft-punk/get-lucky.flac",
        details=DETAILS,
        domain=LOCAL,
        instance_id="local--1",
        available=True,
    )
    assert eligible(item, SCAN_ROOT) == mapping


# --- is_ha_served: the /media/ namespace (inherited intent-6 fact 11) -------------------


def test_is_ha_served_is_the_media_namespace():
    """Fact 11: HA's ``LocalMediaView`` serves the ``/media/`` namespace and
    nothing else, so that prefix is the whole HA-servability test."""
    assert is_ha_served(FileMapping("/media/x.flac", None, LOCAL, "local--1", True)) is True
    assert is_ha_served(FileMapping("/media/", None, LOCAL, "local--1", True)) is True


@pytest.mark.parametrize(
    "url",
    [
        "/share/nas/music/two.flac",  # outside the namespace entirely
        "/media",  # the prefix needs its trailing slash
        "/mediaextra/x.flac",  # a namespace that only looks like ours
        "media/x.flac",  # relative
        "smb://nas/share/x.flac",
        "http://ha.local:8123/media/x.flac",  # an absolute HA url is not a path
        "",
    ],
)
def test_is_ha_served_false_outside_the_namespace(url):
    assert is_ha_served(FileMapping(url, None, LOCAL, "local--1", True)) is False


# --- eligible: the conjunction of the gates (AC 3) ---------------------------------------


def test_eligible_returns_the_mapping_for_a_media_served_available_local_file():
    item = _item()
    assert eligible(item, SCAN_ROOT) == file_mapping(item, SCAN_ROOT)
    assert eligible(item, SCAN_ROOT) is not None
    assert eligible(item, SCAN_ROOT).url == MEDIA_URL


def test_eligible_rejects_a_composed_path_outside_media_but_file_mapping_returns_it():
    """AC 3 + build step 1(f): the gates are DIFFERENT questions.
    ``file_mapping`` answers "MA handed me a local file" (unit 03's manifest
    needs that to say "cannot sync: not served by HA" instead of inventing a
    reason); ``eligible`` adds "HA can actually serve it". A scan root
    declared outside the media share (``/share``) is the real way this
    happens post-amendment."""
    item = _item()
    assert file_mapping(item, "/share") == FileMapping(
        url="/share/local/Music/daft-punk/one.flac",
        details=DETAILS,
        domain=LOCAL,
        instance_id="local--1",
        available=True,
    )
    assert eligible(item, "/share") is None


@pytest.mark.parametrize("available", [False, None, "no", 0])
def test_available_gates_eligible_only_not_file_mapping(available):
    """E6 + unit-03 reason attribution, pinned as a DECISION: MA's own
    reader refuses an unavailable mapping (``_track_representative_path``
    @2.10.13:1429 — "a stale library row, not a resolvable path"), and
    ``eligible`` expresses that refusal ONCE (invariant 32);
    ``file_mapping`` still returns the mapping (with ``available=False``) so
    the manifest can say "provider offline" instead of "not a local file".
    Truthy non-bools are refused too (strict ``is True``): that is not
    MA's wire shape, and when in doubt we do not sync."""
    item = _item(provider_mappings=[_mapping(available=available)])
    mapping = file_mapping(item, SCAN_ROOT)
    assert mapping is not None
    assert mapping.available is False
    assert mapping.url == MEDIA_URL
    assert eligible(item, SCAN_ROOT) is None


def test_eligible_is_none_when_there_is_no_mapping_at_all():
    """Both gates fail together for a streaming item (no mappings, or none
    local): the honest "delegated to Music Assistant" answer."""
    for item in (
        _item(provider_mappings=[]),
        _item(provider_mappings=[_mapping(provider_domain="spotify")]),
        {k: v for k, v in _item().items() if k != "provider_mappings"},  # key absent
    ):
        assert file_mapping(item, SCAN_ROOT) is None
        assert eligible(item, SCAN_ROOT) is None


# --- invariant 9's "asserted" half — the module's import surface -------------------------


def test_eligibility_module_imports_only_the_stdlib_dataclass_and_posixpath():
    """Invariant 9 (sonduit never streams/buffers audio) is only "asserted" if
    the shared rule itself can never reach a socket or a file. A static read
    of the module's own imports (AST, like the fixture pin below): only
    ``dataclasses`` and ``posixpath`` (pure string composition) are allowed.
    An ``httpx``/``aiofiles``/``os`` import here would put the bytes path —
    or the environment — back inside the rule every unit imports."""
    source = (Path(__file__).parent.parent / "app" / "sync" / "eligibility.py").read_text()
    imported: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    assert sorted(imported) == ["dataclasses", "posixpath"]


# --- the fixture-shape pin (D5's drift guard, AC: not a grep) ---------------------------

FIXTURES = Path(__file__).parent / "ma_fixtures.py"

# The ONE sanctioned exception: the drift-guard fixture the frozen contract
# requires, whose entire purpose is to carry the shape MA never produces.
DRIFT_GUARD = "LOCAL_TRACK_FLAT_URL"


def _top_level_dicts(tree: ast.Module) -> dict[str, ast.Dict]:
    """``NAME = {...}`` dicts in ``ma_fixtures.py`` (the fixtures are
    annotated assignments, so both assignment forms are collected)."""
    found: dict[str, ast.Dict] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets: list[ast.expr] = list(node.targets)
            value: ast.expr | None = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
            value = node.value
        else:
            continue
        if isinstance(value, ast.Dict):
            for target in targets:
                if isinstance(target, ast.Name):
                    found[target.id] = value
    return found


def _fixture_dicts() -> list[tuple[ast.Dict, ast.Dict | None]]:
    """Every dict literal in ``ma_fixtures.py``, each paired with the
    drift-guard fixture dict when it IS that node (identity — the sanctioned
    exception has to be that exact dict, not any dict shaped like it)."""
    tree = ast.parse(FIXTURES.read_text())
    guarded = _top_level_dicts(tree).get(DRIFT_GUARD)
    return [(node, guarded) for node in ast.walk(tree) if isinstance(node, ast.Dict)]


def _keys(mapping: ast.Dict) -> list[str]:
    return [
        k.value for k in mapping.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)
    ]


def _entry(mapping: ast.Dict, key: str) -> ast.expr | None:
    for k, v in zip(mapping.keys, mapping.values, strict=True):
        if isinstance(k, ast.Constant) and k.value == key:
            return v
    return None


def test_no_item_fixture_carries_a_top_level_url():
    """D5's regression criterion, as an AST walk (the AC forbids a grep):
    intent-8 fact 2 — the serialized item has NO top-level ``url`` — so any
    item-shaped fixture dict (``item_id`` + ``media_type``) that keeps one is
    fixture drift of exactly the kind that made B3 invisible: code, tests and
    fixture agreeing with each other and none with MA."""
    offenders = [
        _keys(mapping)
        for mapping, guarded in _fixture_dicts()
        if guarded is None and {"item_id", "media_type"} <= set(_keys(mapping))
    ]
    assert [keys for keys in offenders if "url" in keys] == []


def test_every_remaining_url_key_is_a_provider_mapping_entry():
    """The grep's intent, pinned structurally: the only surviving ``"url"``
    keys are ``provider_mappings`` entries (which always carry
    ``provider_domain`` alongside — fact 2's field table) and the named
    drift-guard fixture."""
    strays = [
        _keys(mapping)
        for mapping, guarded in _fixture_dicts()
        if "url" in _keys(mapping) and guarded is None and "provider_domain" not in _keys(mapping)
    ]
    assert strays == []


def test_track_mapping_urls_are_all_null():
    """The wire-shape pin (fact 2, live-verified 2026-11-25): every provider
    mapping in the fixtures carries ``"url": null`` — the value MA's
    ``_parse_track_impl`` @2.10.13:2437 actually serializes. A fixture that
    re-arms the field with a path string (the shape that hid B3) fails
    here."""
    offenders = [
        _keys(mapping)
        for mapping, guarded in _fixture_dicts()
        if guarded is None
        and "provider_domain" in _keys(mapping)
        and not _is_url_null_entry(mapping)
    ]
    assert offenders == []


def _is_url_null_entry(mapping: ast.Dict) -> bool:
    entry = _entry(mapping, "url")
    return isinstance(entry, ast.Constant) and entry.value is None


def test_drift_guard_fixture_keeps_the_drift_shape():
    """The other half of the pin: ``LOCAL_TRACK_FLAT_URL`` must still carry a
    top-level ``url`` and NO ``provider_mappings`` — it is the negative
    control that proves the media-redirect fix reads the composed mapping
    and not a flat key (a fixture "corrected" away here silently voids that
    claim)."""
    guard = _top_level_dicts(ast.parse(FIXTURES.read_text())).get(DRIFT_GUARD)
    assert guard is not None, f"{DRIFT_GUARD} fixture is missing from ma_fixtures.py"
    keys = set(_keys(guard))
    assert "url" in keys
    assert "provider_mappings" not in keys
