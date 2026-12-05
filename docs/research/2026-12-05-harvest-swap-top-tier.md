# Harvest swaps and the eleventh local Fire tier (#2222, 2026-12-05)

**Question.** The method sweep of 5 Dec found the Harvest damage swap Fire to Cold refused on a rare Sceptre (item level 83) holding
`LocalAddedFireDamage11`, local "Adds (102-140) to (207-242) Fire Damage", while the same item with `LocalAddedFireDamage10_` plans one
certain swap. Local added Fire has eleven tiers in the 3.29.3.3 export, local added Cold and Lightning ten. Does the game swap the
eleventh tier, and to what?

**Answer: no. The game's own table has no row for it, and the planner's refusal is right; it now says why.**

## How our table is built

Not by tier index, name or level. `src/crafting_system/data/mod_equivalencies.json` is the game's Mod Equivalencies table, datamined and
shown by poedb (https://poedb.tw/us/Harvest_league, read 2026-12-03, patch 3.30.0E shown, 405 rows), each cell named by the mod id its
hover link carries (`src/crafting_system/data/equivalences.py`, #1872). A swap takes a mod only through an enabled row that holds it and a
mod of the target element (`harvest_swap.sources_are_mod_equivalencies`). A tier "falls out" only where the game's table has no row.

## Evidence

| Source | What it shows |
|---|---|
| The game's table (poedb, saved page `.claude/scratch/poedb/raw/poedb.tw_us_Harvest_league__1fdbd5a3.html`) | The local added damage rows run to "Adds (89-121) to (180-210) Fire Damage / Adds (81-111) to (163-189) Cold Damage / Adds (15-21) to (296-344) Lightning Damage", enabled. No row, enabled or not, holds the text "Adds (102-140) to (207-242) Fire Damage". The table's only rows with one filled cell are two disabled ones of no element pair. |
| The 3.29.3.3 export (`mods.json` of the shared cache) | `LocalAddedFireDamage11` (name "Ravaging", level 82, group FireDamage) has one spawn weight: tag `deepwater_sword`, 54; `default` 0. The tiers 1 to 10 spawn on rapier, sword, axe, sceptre and the rest. The tag `deepwater_sword` is carried by no base of the export, and the other mods with that tag are the Deepwater sword's own (`DeepwaterSword...`). So in 3.29 the eleventh tier rolls on no item, and on a Sceptre never. |
| Craft of Exile (local copy `.claude/scratch/coe/site/`, `json/data/main/poec_data.json`) | Its top local Fire tier on one-handed weapons is level 82, weight 108, (89-121) to (180-210); it has no (102-140) to (207-242) tier at all. Its emulator models the six resistance swaps only (`hresist`: `hrftc` ... `hrltc`, "Change a modifier that grants a Fire Resistance ..."); it has no damage swap, so it cannot be asked for one. |

The newest source is the game's table as poedb shows it (3.30.0E, read two days ago); the export is the pinned 3.29.3.3; Craft of
Exile agrees with both and is silent on damage swaps. None contradicts another.

## The same check over every element pair

Of the mod types the table's enabled rows use (134 types), 165 item prefixes and suffixes have no row; 42 of them have a spawn weight,
listed here by kind. `tests/test_damage_swap_top_tier_2222.py::test_every_mod_of_a_kind_the_table_swaps_that_a_plain_base_rolls_has_a_row`
pins that none of them rolls on a plain base, and that the 42 are 41 influence mods and the eleventh local Fire tier:

- `LocalAddedFireDamage11`: the only tier of a plain added-damage or resistance ladder with no row; Deepwater sword only (above).
- Conqueror mods of one element, which have no counterpart of another element in the game at all: the staff penetration mods
  (`*ResistancePenetrationTwoHandInfluence1-3`), the maximum resistance mods of the Crusader (`Maximum*ResistanceInfluence1-2New`), the
  physical as extra element mods of weapons, boots (`PhysicalAddedAsExtra*Influence*`), the Shaper quiver's physical as extra cold
  (`PhysicalAddedAsColdQuiverUber1-2`).
- The rest have no spawn weight (essence, enhanced and other non-rolling mods).

Outside those types the export also has single-element influence mods (added damage per attribute or charge, spell damage with
penetration of one Conqueror, the Shaper's local physical with added fire); the table has no row for them either, and none has a
counterpart of another element. Every tier count that differs between the elements is therefore covered by the table or is a mod the
game itself pairs with nothing.

## What changed

- A swap refused for want of a row now names each mod of its kind and element on the item and the reason: "Adds (102-140) to (207-242)
  Fire Damage (LocalAddedFireDamage11) has no cold equivalent in the game's table (Mod Equivalencies)", or, for a row whose mod the item
  cannot roll, which mod cannot spawn (`actions/harvest_augment.py`, `_swap_outcomes`).
- A search that proves no plan reaches the goal while the game refuses every offered method at the start item adds each method's refusal
  to its answer (`planner/_plan.py`, `start_refusals`, OR-13).

Not changed: the table, its rows, any figure. A start item holding a mod its base cannot roll (as the sweep's invented Sceptre does) is
not refused by the target reader; that is filed as #2256.
