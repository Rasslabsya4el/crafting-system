"""The targets of the PoE2 lane's reference crafts (`.claude/scratch/poe2/systems.md`, section 6).

Reference craft 1, movement-speed boots with an essence finish: Maxroll, "How to Craft in Path of Exile 2" (ZiggyD, updated
2026-06-18, patch 0.5.2), example "Essence Crafting Movement Speed Boots": a magic pair of Tasalian Greaves with "35% Movement
Speed" and "a great Resistance Suffix" from a Perfect Transmutation and a Perfect Augmentation, then a Greater Essence of Ruin
makes it rare with chaos resistance, "18%" in the example. The board's first proof of the PoE2 planner is a plan for this target.

How each wanted mod is read (settled by #1870 on the guide's text as read on 2026-12-03):
- movement speed: "35%" is MovementVelocity6, the top tier at item level 82, so the unstated tier (OR-1) says the same;
- the resistance: fire, cold or lightning, any one, at the top tier at item level 82 (tier 1, 41-45%). The guide states no tier
  ("a strong Resistance Suffix"); "strong" names none, so the unstated tier is read (OR-1), and a reference target takes no loose
  tier of a defence (OR-45). The guide's Perfect Augmentation (floor level 70) gives tier 1 or tier 2 (36-40%, level 71); a
  tier 2 is not the target, and the plan starts again on it;
- chaos resistance: Greater Essence of Ruin's mod on these boots, ChaosResist4 (16-19%, tier 3 of the six), or a better tier, at
  any roll. The guide's "18%" is the roll its example got from that essence, not a wish: the guide chose the essence because it
  "guarantees" the resistance, says its amounts are "typically lower" and that a chaos resistance from a Perfect Regal "would only
  guarantee a minimum of 16% to 19%", "about the same"; "Essences trade potential for certainty". A mod an essence forces is that
  mod (OR-2), and the guide's finished item is what its steps make (OR-58), so the target asks no minimum roll and 16% meets it.
- item level 82: the guide's "high-end Boot bases for several Endgame Maps" names none; 82 is where MovementVelocity6 rolls, which
  the guide's 35% needs.
"""

from crafting_system_poe2.items import Rarity

from .model import Requirement, Target

MOVEMENT_SPEED_BOOTS = Target(
    base="Metadata/Items/Armours/Boots/FourBootsStr6Endgame",  # Tasalian Greaves
    item_level=82,
    rarity=Rarity.RARE,
    requirements=(
        Requirement(("MovementVelocity",)),
        Requirement(("FireResistance", "ColdResistance", "LightningResistance")),
        Requirement(("ChaosResistance",), worst_tier=3),
    ),
)

REFERENCE_TARGETS = {"poe2-r01-movement-speed-boots": MOVEMENT_SPEED_BOOTS}
