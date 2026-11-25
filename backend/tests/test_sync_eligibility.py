"""File eligibility (local-file-sync unit-01, intent-8 facts 2/3/4 + D5).

The single expression of the rule every later unit of this intent imports:
an item is a sync-eligible local file iff MA handed out a
``filesystem_local``-domain provider mapping (fact 3 — the local-disk
provider domain; the network-filesystem domains are DISTINCT domains and
excluded, which is also invariant 12's scope guard) whose ``url`` is a
non-empty string, AND that path sits in HA's ``/media/`` namespace
(inherited intent-6 fact 11 — the only namespace HA's ``LocalMediaView``
serves, invariant 9's literal: sonduit never touches bytes, it only decides
who can).

Written test-first (the unit is TDD): these tests are the specification of
``app/sync/eligibility.py``, which did not exist when they were written.

Fact-2 provenance (``.ai-dlc/local-file-sync/intent.md`` "Verified external
facts" 2, music-assistant-models 1.1.205 ``provider_mapping.py``):
``ProviderMapping`` is ``{item_id, provider_domain, provider_instance,
available, in_library, is_unique, audio_format, url, details}`` — the file
path is ``provider_mappings[*].url`` and MA's change token is
``provider_mappings[*].details`` (fact 4: ``str(int(st_mtime))``). The
serialized item has **no top-level ``url``** — which is what the fixture
drift below pins against.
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
)

# The verbatim local-disk provider domain (intent-8 fact 3:
# providers/filesystem_local/manifest.json @2.10.6).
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

MEDIA_URL = "/media/local/Music/daft-punk/one.flac"
DETAILS = "1730000000"  # fact 4: str(int(st_mtime))


def _mapping(**overrides):
    """One raw ProviderMapping dict with fact 2's COMPLETE field table.

    Every field is present by default so a test that overrides one field
    proves it read the right one; the values are the fixture's, so the
    eligibility tests and the media-redirect tests agree on one shape.
    """
    mapping = {
        "item_id": "f-1",
        "provider_domain": LOCAL,
        "provider_instance": "local--1",
        "available": True,
        "in_library": True,
        "is_unique": False,
        "audio_format": {},
        "url": MEDIA_URL,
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


# --- the qualifying case: fields verbatim off the mapping (facts 2/4) -------------------


def test_file_mapping_returns_the_mappings_fields_verbatim():
    """AC 1: url/details/domain/instance_id are the qualifying
    ``filesystem_local`` mapping's own values, byte-for-byte — not derived,
    not re-quoted (path_token/mtime are what unit 03's manifest publishes)."""
    mapping = file_mapping(_item())
    assert mapping == FileMapping(
        url=MEDIA_URL, details=DETAILS, domain=LOCAL, instance_id="local--1"
    )
    assert isinstance(mapping, FileMapping)
    # Typed, not stringly-typed: details is MA's int-string token.
    assert (mapping.url, mapping.details, mapping.domain, mapping.instance_id) == (
        MEDIA_URL,
        DETAILS,
        LOCAL,
        "local--1",
    )


def test_filesystem_local_domain_constant_is_verbatim():
    """Fact 3 verbatim — a rename here silently qualifies the wrong provider
    (or none) against a real MA."""
    assert FILESYSTEM_LOCAL_DOMAIN == "filesystem_local"


def test_file_mapping_is_a_frozen_value():
    """The contract says ``@dataclass(frozen=True)``: the eligibility result
    is a value shared across the media-redirect and manifest paths, so it
    must not be mutable by a consumer."""
    mapping = file_mapping(_item())
    with pytest.raises(FrozenInstanceError):
        mapping.url = "/media/elsewhere.flac"  # type: ignore[misc]


# --- determinism: the (instance_id, item_id) sort is the pick rule ----------------------


def test_two_calls_on_the_same_item_return_identical_values():
    """AC 2 (determinism pin): no dict-identity or set-ordering dependence —
    the same item answers the same value every time (a manifest ``version``
    hash downstream is only stable if this holds)."""
    item = _item()
    first = file_mapping(item)
    second = file_mapping(item)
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
            _mapping(item_id="f-1", provider_instance="zz-local", url="/media/z1.flac"),
            _mapping(item_id="f-9", provider_instance="aa-local", url="/media/a9.flac"),
            _mapping(item_id="f-1", provider_instance="aa-local", url="/media/a1.flac"),
        ]
    )
    assert file_mapping(item) == FileMapping(
        url="/media/a1.flac", details=DETAILS, domain=LOCAL, instance_id="aa-local"
    )
    # And it is stable across calls even though the list order is "wrong".
    assert file_mapping(item) == file_mapping(item)


def test_item_id_breaks_the_instance_id_tie():
    """The sort key is the PAIR: same instance, so ``item_id`` decides
    (again against list order)."""
    item = _item(
        provider_mappings=[
            _mapping(item_id="z", provider_instance="i-a", url="/media/z.flac"),
            _mapping(item_id="a", provider_instance="i-a", url="/media/a.flac"),
        ]
    )
    assert file_mapping(item) is not None
    assert file_mapping(item).url == "/media/a.flac"


def test_non_local_mappings_do_not_block_a_local_one():
    """A streaming/remote mapping in the same item is simply not a
    candidate — the local one still qualifies (MA routinely carries two
    mappings for a track that exists on disk and on a streamer)."""
    item = _item(
        provider_mappings=[
            _mapping(provider_domain="webdav", provider_instance="webdav--1", url="/media/x.flac"),
            _mapping(provider_instance="local--1", url=MEDIA_URL),
        ]
    )
    assert file_mapping(item) is not None
    assert file_mapping(item).url == MEDIA_URL
    assert file_mapping(item).instance_id == "local--1"


def test_details_may_be_absent_and_the_mapping_still_qualifies():
    """``details`` is typed ``str | None``: an absent (or non-str) token is
    None, never a crash and never a disqualified file — the path is the
    eligibility input, the token is unit 03's mtime metadata."""
    item = _item(provider_mappings=[_mapping(details=None)])
    assert file_mapping(item) == FileMapping(
        url=MEDIA_URL, details=None, domain=LOCAL, instance_id="local--1"
    )
    item = _item(provider_mappings=[_mapping(details=1730000000)])
    assert file_mapping(item) is not None
    assert file_mapping(item).details is None


def test_item_id_is_ordering_only_not_a_qualification():
    """The frozen qualification predicate is domain + non-empty str url (the
    docstring's words); ``item_id`` participates only in the sort, so its
    absence sorts as ``""`` rather than dropping the file. ``instance_id``
    IS required — it is a typed field of the returned value."""
    item = _item(provider_mappings=[_mapping(item_id=None, url="/media/only.flac")])
    assert file_mapping(item) == FileMapping(
        url="/media/only.flac", details=DETAILS, domain=LOCAL, instance_id="local--1"
    )


# --- the domain gate: only filesystem_local is a local file (fact 3, invariant 12) ------


@pytest.mark.parametrize("domain", NON_LOCAL_DOMAINS)
def test_non_local_provider_domain_is_never_a_file_mapping(domain):
    """AC 1 (fact 3): ``filesystem_smb``/``filesystem_nfs``/
    ``filesystem_google_drive``/``filesystem_onedrive``/``webdav`` are
    separate MA provider domains — a /media/-looking url from one of them is
    still not a locally-served file (invariant 12: offline sync covers
    local-library files only)."""
    item = _item(provider_mappings=[_mapping(provider_domain=domain, url="/media/x.flac")])
    assert file_mapping(item) is None
    assert eligible(item) is None


def test_domain_is_an_exact_match_not_a_prefix():
    """A domain merely *shaped* like the local one is not it (``startswith``
    would qualify a hypothetical ``filesystem_local_smb``)."""
    for domain in ("filesystem_locally", "filesystem", "filesystem_local_", ""):
        item = _item(provider_mappings=[_mapping(provider_domain=domain)])
        assert file_mapping(item) is None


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
        {"provider_mappings": [{"provider_domain": LOCAL, "url": MEDIA_URL}]},
        id="no-instance",
    ),
    pytest.param(
        {"provider_mappings": [{"url": MEDIA_URL, "provider_instance": "local--1"}]},
        id="no-domain",
    ),
    pytest.param(
        {"provider_mappings": [{"provider_domain": LOCAL, "provider_instance": "local--1"}]},
        id="no-url",
    ),
    pytest.param(
        {
            "provider_mappings": [
                {"provider_domain": LOCAL, "provider_instance": "local--1", "url": ""}
            ]
        },
        id="empty-url",
    ),
    pytest.param(
        {
            "provider_mappings": [
                {"provider_domain": LOCAL, "provider_instance": "local--1", "url": 123}
            ]
        },
        id="non-str-url-int",
    ),
    pytest.param(
        {
            "provider_mappings": [
                {
                    "provider_domain": LOCAL,
                    "provider_instance": "local--1",
                    "url": ["/media/x.flac"],
                }
            ]
        },
        id="non-str-url-list",
    ),
    pytest.param(
        {
            "provider_mappings": [
                {
                    "provider_domain": LOCAL,
                    "provider_instance": None,
                    "url": MEDIA_URL,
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
                    "url": MEDIA_URL,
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
                    "url": MEDIA_URL,
                }
            ]
        },
        id="non-str-domain",
    ),
    pytest.param(
        {
            "provider_mappings": [
                {"provider_domain": LOCAL, "provider_instance": 1, "url": MEDIA_URL}
            ]
        },
        id="non-str-instance",
    ),
    pytest.param(
        {"provider_mappings": [{"provider_domain": LOCAL, "provider_instance": "l", "url": None}]},
        id="null-url",
    ),
]


@pytest.mark.parametrize("item", MALFORMED_ITEMS)
def test_malformed_provider_mappings_answer_none_and_never_raise(item):
    """AC 1: None, never an exception — this dict is MA's raw serialization
    (invariant 18: MA is reached only through the client, which returns MA's
    JSON unchanged), so a field MA omits or re-types must degrade to "not a
    local file", not a 500 on the Subsonic surface."""
    assert file_mapping(item) is None
    assert eligible(item) is None


def test_a_valid_mapping_alongside_garbage_still_qualifies():
    """One bad entry does not poison the item: the rule filters, it does not
    validate the whole list."""
    item = _item(provider_mappings=[None, "junk", {"provider_domain": LOCAL}, _mapping()])
    assert file_mapping(item) is not None
    assert file_mapping(item).url == MEDIA_URL


def test_non_dict_item_answers_none():
    """Defense in depth on the entry point: the signature says ``dict`` but
    the caller hands it whatever MA serialized."""
    for bad in (None, "x", 7, [], ["provider_mappings"]):
        assert file_mapping(bad) is None  # type: ignore[arg-type]
        assert eligible(bad) is None  # type: ignore[arg-type]


# --- is_ha_served: the /media/ namespace (inherited intent-6 fact 11) -------------------


def test_is_ha_served_is_the_media_namespace():
    """Fact 11: HA's ``LocalMediaView`` serves the ``/media/`` namespace and
    nothing else, so that prefix is the whole HA-servability test."""
    assert is_ha_served(FileMapping("/media/x.flac", None, LOCAL, "local--1")) is True
    assert is_ha_served(FileMapping("/media/", None, LOCAL, "local--1")) is True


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
    assert is_ha_served(FileMapping(url, None, LOCAL, "local--1")) is False


# --- eligible: the conjunction of the two gates (AC 3) ----------------------------------


def test_eligible_returns_the_mapping_for_a_media_served_local_file():
    item = _item()
    assert eligible(item) == file_mapping(item)
    assert eligible(item) is not None
    assert eligible(item).url == MEDIA_URL


def test_eligible_rejects_a_local_file_outside_media_but_file_mapping_returns_it():
    """AC 3 + build step 1(e): the two gates are DIFFERENT questions.
    ``file_mapping`` answers "MA handed me a local file" (unit 03's manifest
    needs that to say "cannot sync: not served by HA" instead of inventing a
    reason); ``eligible`` adds "HA can actually serve it"."""
    item = _item(provider_mappings=[_mapping(url="/share/nas/music/two.flac")])
    assert file_mapping(item) == FileMapping(
        url="/share/nas/music/two.flac", details=DETAILS, domain=LOCAL, instance_id="local--1"
    )
    assert eligible(item) is None


def test_eligible_is_none_when_there_is_no_mapping_at_all():
    """Both gates fail together for a streaming item (no mappings, or none
    local): the honest "delegated to Music Assistant" answer."""
    for item in (
        _item(provider_mappings=[]),
        _item(provider_mappings=[_mapping(provider_domain="spotify", url=None)]),
        {k: v for k, v in _item().items() if k != "provider_mappings"},  # key absent
    ):
        assert file_mapping(item) is None
        assert eligible(item) is None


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


def test_drift_guard_fixture_keeps_the_drift_shape():
    """The other half of the pin: ``LOCAL_TRACK_FLAT_URL`` must still carry a
    top-level ``url`` and NO ``provider_mappings`` — it is the negative
    control that proves the media-redirect fix reads the mapping and not a
    flat key (a fixture "corrected" away here silently voids that claim)."""
    guard = _top_level_dicts(ast.parse(FIXTURES.read_text())).get(DRIFT_GUARD)
    assert guard is not None, f"{DRIFT_GUARD} fixture is missing from ma_fixtures.py"
    keys = set(_keys(guard))
    assert "url" in keys
    assert "provider_mappings" not in keys
