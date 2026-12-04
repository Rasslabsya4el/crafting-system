"""PoE2 actions: the primitives of PoE2 crafting, each telling whether it is legal on an item (with the reason when not) and its
exact outcome distribution over items (`outcomes.py` says the shape).

The first ones (#1863): `Transmutation` and `Augmentation` in their three tiers (`OrbTier`, the Greater and Perfect floors a cut of
the pool, `floored`), and `ApplyEssence` for a Lesser, normal or Greater essence on a magic item, the mod it gives drawn by `essence_draw` (#1859). The rare-item orbs (#1891):
`Regal`, `Exalted` and `Chaos` in their three tiers, `Alchemy` and `Annulment` (`rare.py`). `ReplaceWithEssence` for a Perfect or
Corrupted essence on a rare (#1920), alone or with a Crystallisation omen (#1934). `Fracture`, the Fracturing Orb (#2034,
`fracture.py`). Desecration (#2017, offered by #2025): `Desecrate` (a bone, with a Necromancy omen or none), `Reveal` (the Well of
Souls' choice of one of three, `Reveal.choices`, with Omen of Abyssal Echoes or not) and `AnnulDesecrated` (an Orb of Annulment
with Omen of Light). `draw.py` holds the one random add
they share (the floored pool, kept per item shape, and the optional lumping of draws a caller asks for). Every one of them refuses
a corrupted, mirrored or sanctified item (`marks.py`, `item_mark.*`, #1866).

Copied in idea from PoE1's `crafting_system.actions`, never imported (ADR-0066). May import only: data, rules, items.
"""

from .desecration import AnnulDesecrated, Desecrate, Reveal, RevealSet, bone_floor, reveal_options, with_echoes
from .essence import ApplyEssence, EssenceDraw, ReplaceWithEssence, essence_draw
from .floor import floored
from .fracture import Fracture
from .draw import Lump
from .magic import Augmentation, OrbTier, Transmutation, floor_of
from .outcomes import Action, ActionRefused, Outcome
from .rare import Alchemy, Annulment, Chaos, Exalted, Regal, removable

__all__ = [
    "Action",
    "ActionRefused",
    "Alchemy",
    "AnnulDesecrated",
    "Annulment",
    "ApplyEssence",
    "Augmentation",
    "Chaos",
    "Desecrate",
    "EssenceDraw",
    "Exalted",
    "Fracture",
    "Lump",
    "OrbTier",
    "Outcome",
    "Regal",
    "ReplaceWithEssence",
    "Reveal",
    "RevealSet",
    "Transmutation",
    "bone_floor",
    "essence_draw",
    "floor_of",
    "floored",
    "removable",
    "reveal_options",
    "with_echoes",
]
