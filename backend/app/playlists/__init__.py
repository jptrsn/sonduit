"""Smart playlist engine (intent 3, unit 01).

rules.py is the pure rule engine: the D1/D3 grammar (Pydantic v2 models +
field x operator matrix + nesting/limit bounds), validation, and the D4
JSON->SQL compiler. No I/O and no DB; unit 02 wires it to the repositories
and unit 03 to the API.
"""

from .rules import (
    FIELDS,
    MAX_DEPTH,
    MAX_GROUP_CHILDREN,
    MAX_LEAVES,
    MAX_LIMIT,
    MIN_LIMIT,
    LeafRule,
    RuleGroup,
    RuleNode,
    SmartRules,
    SortSpec,
    compile_condition,
    compile_count,
    compile_items,
    rule_fields_catalog,
    validate_rules,
)

__all__ = [
    "FIELDS",
    "MAX_DEPTH",
    "MAX_GROUP_CHILDREN",
    "MAX_LEAVES",
    "MAX_LIMIT",
    "MIN_LIMIT",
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
