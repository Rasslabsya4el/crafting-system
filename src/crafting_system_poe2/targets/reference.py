"""The targets of the PoE2 lane's reference crafts (`.claude/scratch/poe2/systems.md`, section 6).

Reference craft 1, movement-speed boots with an essence finish: Maxroll, "How to Craft in Path of Exile 2" (ZiggyD, updated
2026-06-18, patch 0.5.2), example "Essence Crafting Movement Speed Boots": a magic pair of Tasalian Greaves with "35% Movement
Speed" and "a great Resistance Suffix" from a Perfect Transmutation and a Perfect Augmentation, then a Greater Essence of Ruin
makes it rare with chaos resistance, "18%" in the example. The board's first proof of the PoE2 planner is a plan for this target.

How each wanted mod is read:
- movement speed: "35%" is MovementVelocity6, the top tier at item level 82, so the unstated tier (OR-1) says the same;
- the resistance: fire, cold or lightning, any one; the guide states no tier ("a great Resistance Suffix"), so the top tier at
  item level 82 (OR-1);
- chaos resistance: "18%" falls in ChaosResist4 (16-19%), tier 3 of the six on these boots; the item model stores no rolls, so the
  target asks tier 3 or better (16% and up) rather than a roll of 18.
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
