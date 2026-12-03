"""PoE2 targets: what the user wants on the item, and whether an item meets it (ADR-0008's goal check, reworked for PoE2).

`Target` and `Requirement` say what is wanted; `resolve_target(target, data)` checks it against the base and returns its `Goal`, or
refuses it with a `TargetError` naming the reason; `Goal.check(item, data)` returns a `Verdict` (met or not, and what is missing).
`MOVEMENT_SPEED_BOOTS` is the target of the lane's first reference craft. See `model.py` for the rules.

Copied from PoE1's `crafting_system.targets` in spirit, never imported (ADR-0066). May import only: data, rules, items, actions,
abstraction, prices.
"""

from .errors import TargetError
from .model import Accepted, Goal, Missing, Requirement, Target, Verdict, find_base, resolve_target
from .reference import MOVEMENT_SPEED_BOOTS, REFERENCE_TARGETS

__all__ = [
    "MOVEMENT_SPEED_BOOTS",
    "REFERENCE_TARGETS",
    "Accepted",
    "Goal",
    "Missing",
    "Requirement",
    "Target",
    "TargetError",
    "Verdict",
    "find_base",
    "resolve_target",
]
