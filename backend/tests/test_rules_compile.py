"""Rule compilation: exact SQL + binds for every leaf, group, join and limit case.

Guards unit-01 completion criteria 4-6: leaf/operator -> the exact expression
and bound value (D2), groups -> parenthesized AND/OR at every depth (D4),
the count's join is gated on rating references (an items query always joins —
its select projects the owner's rating), and no LIMIT is ever emitted without
ORDER BY (D3).
"""

import pytest
from pydantic import ValidationError

from app.playlists import (
    FIELDS,
    MAX_DEPTH,
    MAX_GROUP_CHILDREN,
    MAX_LIMIT,
    compile_condition,
    compile_count,
    compile_items,
    validate_rules,
)

TITLE_LEAF = {"field": "title", "op": "=", "value": "Song"}


def _rules(**overrides) -> dict:
    base = {"logic": "ALL", "conditions": [TITLE_LEAF]}
    base.update(overrides)
    return base


SAMPLE_VALUES = {
    "rating": 42,
    "play_count": 7,
    "skip_count": 2,
    "duration": 200,
    "date_added": "2026-10-01T12:00:00.000000Z",
    "last_played": "2026-10-02T12:00:00.000000Z",
    "last_skipped": "2026-10-03T12:00:00.000000Z",
    "title": "Song",
    "artist": "The Band",
    "album": "The Album",
    "provider": "spotify",
}


# ---------------------------------------------------------------- leaves


LEAF_CASES = [
    # (field, op, value, expected expression, expected bind)
    ("rating", "=", 42, "COALESCE(ur.rating, 0) = :p1", 42),
    ("rating", "!=", 42, "COALESCE(ur.rating, 0) != :p1", 42),
    ("rating", "<", 42, "COALESCE(ur.rating, 0) < :p1", 42),
    ("rating", "<=", 42, "COALESCE(ur.rating, 0) <= :p1", 42),
    ("rating", ">", 42, "COALESCE(ur.rating, 0) > :p1", 42),
    ("rating", ">=", 42, "COALESCE(ur.rating, 0) >= :p1", 42),
    ("play_count", "=", 7, "t.play_count = :p1", 7),
    ("play_count", ">=", 7, "t.play_count >= :p1", 7),
    ("skip_count", "!=", 2, "t.skip_count != :p1", 2),
    ("skip_count", "<=", 2, "t.skip_count <= :p1", 2),
    ("duration", "<", 200, "t.duration < :p1", 200),
    ("duration", ">", 200, "t.duration > :p1", 200),
    # Date values bind in the stored YYYY-MM-DDTHH:MM:SS.ffffffZ shape: the
    # accepted forms are canonicalised before binding (invariant 16), so the
    # bare date and the fraction-less stamp below are zero-padded.
    ("date_added", "<", "2026-10-01", "t.date_added < :p1", "2026-10-01T00:00:00.000000Z"),
    ("date_added", "<=", "2026-10-01", "t.date_added <= :p1", "2026-10-01T00:00:00.000000Z"),
    ("date_added", ">", "2026-10-01", "t.date_added > :p1", "2026-10-01T00:00:00.000000Z"),
    ("date_added", ">=", "2026-10-01", "t.date_added >= :p1", "2026-10-01T00:00:00.000000Z"),
    (
        "last_played",
        ">=",
        "2026-10-02T00:00:00Z",
        "t.last_played >= :p1",
        "2026-10-02T00:00:00.000000Z",
    ),
    (
        "last_skipped",
        "<",
        "2026-10-03T00:00:00Z",
        "t.last_skipped < :p1",
        "2026-10-03T00:00:00.000000Z",
    ),
    ("title", "=", "Song", "t.title = :p1", "Song"),
    ("artist", "=", "The Band", "t.artist = :p1", "The Band"),
    ("album", "=", "The Album", "t.album = :p1", "The Album"),
    ("provider", "=", "spotify", "t.provider = :p1", "spotify"),
    ("title", "contains", "Song", r"t.title LIKE :p1 ESCAPE '\'", "%Song%"),
    ("artist", "contains", "Band", r"t.artist LIKE :p1 ESCAPE '\'", "%Band%"),
    ("album", "contains", "Album", r"t.album LIKE :p1 ESCAPE '\'", "%Album%"),
]


@pytest.mark.parametrize(
    "field, op, value, expected_sql, expected_bind",
    LEAF_CASES,
    ids=[f"{c[0]}-{c[1]}" for c in LEAF_CASES],
)
def test_leaf_compiles_to_exact_expression_and_bind(field, op, value, expected_sql, expected_bind):
    """Criterion 4: every field/operator pair -> exact SQL expression + bound value."""
    rules = validate_rules(
        {"logic": "ALL", "conditions": [{"field": field, "op": op, "value": value}]}
    )
    sql, params = compile_items(rules, "alice")
    assert f"WHERE (({expected_sql}))" in sql
    assert params == {"owner": "alice", "p1": expected_bind}
    assert params["p1"] == expected_bind
    assert type(params["p1"]) is type(expected_bind)


def test_contains_escapes_like_wildcards_and_escape_char():
    """Criterion 4: contains uses the existing _like_escape semantics (%, _, \\ doubled)."""
    rules = validate_rules(
        {"logic": "ALL", "conditions": [{"field": "title", "op": "contains", "value": "100%_a\\b"}]}
    )
    _, params = compile_items(rules, "alice")
    assert params["p1"] == "%100\\%\\_a\\\\b%"


@pytest.mark.parametrize("field", sorted(SAMPLE_VALUES))
def test_every_matrix_field_is_covered_by_the_leaf_table(field):
    """Criterion 4: the table covers every matrix field (no field left unasserted)."""
    assert field in FIELDS
    assert any(case[0] == field for case in LEAF_CASES)


def test_rating_uses_the_owner_joined_value_never_tracks_rating():
    """Criterion 4: rating uses COALESCE(ur.rating, 0); tracks.rating never appears."""
    rules = validate_rules(
        {
            "logic": "ALL",
            "conditions": [{"field": "rating", "op": ">=", "value": 50}],
            "sort": {"field": "rating", "direction": "desc"},
        }
    )
    sql, _ = compile_items(rules, "alice")
    assert "COALESCE(ur.rating, 0) AS rating" in sql
    assert "ORDER BY COALESCE(ur.rating, 0) DESC" in sql
    assert "t.rating" not in sql


def test_date_values_are_bound_verbatim_as_text():
    """D2: date comparisons are ISO-8601 text compares; an already-canonical
    stamp (the stored .ffffffZ shape, invariant 16) binds unchanged."""
    stamp = "2026-10-01T00:00:00.123456Z"
    rules = validate_rules(
        {"logic": "ALL", "conditions": [{"field": "last_played", "op": ">", "value": stamp}]}
    )
    _, params = compile_items(rules, "alice")
    assert params["p1"] == stamp


# ---------------------------------------------------------------- groups


def _chain(depth: int, logic: str) -> dict:
    """A root conditions list nested `depth` levels with alternating logic."""
    node: dict = TITLE_LEAF
    for level in range(2, depth + 1):
        node = {"logic": logic if level % 2 == 0 else "ANY", "conditions": [node]}
    return node


@pytest.mark.parametrize("logic", ["ALL", "ANY"])
def test_root_logic_selects_the_joiner(logic):
    """Criterion 5: ALL joins children with AND, ANY with OR."""
    rules = validate_rules(
        {
            "logic": logic,
            "conditions": [
                {"field": "play_count", "op": ">", "value": 1},
                {"field": "skip_count", "op": "<", "value": 3},
            ],
        }
    )
    sql, _ = compile_items(rules, "alice")
    joiner = " AND " if logic == "ALL" else " OR "
    assert f"WHERE ((t.play_count > :p1){joiner}(t.skip_count < :p2))" in sql


@pytest.mark.parametrize("logic", ["ALL", "ANY"])
def test_nested_groups_are_parenthesized_at_every_depth(logic):
    """Criterion 5: parenthesized at every nesting level, through depth 5."""
    root_chain = MAX_DEPTH - 1  # the root itself is depth 1
    rules = validate_rules({"logic": "ALL", "conditions": [_chain(root_chain, logic)]})
    condition = compile_condition(rules, {"owner": "alice"})
    assert condition.startswith("(") and condition.endswith(")")
    assert condition.count("(") >= MAX_DEPTH
    depth = 0
    for char in condition:
        if char == "(":
            depth += 1
            assert depth > 0
        elif char == ")":
            depth -= 1
    assert depth == 0


def test_root_where_is_the_whole_tree():
    """Criterion 5: the root WHERE is the compiled tree."""
    rules = validate_rules({"logic": "ANY", "conditions": [TITLE_LEAF]})
    sql, _ = compile_items(rules, "alice")
    assert "WHERE ((t.title = :p1))" in sql


def test_group_with_twenty_children_compiles():
    """Criterion 5: the bound (20 children) compiles (D3)."""
    conditions = [{"field": "play_count", "op": "=", "value": i} for i in range(MAX_GROUP_CHILDREN)]
    rules = validate_rules({"logic": "ALL", "conditions": conditions})
    sql, params = compile_items(rules, "alice")
    assert len([key for key in params if key.startswith("p")]) == MAX_GROUP_CHILDREN
    # The join line carries one " AND " of its own; count the WHERE joiners only.
    where = sql.split("WHERE ", 1)[1].split("\n", 1)[0]
    assert where.count(" AND ") == MAX_GROUP_CHILDREN - 1


@pytest.mark.parametrize(
    "logic, expected_sql",
    [("ALL", "WHERE (1 = 1)"), ("ANY", "WHERE (1 = 0)")],
)
def test_vacuous_groups_compile_to_constant_conditions(logic, expected_sql):
    """Criterion 5: ALL [] matches everything (1=1), ANY [] matches nothing (1=0) (D3)."""
    sql, params = compile_items(validate_rules({"logic": logic, "conditions": []}), "alice")
    assert expected_sql in sql
    assert params == {"owner": "alice"}


# ---------------------------------------------------------------- join gating


def test_join_gating_for_counts_when_rating_unreferenced():
    """Criterion 6: a count without any rating reference contains no user_ratings.

    Items queries differ: the select always projects COALESCE(ur.rating, 0),
    so they need the join even when no condition or sort references rating.
    """
    rules = validate_rules(
        {
            "logic": "ALL",
            "conditions": [{"field": "play_count", "op": ">", "value": 1}],
            "sort": {"field": "date_added", "direction": "desc"},
        }
    )
    count_sql, count_params = compile_count(rules, "alice")
    assert "user_ratings" not in count_sql
    assert count_params == {"owner": "alice", "p1": 1}
    items_sql, items_params = compile_items(rules, "alice")
    assert "LEFT JOIN user_ratings" in items_sql
    assert items_params == {"owner": "alice", "p1": 1}


@pytest.mark.parametrize("logic", ["ALL", "ANY"])
def test_vacuous_groups_gate_count_join_by_conditions_only(logic):
    """Criterion 6: a conditionless count's join is gated on the tree alone."""
    rules = validate_rules(
        {"logic": logic, "conditions": [], "sort": {"field": "title", "direction": "asc"}}
    )
    count_sql, _ = compile_count(rules, "alice")
    assert "user_ratings" not in count_sql
    assert "ORDER BY" not in count_sql
    items_sql, _ = compile_items(rules, "alice")
    assert "LEFT JOIN user_ratings" in items_sql
    assert "ORDER BY t.title ASC" in items_sql


def test_join_present_when_a_condition_references_rating():
    """Criterion 6: a rating condition emits the owner-scoped join."""
    rules = validate_rules(
        {"logic": "ALL", "conditions": [{"field": "rating", "op": "=", "value": 0}]}
    )
    sql, params = compile_items(rules, "alice")
    assert "LEFT JOIN user_ratings AS ur ON ur.track_id = t.id AND ur.user_id = :owner" in sql
    assert params["owner"] == "alice"


def test_join_present_when_only_the_sort_references_rating():
    """Criterion 6: sort on rating alone gates the join in."""
    rules = validate_rules(
        {
            "logic": "ALL",
            "conditions": [{"field": "play_count", "op": ">", "value": 1}],
            "sort": {"field": "rating", "direction": "asc"},
        }
    )
    sql, _ = compile_items(rules, "alice")
    assert "LEFT JOIN user_ratings" in sql
    assert "ORDER BY COALESCE(ur.rating, 0) ASC" in sql


def test_join_present_when_nested_rating_reference():
    """Criterion 6: the walk is recursive — a nested rating condition gates the join."""
    rules = validate_rules(
        {
            "logic": "ANY",
            "conditions": [
                {
                    "logic": "ALL",
                    "conditions": [TITLE_LEAF, {"field": "rating", "op": ">", "value": 10}],
                }
            ],
        }
    )
    sql, _ = compile_items(rules, "alice")
    assert "LEFT JOIN user_ratings" in sql


# ---------------------------------------------------------------- count


def test_count_selects_count_star_and_shares_the_where_and_join():
    """D4: count is COUNT(*) over the same tree and gate."""
    rules = validate_rules(
        {"logic": "ALL", "conditions": [{"field": "rating", "op": ">=", "value": 50}]}
    )
    sql, params = compile_count(rules, "alice")
    assert sql.startswith("SELECT COUNT(*) AS count")
    assert "LEFT JOIN user_ratings" in sql
    assert "WHERE ((COALESCE(ur.rating, 0) >= :p1))" in sql
    assert params == {"owner": "alice", "p1": 50}


def test_count_ignores_limit_and_sort():
    """D4: count is membership, not a page — no LIMIT/ORDER BY, and no bind bloat."""
    rules = validate_rules(
        {
            "logic": "ANY",
            "conditions": [TITLE_LEAF],
            "limit": 10,
            "sort": {"field": "title", "direction": "asc"},
        }
    )
    sql, params = compile_count(rules, "alice")
    assert "ORDER BY" not in sql
    assert " :limit" not in sql
    assert params == {"owner": "alice", "p1": "Song"}


# ---------------------------------------------------------------- limit + sort


def test_limit_is_emitted_only_with_order_by():
    """Criterion 10: LIMIT never appears without ORDER BY; sort+limit adds both."""
    rules = validate_rules(
        {
            "logic": "ANY",
            "conditions": [TITLE_LEAF],
            "limit": 25,
            "sort": {"field": "play_count", "direction": "desc"},
        }
    )
    sql, params = compile_items(rules, "alice")
    assert "ORDER BY t.play_count DESC, t.id DESC" in sql
    assert sql.rstrip().endswith("LIMIT :limit")
    assert params["limit"] == 25
    count_sql = compile_count(rules, "alice")[0]
    assert "ORDER BY" not in count_sql
    assert " :limit" not in count_sql


@pytest.mark.parametrize(
    "rules",
    [
        {"logic": "ALL", "conditions": []},
        {"logic": "ANY", "conditions": [TITLE_LEAF]},
        {
            "logic": "ALL",
            "conditions": [TITLE_LEAF],
            "sort": {"field": "title", "direction": "asc"},
        },
    ],
)
def test_no_limit_clause_without_limit(rules):
    """Criterion 10: no ORDER BY+limit pair when limit is absent."""
    sql, params = compile_items(validate_rules(rules), "alice")
    assert "LIMIT" not in sql
    assert "limit" not in params


def test_limit_upper_bound_is_compiled_verbatim():
    """D3: MAX_LIMIT is a legal, compiled value."""
    rules = validate_rules(
        {
            "logic": "ALL",
            "conditions": [],
            "limit": MAX_LIMIT,
            "sort": {"field": "rating", "direction": "asc"},
        }
    )
    _, params = compile_items(rules, "alice")
    assert params["limit"] == MAX_LIMIT


# ---------------------------------------------------------------- injection


def test_field_and_operator_never_appear_from_user_input():
    """D4: SQL text is built from the matrix only — a rejected field/op never reaches SQL."""
    for field in ("title); DROP TABLE tracks; --", "rating OR 1=1"):
        with pytest.raises(ValidationError):
            validate_rules(
                {"logic": "ALL", "conditions": [{"field": field, "op": "=", "value": "x"}]}
            )
    for op in ("= 1 OR 1=1", "LIKE"):
        with pytest.raises(ValidationError):
            validate_rules(
                {"logic": "ALL", "conditions": [{"field": "title", "op": op, "value": "x"}]}
            )


def test_injection_payload_is_only_a_bound_value():
    """Criterion 9 precursor: the payload stays in params, never in SQL text."""
    payload = "x'; DROP TABLE tracks; --"
    rules = validate_rules(
        {"logic": "ALL", "conditions": [{"field": "title", "op": "=", "value": payload}]}
    )
    sql, params = compile_items(rules, "alice")
    assert payload not in sql
    assert params["p1"] == payload
