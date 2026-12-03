"""PoE2 rules: the claims about Path of Exile 2 mechanics, each with its source and confidence mark, and this package's own `get_rule`.

A copy of PoE1's registry, reworked (ADR-0066); it reads only the claims in `claims/` next to it. May import only: data.
"""

from .registry import (
    Confidence,
    HistoryEntry,
    RegistryError,
    Rule,
    UnknownRuleError,
    get_rule,
    load_registry,
    rule_by_id,
    rules_by_confidence,
)

__all__ = [
    "Confidence",
    "HistoryEntry",
    "RegistryError",
    "Rule",
    "UnknownRuleError",
    "get_rule",
    "load_registry",
    "rule_by_id",
    "rules_by_confidence",
]
