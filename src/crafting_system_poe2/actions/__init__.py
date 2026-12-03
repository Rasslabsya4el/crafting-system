"""PoE2 actions: the primitives of PoE2 crafting, each telling whether it is legal on an item (with the reason when not) and its
exact outcome distribution over items (`outcomes.py` says the shape).

The first ones (#1863): `Transmutation` and `Augmentation` in their three tiers (`OrbTier`, the Greater and Perfect floors a cut of
the pool, `floored`), and `ApplyEssence` for a Lesser, normal or Greater essence on a magic item.

Copied in idea from PoE1's `crafting_system.actions`, never imported (ADR-0066). May import only: data, rules, items.
"""

from .essence import ApplyEssence
from .floor import floored
from .magic import Augmentation, OrbTier, Transmutation, floor_of
from .outcomes import Action, ActionRefused, Outcome

__all__ = [
    "Action",
    "ActionRefused",
    "ApplyEssence",
    "Augmentation",
    "OrbTier",
    "Outcome",
    "Transmutation",
    "floor_of",
    "floored",
]
