"""Smart-playlist rule engine: grammar, validation, and JSON->SQL compilation.

The single source of truth for the rule grammar (intent 3, D1-D4): the
field x operator matrix (D2), the nesting/limit bounds (D3), the Pydantic v2
models, and the pure compiler (D4). No I/O, no DB, no asyncio.

User input never reaches the SQL text: fields and operators come only from
this matrix, values are always bound parameters, and contains-values are
escaped with the same helper list_tracks uses (D2/D4, invariant 5).
"""

import re
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from app.db.repositories import _like_escape

MAX_DEPTH = 5
MAX_GROUP_CHILDREN = 20
MAX_LEAVES = 50
MAX_LIMIT = 10000
MIN_LIMIT = 1
RATING_MIN = 0
RATING_MAX = 100

# The column set a compiled items query returns: list_tracks' shape with the
# owner's rating (COALESCE(ur.rating, 0)) rather than the dead tracks.rating
# column (invariant 16 note, D4).
TRACK_COLUMNS = (
    "t.id, t.provider, t.provider_item_id, t.title, t.artist, t.album, "
    "t.duration, t.artwork_url, t.play_count, t.skip_count, t.date_added, "
    "t.last_played, t.last_skipped, t.mb_track_id, t.mb_album_id, "
    "t.mb_artist_id"
)

RATING_EXPRESSION = "COALESCE(ur.rating, 0)"

USER_RATINGS_JOIN = "LEFT JOIN user_ratings AS ur ON ur.track_id = t.id AND ur.user_id = :owner"

_ISO_8601 = re.compile(r"^\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z)?$")

CONTAINS_OPERATOR = "contains"

_LOGICS = ("ALL", "ANY")
_TEXT_OPERATORS = ("contains", "=")
_NUMERIC_OPERATORS = ("=", "!=", "<", "<=", ">", ">=")
_DATE_OPERATORS = ("<", "<=", ">", ">=")


class FieldSpec(BaseModel):
    """One matrix row: the SQL target, its bind-value kind and its operators."""

    model_config = ConfigDict(frozen=True)

    field: str
    expression: str
    value_kind: Literal["rating", "count", "duration", "date", "text"]
    operators: tuple[str, ...]

    def validate_value(self, op: str, value: Any) -> Any:
        """Validate one leaf value against this field's kind; return its bind value."""
        if self.value_kind == "rating":
            return _bounded_int(value, RATING_MIN, RATING_MAX)
        if self.value_kind in ("count", "duration"):
            return _bounded_int(value, 0, None)
        if self.value_kind == "date":
            return _iso_8601(value)
        if op == CONTAINS_OPERATOR:
            return _text(value)
        return _text(value)


# Order of the matrix as data; the catalog and the error messages follow it.
FIELD_NAMES = (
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
)

FIELDS: dict[str, FieldSpec] = {
    "rating": FieldSpec(
        field="rating",
        expression=RATING_EXPRESSION,
        value_kind="rating",
        operators=_NUMERIC_OPERATORS,
    ),
    "play_count": FieldSpec(
        field="play_count",
        expression="t.play_count",
        value_kind="count",
        operators=_NUMERIC_OPERATORS,
    ),
    "skip_count": FieldSpec(
        field="skip_count",
        expression="t.skip_count",
        value_kind="count",
        operators=_NUMERIC_OPERATORS,
    ),
    "duration": FieldSpec(
        field="duration",
        expression="t.duration",
        value_kind="duration",
        operators=_NUMERIC_OPERATORS,
    ),
    "date_added": FieldSpec(
        field="date_added",
        expression="t.date_added",
        value_kind="date",
        operators=_DATE_OPERATORS,
    ),
    "last_played": FieldSpec(
        field="last_played",
        expression="t.last_played",
        value_kind="date",
        operators=_DATE_OPERATORS,
    ),
    "last_skipped": FieldSpec(
        field="last_skipped",
        expression="t.last_skipped",
        value_kind="date",
        operators=_DATE_OPERATORS,
    ),
    "title": FieldSpec(
        field="title",
        expression="t.title",
        value_kind="text",
        operators=_TEXT_OPERATORS,
    ),
    "artist": FieldSpec(
        field="artist",
        expression="t.artist",
        value_kind="text",
        operators=_TEXT_OPERATORS,
    ),
    "album": FieldSpec(
        field="album",
        expression="t.album",
        value_kind="text",
        operators=_TEXT_OPERATORS,
    ),
    "provider": FieldSpec(
        field="provider",
        expression="t.provider",
        value_kind="text",
        operators=("=",),
    ),
}


def _bounded_int(value: Any, minimum: int, maximum: int | None) -> int:
    if isinstance(value, bool):
        raise ValueError("value must be an int, not a bool")
    number = value if isinstance(value, int) else None
    if number is None and isinstance(value, float) and value.is_integer():
        number = int(value)
    if number is None:
        raise ValueError(f"value must be an int, got {value!r}")
    if number < minimum:
        raise ValueError(f"value must be >= {minimum}, got {number}")
    if maximum is not None and number > maximum:
        raise ValueError(f"value must be <= {maximum}, got {number}")
    return number


def _iso_8601(value: Any) -> str:
    """Validate a date value and canonicalise it to the stored shape.

    Accepted values are returned as `YYYY-MM-DDTHH:MM:SS.ffffffZ` — exactly
    what `now_utc()` stamps (invariant 16) — before binding. Without this,
    the fraction-less (`T12:00:00Z`) and short-fraction (`T12:00:00.123Z`)
    forms are not lexicographically comparable with the fixed-width
    `.ffffffZ` stamps within the same second (`.` 0x2E sorts before `Z`
    0x5A, reversing the order), and a bare date is a lexicographic prefix
    of the midnight stamp it denotes, so a strict `>` matches the same
    instant. D2: date fields compare as ISO-8601 TEXT, and invariant 16
    makes lexicographic order equal to chronological order only for the
    stored shape.
    """
    if not isinstance(value, str):
        raise ValueError(f"value must be an ISO-8601 date string, got {value!r}")
    if not _ISO_8601.match(value):
        raise ValueError(f"value must be an ISO-8601 date string, got {value!r}")
    if "T" not in value:
        return f"{value}T00:00:00.000000Z"
    date, time = value.split("T")
    seconds = time[:-1]  # drop the Z
    if "." in seconds:
        whole, fraction = seconds.split(".")
        return f"{date}T{whole}.{fraction.ljust(6, '0')}Z"
    return f"{date}T{seconds}.000000Z"


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError(f"value must be a non-empty string, got {value!r}")
    if not value.strip():
        raise ValueError("value must be a non-empty string")
    return value


class LeafRule(BaseModel):
    """A leaf: {field, op, value}, validated against the D2 matrix."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    field: StrictStr
    op: StrictStr
    value: StrictInt | StrictStr | float

    @model_validator(mode="after")
    def _check_matrix(self) -> "LeafRule":
        spec = FIELDS.get(self.field)
        if spec is None:
            raise ValueError(f"unknown field: {self.field!r}")
        if self.op not in spec.operators:
            raise ValueError(
                f"operator {self.op!r} is not allowed for field {self.field!r} "
                f"(allowed: {', '.join(spec.operators)})"
            )
        object.__setattr__(self, "value", spec.validate_value(self.op, self.value))
        return self


class RuleGroup(BaseModel):
    """A nested group: {logic, conditions}; limit/sort are root-only (D1)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    logic: Literal["ALL", "ANY"]
    conditions: list["RuleNode"] = Field(default_factory=list, max_length=MAX_GROUP_CHILDREN)


RuleNode = LeafRule | RuleGroup


class SortSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    field: StrictStr
    direction: Literal["asc", "desc"]

    @model_validator(mode="after")
    def _check_field(self) -> "SortSpec":
        if self.field not in FIELDS:
            raise ValueError(f"unknown field: {self.field!r}")
        return self


class SmartRules(BaseModel):
    """The root rule tree (D1): logic, conditions, limit, sort."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    logic: Literal["ALL", "ANY"]
    conditions: list[RuleNode] = Field(default_factory=list, max_length=MAX_GROUP_CHILDREN)
    limit: StrictInt | None = None
    sort: SortSpec | None = None

    @field_validator("limit")
    @classmethod
    def _check_limit(cls, limit: int | None) -> int | None:
        if limit is None:
            return None
        if not MIN_LIMIT <= limit <= MAX_LIMIT:
            raise ValueError(f"limit must be between {MIN_LIMIT} and {MAX_LIMIT}, got {limit}")
        return limit

    @model_validator(mode="after")
    def _check_limit_requires_sort(self) -> "SmartRules":
        if self.limit is not None and self.sort is None:
            raise ValueError("limit requires sort (a LIMIT without ORDER BY is non-deterministic)")
        return self


def _shape_of(node: Any) -> str:
    if not isinstance(node, dict):
        return "unknown"
    group = {"logic", "conditions"} <= set(node)
    leaf = {"field", "op", "value"} <= set(node)
    if group and leaf:
        return "ambiguous"
    if group:
        return "group"
    if leaf:
        return "leaf"
    if {"field", "op", "value"} & set(node) and {"logic", "conditions"} & set(node):
        return "incomplete"
    return "unknown"


def _parse_node(node: Any, depth: int) -> LeafRule | RuleGroup:
    if depth > MAX_DEPTH:
        raise ValueError(f"nesting depth exceeds {MAX_DEPTH}")
    shape = _shape_of(node)
    if shape == "ambiguous":
        raise ValueError("a rule node cannot carry both group (logic/conditions) and leaf keys")
    if shape == "incomplete":
        raise ValueError("a rule node mixes group and leaf keys")
    extra = set(node) - ({"logic", "conditions"} if shape == "group" else {"field", "op", "value"})
    if extra:
        raise ValueError(f"a rule node carries unknown keys: {sorted(extra)}")
    if shape == "group":
        children = [_parse_node(child, depth + 1) for child in node["conditions"]]
        return RuleGroup(logic=node["logic"], conditions=children)
    if shape == "leaf":
        return LeafRule(field=node["field"], op=node["op"], value=node["value"])
    raise ValueError("a rule node must be either a group (logic/conditions) or a leaf")


def _leaves(node: LeafRule | RuleGroup) -> int:
    if isinstance(node, LeafRule):
        return 1
    return sum(_leaves(child) for child in node.conditions)


def validate_rules(obj: dict) -> SmartRules:
    """Parse and validate a rules_json-shaped object into SmartRules (D1-D3).

    Raises ValueError or pydantic.ValidationError; the API maps it to 422.
    """
    if not isinstance(obj, dict):
        raise ValueError("rules must be a JSON object")
    allowed = {"logic", "conditions", "limit", "sort"}
    unknown = set(obj) - allowed
    if unknown:
        raise ValueError(f"unknown root keys: {sorted(unknown)}")
    if "logic" not in obj or "conditions" not in obj:
        raise ValueError("rules require 'logic' and 'conditions'")

    conditions = obj["conditions"]
    if not isinstance(conditions, list):
        raise ValueError("conditions must be a list")
    if len(conditions) > MAX_GROUP_CHILDREN:
        raise ValueError(f"a group may have at most {MAX_GROUP_CHILDREN} conditions")

    parsed = [_parse_node(node, 2) for node in conditions]
    total = sum(_leaves(node) for node in parsed)
    if total > MAX_LEAVES:
        raise ValueError(f"a rule may have at most {MAX_LEAVES} leaves")

    payload: dict = {"logic": obj["logic"], "conditions": parsed}
    if obj.get("limit") is not None:
        payload["limit"] = obj["limit"]
    if obj.get("sort") is not None:
        payload["sort"] = obj["sort"]
    return SmartRules(**payload)


def rule_fields_catalog() -> dict:
    """The D2 matrix + D3 bounds + sort fields as data (D7 rule editor source)."""
    return {
        "fields": [
            {
                "field": name,
                "value_kind": FIELDS[name].value_kind,
                "operators": list(FIELDS[name].operators),
                "sort": True,
            }
            for name in FIELD_NAMES
        ],
        "sort_fields": list(FIELD_NAMES),
        "logics": list(_LOGICS),
        "bounds": {
            "max_depth": MAX_DEPTH,
            "max_group_children": MAX_GROUP_CHILDREN,
            "max_leaves": MAX_LEAVES,
            "min_limit": MIN_LIMIT,
            "max_limit": MAX_LIMIT,
            "rating_min": RATING_MIN,
            "rating_max": RATING_MAX,
        },
    }


def _referenced_fields(node: RuleNode | SmartRules) -> set[str]:
    if isinstance(node, LeafRule):
        return {node.field}
    found: set[str] = set()
    for child in node.conditions:
        found |= _referenced_fields(child)
    return found


def compile_leaf(leaf: LeafRule, params: dict[str, Any]) -> str:
    """One leaf -> `<expression> <op> :pN`; the value is always a named bind (D4)."""
    spec = FIELDS[leaf.field]
    name = f"p{len(params)}"
    if leaf.op == CONTAINS_OPERATOR:
        params[name] = f"%{_like_escape(leaf.value)}%"
        return f"{spec.expression} LIKE :{name} ESCAPE '\\'"
    params[name] = leaf.value
    return f"{spec.expression} {leaf.op} :{name}"


def compile_condition(node: RuleNode | SmartRules, params: dict[str, Any]) -> str:
    """A leaf or group -> a parenthesized SQL condition (D4)."""
    if isinstance(node, LeafRule):
        return f"({compile_leaf(node, params)})"
    if not node.conditions:
        return "(1 = 1)" if node.logic == "ALL" else "(1 = 0)"
    joiner = " AND " if node.logic == "ALL" else " OR "
    return "(" + joiner.join(compile_condition(child, params) for child in node.conditions) + ")"


def _order_by(rules: SmartRules) -> str | None:
    if rules.sort is None:
        return None
    spec = FIELDS[rules.sort.field]
    direction = "DESC" if rules.sort.direction == "desc" else "ASC"
    return f"ORDER BY {spec.expression} {direction}, t.id {direction}"


def _compile(
    rules: SmartRules, owner_user_id: str, select: str, *, paged: bool
) -> tuple[str, dict]:
    if not isinstance(rules, SmartRules):
        raise ValueError("rules must be a validated SmartRules instance")
    if not isinstance(owner_user_id, str) or not owner_user_id.strip():
        raise ValueError("owner_user_id must be a non-empty string")

    params: dict[str, Any] = {"owner": owner_user_id}
    where = compile_condition(rules, params)

    # Items always join via the rating projection: the items SELECT projects
    # COALESCE(ur.rating, 0) AS rating, so a paged query needs the join
    # unconditionally. The count's join is gated on condition references
    # only — a count is membership, so it carries no sort to reference.
    # `_referenced_fields` walks the root itself, so a root-level rating leaf
    # gates the join in too (D4).
    referenced = _referenced_fields(rules)
    needs_rating = paged or "rating" in referenced
    join = f" {USER_RATINGS_JOIN}" if needs_rating else ""

    parts = [f"SELECT {select}", f"FROM tracks AS t{join}", f"WHERE {where}"]
    order_by = _order_by(rules) if paged else None
    if order_by is not None:
        parts.append(order_by)
        if rules.limit is not None:
            parts.append("LIMIT :limit")
            params["limit"] = rules.limit
    return "\n".join(parts), params


def compile_items(rules: SmartRules, owner_user_id: str) -> tuple[str, dict]:
    """Validated rules -> (parameterized SELECT of tracks, named binds) (D4)."""
    select = f"{TRACK_COLUMNS}, {RATING_EXPRESSION} AS rating"
    return _compile(rules, owner_user_id, select, paged=True)


def compile_count(rules: SmartRules, owner_user_id: str) -> tuple[str, dict]:
    """Validated rules -> (parameterized COUNT(*), named binds) (D4).

    Membership, not a page: sort and limit are membership-invariant, so the
    count carries neither.
    """
    return _compile(rules, owner_user_id, "COUNT(*) AS count", paged=False)


__all__ = [
    "FIELDS",
    "MAX_DEPTH",
    "MAX_GROUP_CHILDREN",
    "MAX_LEAVES",
    "MAX_LIMIT",
    "MIN_LIMIT",
    "RATING_MAX",
    "RATING_MIN",
    "LeafRule",
    "RuleGroup",
    "RuleNode",
    "SmartRules",
    "SortSpec",
    "compile_condition",
    "compile_count",
    "compile_items",
    "rule_fields_catalog",
    "validate_rules",
]
