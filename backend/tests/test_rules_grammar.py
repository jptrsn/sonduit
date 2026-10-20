"""Rule grammar: accept/reject table + single-source-of-truth catalog.

Guards unit-01 completion criteria 1-3 and 11, and the intent's D1-D3
(grammar, matrix, bounds, limit-requires-sort). The accept/reject tables are
written from the intent, not from the implementation: a rule tree the intent
describes must parse, and each reject case must fail with *its own* error.
"""

import pytest
from pydantic import ValidationError

from app.playlists import (
    FIELDS,
    MAX_DEPTH,
    MAX_GROUP_CHILDREN,
    MAX_LEAVES,
    MAX_LIMIT,
    MIN_LIMIT,
    LeafRule,
    RuleGroup,
    SmartRules,
    SortSpec,
    rule_fields_catalog,
    validate_rules,
)

TITLE = {"field": "title", "op": "=", "value": "Song"}
RATING = {"field": "rating", "op": ">=", "value": 80}


def _leaf(field: str = "title") -> dict:
    if field in ("title", "artist", "album", "provider"):
        return {"field": field, "op": "=", "value": "x"}
    if field in ("date_added", "last_played", "last_skipped"):
        return {"field": field, "op": ">=", "value": "2026-01-01T00:00:00Z"}
    return {"field": field, "op": "=", "value": 1}


def _nested(depth: int, leaf: dict | None = None) -> dict:
    """A node that is `depth` levels deep: depth 1 is a bare leaf."""
    node: dict = leaf or TITLE
    for _ in range(depth - 1):
        node = {"logic": "ALL", "conditions": [node]}
    return node


# ---------------------------------------------------------------- accept


ACCEPT_CASES = {
    "single leaf": {"logic": "ALL", "conditions": [TITLE]},
    "mixed logics": {
        "logic": "ALL",
        "conditions": [RATING, {"logic": "ANY", "conditions": [TITLE]}],
    },
    "vacuous ALL": {"logic": "ALL", "conditions": []},
    "vacuous ANY": {"logic": "ANY", "conditions": []},
    "sort without limit": {
        "logic": "ALL",
        "conditions": [],
        "sort": {"field": "title", "direction": "asc"},
    },
    "limit with sort": {
        "logic": "ALL",
        "conditions": [RATING],
        "limit": 10,
        "sort": {"field": "rating", "direction": "desc"},
    },
    f"depth {MAX_DEPTH}": {
        "logic": "ALL",
        "conditions": [{"logic": "ALL", "conditions": [_nested(MAX_DEPTH - 2)]}],
    },
    f"{MAX_GROUP_CHILDREN} children": {
        "logic": "ALL",
        "conditions": [dict(TITLE) for _ in range(MAX_GROUP_CHILDREN)],
    },
    f"{MAX_LEAVES} leaves": {
        "logic": "ANY",
        "conditions": [
            {"logic": "ALL", "conditions": [dict(TITLE) for _ in range(MAX_GROUP_CHILDREN)]},
            {"logic": "ALL", "conditions": [dict(TITLE) for _ in range(MAX_GROUP_CHILDREN)]},
            {"logic": "ANY", "conditions": [dict(TITLE) for _ in range(10)]},
        ],
    },
    "limit lower bound": {
        "logic": "ALL",
        "conditions": [],
        "limit": MIN_LIMIT,
        "sort": {"field": "title", "direction": "asc"},
    },
    "limit upper bound": {
        "logic": "ALL",
        "conditions": [],
        "limit": MAX_LIMIT,
        "sort": {"field": "title", "direction": "asc"},
    },
    "explicit nulls": {
        "logic": "ALL",
        "conditions": [TITLE],
        "limit": None,
        "sort": None,
    },
    "bare date value": {
        "logic": "ALL",
        "conditions": [{"field": "last_played", "op": ">=", "value": "2026-10-01"}],
    },
}


@pytest.mark.parametrize("rules", ACCEPT_CASES.values(), ids=ACCEPT_CASES.keys())
def test_valid_rule_trees_parse(rules):
    """Criterion 1: valid trees at every bound parse (D1/D3)."""
    parsed = validate_rules(rules)
    assert isinstance(parsed, SmartRules)
    assert parsed.logic == rules["logic"]


@pytest.mark.parametrize("field", sorted(FIELDS))
@pytest.mark.parametrize("op", ["contains", "=", "!=", "<", "<=", ">", ">="])
def test_every_matrix_cell_accepts_iff_allowed(field, op):
    """Criterion 1 + 11: each field accepts exactly its matrix operators (D2)."""
    leaf = _leaf(field)
    leaf["op"] = op
    allowed = op in FIELDS[field].operators
    if allowed:
        validate_rules({"logic": "ALL", "conditions": [leaf]})
    else:
        with pytest.raises(ValidationError):
            validate_rules({"logic": "ALL", "conditions": [leaf]})


# ---------------------------------------------------------------- date canonicalisation


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-10-15T12:00:00Z", "2026-10-15T12:00:00.000000Z"),
        ("2026-10-15T12:00:00.123Z", "2026-10-15T12:00:00.123000Z"),
        ("2026-10-15", "2026-10-15T00:00:00.000000Z"),
        ("2026-10-15T12:00:00.123456Z", "2026-10-15T12:00:00.123456Z"),
    ],
    ids=["no-fraction", "short-fraction", "bare-date", "already-canonical"],
)
def test_date_values_are_canonicalised_to_the_stored_shape(raw, expected):
    """Invariant 16: date values are canonicalised to the stored
    YYYY-MM-DDTHH:MM:SS.ffffffZ shape in the parsed model, so every bound
    cutoff is lexicographically comparable with the `now_utc()` stamps
    (D2: date fields compare as ISO-8601 TEXT)."""
    parsed = validate_rules(
        {"logic": "ALL", "conditions": [{"field": "last_played", "op": "<", "value": raw}]}
    )
    leaf = parsed.conditions[0]
    assert isinstance(leaf, LeafRule)
    assert leaf.value == expected


# ---------------------------------------------------------------- reject


ROOT_NOT_MIXED = {"logic": "ALL", "conditions": [], "field": "title", "op": "=", "value": "x"}


def _reject_limit_without_sort(*, limit: int) -> dict:
    return {"logic": "ALL", "conditions": [], "limit": limit, "sort": None}


REJECT_CASES = {
    "node with an unknown key": (
        {
            "logic": "ALL",
            "conditions": [{"logic": "ANY", "conditions": [], "sort": {"field": "title"}}],
        },
        "rule node",
    ),
    "unknown field": (
        {"logic": "ALL", "conditions": [{"field": "tempo", "op": "=", "value": 1}]},
        "unknown field",
    ),
    "operator not allowed for field": (
        {"logic": "ALL", "conditions": [{"field": "title", "op": "<", "value": "a"}]},
        "not allowed for field",
    ),
    "string into an int field": (
        {"logic": "ALL", "conditions": [{"field": "play_count", "op": "=", "value": "5"}]},
        "int",
    ),
    "non-ISO date": (
        {"logic": "ALL", "conditions": [{"field": "date_added", "op": "<", "value": "yesterday"}]},
        "ISO-8601",
    ),
    "offset-bearing timestamp": (
        {
            "logic": "ALL",
            "conditions": [
                {"field": "last_played", "op": "<=", "value": "2026-10-15T02:00:00+02:00"}
            ],
        },
        "ISO-8601",
    ),
    "rating above 100": (
        {"logic": "ALL", "conditions": [{"field": "rating", "op": "=", "value": 101}]},
        "<= 100",
    ),
    "rating below 0": (
        {"logic": "ALL", "conditions": [{"field": "rating", "op": "=", "value": -1}]},
        ">= 0",
    ),
    "negative play_count": (
        {"logic": "ALL", "conditions": [{"field": "play_count", "op": "=", "value": -1}]},
        ">= 0",
    ),
    "negative skip_count": (
        {"logic": "ALL", "conditions": [{"field": "skip_count", "op": "<", "value": -2}]},
        ">= 0",
    ),
    "negative duration": (
        {"logic": "ALL", "conditions": [{"field": "duration", "op": "=", "value": -30}]},
        ">= 0",
    ),
    "empty text value": (
        {"logic": "ALL", "conditions": [{"field": "title", "op": "=", "value": "   "}]},
        "non-empty string",
    ),
    "depth 6": (
        {"logic": "ALL", "conditions": [{"logic": "ALL", "conditions": [_nested(MAX_DEPTH - 1)]}]},
        f"exceeds {MAX_DEPTH}",
    ),
    "21 children in one group": (
        {
            "logic": "ALL",
            "conditions": [dict(TITLE) for _ in range(MAX_GROUP_CHILDREN + 1)],
        },
        f"at most {MAX_GROUP_CHILDREN}",
    ),
    "51 leaves": (
        {
            "logic": "ANY",
            "conditions": [
                {"logic": "ALL", "conditions": [dict(TITLE) for _ in range(MAX_GROUP_CHILDREN)]},
                {"logic": "ALL", "conditions": [dict(TITLE) for _ in range(MAX_GROUP_CHILDREN)]},
                {"logic": "ANY", "conditions": [dict(TITLE) for _ in range(MAX_LEAVES - 40 + 1)]},
            ],
        },
        f"at most {MAX_LEAVES}",
    ),
    "limit 0": (_reject_limit_without_sort(limit=0), "limit must be between"),
    "limit 10001": (_reject_limit_without_sort(limit=10001), "limit must be between"),
    "limit without sort": (
        {"logic": "ALL", "conditions": [], "limit": 5},
        "limit requires sort",
    ),
    "bad direction": (
        {"logic": "ALL", "conditions": [], "sort": {"field": "title", "direction": "up"}},
        "direction",
    ),
    "node with both group and leaf keys": (
        {
            "logic": "ALL",
            "conditions": [
                {"logic": "ANY", "conditions": [], "field": "title", "op": "=", "value": "x"}
            ],
        },
        "both group",
    ),
    "root carrying a leaf": (ROOT_NOT_MIXED, "unknown root keys"),
    "group carrying limit": (
        {"logic": "ALL", "conditions": [{"logic": "ANY", "conditions": [], "limit": 5}]},
        "unknown keys",
    ),
    "unknown root key": (
        {"logic": "ALL", "conditions": [], "offset": 10},
        "unknown root keys",
    ),
    "missing logic": ({"conditions": []}, "require 'logic'"),
    "bad logic": ({"logic": "SOME", "conditions": []}, "logic"),
}


@pytest.mark.parametrize(
    "rules, needle",
    REJECT_CASES.values(),
    ids=REJECT_CASES.keys(),
)
def test_invalid_rule_trees_are_rejected_with_a_specific_error(rules, needle):
    """Criterion 2: every reject case fails, each with its own error message (D1/D3)."""
    with pytest.raises((ValueError, ValidationError)) as caught:
        validate_rules(rules)
    assert needle in str(caught.value)


# ---------------------------------------------------------------- vacuous


@pytest.mark.parametrize("logic", ["ALL", "ANY"])
def test_vacuous_groups_parse(logic):
    """Criterion 3: both logics with [] parse; only their semantics differ (criterion 7)."""
    parsed = validate_rules({"logic": logic, "conditions": []})
    assert parsed.conditions == []


# ---------------------------------------------------------------- models


def test_models_are_the_grammar_shapes():
    """D1: group and leaf are disjoint shapes; a group has no limit/sort."""
    assert LeafRule(field="title", op="contains", value="x").value == "x"
    assert RuleGroup(logic="ANY", conditions=[]).conditions == []
    assert SortSpec(field="rating", direction="desc").field == "rating"


def test_sort_accepts_every_rule_field():
    """D1/D2: sort.field names a rule field."""
    for name in FIELDS:
        assert SortSpec(field=name, direction="asc").field == name


# ---------------------------------------------------------------- catalog


def test_catalog_matches_module_constants():
    """Criterion 11: the catalog *is* the matrix + bounds (no drift)."""
    catalog = rule_fields_catalog()
    assert catalog["bounds"] == {
        "max_depth": MAX_DEPTH,
        "max_group_children": MAX_GROUP_CHILDREN,
        "max_leaves": MAX_LEAVES,
        "min_limit": MIN_LIMIT,
        "max_limit": MAX_LIMIT,
        "rating_min": 0,
        "rating_max": 100,
    }
    assert catalog["fields"] == [
        {
            "field": name,
            "value_kind": spec.value_kind,
            "operators": list(spec.operators),
            "sort": True,
        }
        for name, spec in FIELDS.items()
    ]
    assert catalog["sort_fields"] == list(FIELDS)
    assert catalog["logics"] == ["ALL", "ANY"]


def test_catalog_covers_every_field_the_validator_knows():
    """Criterion 11: no field is validatable but missing from the catalog."""
    assert {row["field"] for row in rule_fields_catalog()["fields"]} == set(FIELDS)
    assert set(FIELDS) == {
        "rating",
        "play_count",
        "skip_count",
        "duration",
        "date_added",
        "last_played",
        "last_skipped",
        "title",
        "artist",
        "album",
        "provider",
    }


def test_catalog_returns_a_fresh_structure():
    """D7: consumers (the intent-4 editor) cannot mutate the matrix."""
    first = rule_fields_catalog()
    first["fields"][0]["operators"].append("bogus")
    first["bounds"]["max_depth"] = 0
    second = rule_fields_catalog()
    assert "bogus" not in second["fields"][0]["operators"]
    assert second["bounds"]["max_depth"] == MAX_DEPTH
