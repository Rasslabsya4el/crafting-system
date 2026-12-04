"""The Harvest swaps read the game's Mod Equivalencies table (ticket #1872, `harvest_swap.sources_are_mod_equivalencies`).

The table is poedb's datamined "Mod Equivalencies" (https://poedb.tw/us/Harvest_league, 3.30.0E shown, read 2026-12-03), each cell named
by its mod id of the export 3.29.3.3, committed as `src/crafting_system/data/mod_equivalencies.json`. Every expected figure here is typed
by hand from that table, the mods of the export and the prices below, not read from the swap's code:

* through the planner's entry, on a small world whose table pairs a fire and a cold "damage over time multiplier" (a stat the old rule of
  `harvest_swap.damage_source_stats` did not take): one damage swap ends the craft, so the plan costs one use, 500 Vivid lifeforce and a
  Crystallised Rancour, 500 x 0.02 + 10 = 20 chaos;
* on that world, a mod in no row is no source (the fire spell damage prefix, whose stat the old rule took), and a row is read as written
  (a fire mod whose row names a cold mod of another kind becomes that mod);
* on the real data: a Driftwood Wand's `FireDamageOverTimeMultiplier3` (level 36, 24 to 28) becomes `ColdDamageOverTimeMultiplier3`
  (level 36, 24 to 28), and no lightning mod (the row's lightning cell is empty); a ring of the Elder and the Shaper turns the Elder's
  `ChanceToIgniteAddedDamageUber2__` into the Shaper's `ChanceToFreezeAddedDamageUber2` (0, 20 to 26, 41 to 48) and
  `ChanceToShockAddedDamageUber2` (0, 4 to 8, 82 to 86), while an Elder ring alone cannot roll them and the swap is refused
  (`harvest_swap.target_spawns_on_the_item`); a Warlord belt's `FireDamageInfluence1_` becomes the Redeemer's `ColdDamageInfluence1`
  (16 to 20) only on a belt of both;
* the table itself: 403 rows of two or three mods (two of poedb's 405 rows hold fewer), 282 enabled, every id a mod of the pinned export.
"""

import dataclasses
import datetime

import pytest
from abstraction_support import real_game_data
from test_actions_harvest_swap import COLD_SPELL, FIRE_DAMAGE_2, FIRE_SPELL, WORLD as SWAP_WORLD

from crafting_system.actions import HarvestDamageSwap, NotApplicableError
from crafting_system.cli import make_plan
from crafting_system.data import PIN
from crafting_system.data.equivalences import load_equivalences
from crafting_system.items import ExplicitMod, Influence, Item, Rarity
from crafting_system.prices import PriceEntry, PriceFile
from crafting_system.targets import load_target

AMULET = "Metadata/Items/Amulets/Amulet1"
FIRE_DOT, COLD_DOT = "TestFireDotMultiplier1", "TestColdDotMultiplier1"


def _dot(element: str, new_id: str):
    """A damage over time multiplier prefix of `element`: the tier-1 fire damage mod of the swap world with one stat the old rule never
    took (`<element>_dot_multiplier_+`, 14 to 18), a family of its own."""
    mod = SWAP_WORLD.mods[FIRE_DAMAGE_2]
    stat = dataclasses.replace(mod.stats[0], id=f"{element}_dot_multiplier_+", min=14, max=18)
    tags = tuple(element if tag == "fire" else tag for tag in mod.implicit_tags)
    family = f"Test{element.title()}DotMultiplier"
    return dataclasses.replace(mod, id=new_id, type=family, families=(family,), implicit_tags=tags, stats=(stat,))


def _world():
    mods = {**SWAP_WORLD.mods, FIRE_DOT: _dot("fire", FIRE_DOT), COLD_DOT: _dot("cold", COLD_DOT)}
    rows = (*(row for row in SWAP_WORLD.mod_equivalences if row[0] != FIRE_SPELL), (FIRE_DOT, COLD_DOT, None))
    return dataclasses.replace(
        SWAP_WORLD,
        mods=mods,
        mod_equivalences=rows,
        bench_options=tuple(option for option in SWAP_WORLD.bench_options if option.actions.add_explicit_mod in (None, *mods)),
        essences={key: record for key, record in SWAP_WORLD.essences.items() if all(e.mod_id in (None, *mods) for e in record.mods)},
    )


WORLD = _world()


def amulet(data, *mods: ExplicitMod) -> Item:
    return Item.build(data, base_id=AMULET, item_level=84, rarity=Rarity.RARE, mods=mods)


def results(outcomes) -> dict[tuple, object]:
    return {tuple(sorted((e.mod_id, e.values) for e in item.mods)): chance for chance, item in outcomes.results}


# --- the small world -------------------------------------------------------------------------------------------------------------


def test_a_damage_over_time_multiplier_row_is_planned_through_the_planner_entry_with_the_hand_figure(tmp_path):
    path = tmp_path / "dot.yaml"
    path.write_text(
        "base: Paua Amulet\nitem_level: 84\ninfluence: []\nrequirements:\n  - family: TestColdDotMultiplier\n    mod: " + COLD_DOT + "\n"
        "start_item:\n  rarity: rare\n  mods:\n    - mod: " + FIRE_DOT + "\n      values: [14]\nstart: given\n",
        encoding="utf-8",
    )
    target = load_target(path, WORLD)
    prices = {"Vivid Crystallised Lifeforce": PriceEntry(0.02, "test"), "Crystallised Rancour": PriceEntry(10.0, "test")}
    plan = make_plan(
        WORLD, target, PriceFile("Test", datetime.datetime(2026, 12, 4, tzinfo=datetime.UTC), 300.0, prices), methods=("harvest-damage-swap",)
    )
    assert plan.mean_remaining == pytest.approx(500 * 0.02 + 10.0, rel=1e-12)  # one use of Fire to Cold, certain


def test_the_row_s_cold_mod_replaces_the_fire_one_at_its_lowest_value_and_no_lightning_cell_means_no_swap():
    item = amulet(WORLD, ExplicitMod(FIRE_DOT, (16,)))
    assert results(HarvestDamageSwap("fire", "cold").outcomes(WORLD, item)) == {((COLD_DOT, (14,)),): 1}
    with pytest.raises(NotApplicableError, match="equivalent in the game's table"):
        HarvestDamageSwap("fire", "lightning").outcomes(WORLD, item)


def test_a_mod_in_no_row_is_no_source_even_with_a_stat_the_old_rule_took():
    item = amulet(WORLD, ExplicitMod(FIRE_SPELL, (1, 5)))  # spell_minimum_added_fire_damage; its row is left out of this world
    with pytest.raises(NotApplicableError, match="equivalent in the game's table"):
        HarvestDamageSwap("fire", "cold").outcomes(WORLD, item)


def test_a_row_is_read_as_written_whatever_its_stats():
    world = dataclasses.replace(WORLD, mod_equivalences=((FIRE_DOT, COLD_SPELL, None),))  # a fire multiplier paired with a cold spell mod
    item = amulet(world, ExplicitMod(FIRE_DOT, (16,)))
    assert results(HarvestDamageSwap("fire", "cold").outcomes(world, item)) == {((COLD_SPELL, (1, 5)),): 1}


def test_the_swap_s_families_are_its_rows_mods_families():
    families = HarvestDamageSwap("fire", "cold").swapped_families(WORLD)
    assert {"TestFireDotMultiplier", "TestColdDotMultiplier"} <= families
    assert not {WORLD.mods[FIRE_SPELL].families[0], WORLD.mods[COLD_SPELL].families[0]} & families  # their row is not in this world


# --- the real data ---------------------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def data():
    return real_game_data()


def base_id(data, name: str) -> str:
    return next(b.id for b in data.base_items.values() if b.name == name)


def rare(data, name: str, *mods: ExplicitMod, influences=frozenset()) -> Item:
    return Item.build(data, base_id=base_id(data, name), item_level=84, rarity=Rarity.RARE, mods=mods, influences=frozenset(influences))


def test_the_table_is_the_one_poedb_shows_linked_to_the_pinned_export(data):
    table = load_equivalences()
    assert table.repoe_version == PIN.version == data.version  # the patch-update skill rebuilds it when the pin moves
    assert len(table.enabled) == 282 and len(table.enabled) + len(table.disabled) == 403
    assert data.mod_equivalences == table.enabled
    assert all(mod_id in data.mods for row in (*table.enabled, *table.disabled) for mod_id in row if mod_id is not None)


def test_a_wand_s_fire_damage_over_time_multiplier_becomes_the_cold_one_of_its_row(data):
    item = rare(data, "Driftwood Wand", ExplicitMod("FireDamageOverTimeMultiplier3", (26,)))
    assert results(HarvestDamageSwap("fire", "cold").outcomes(data, item)) == {(("ColdDamageOverTimeMultiplier3", (24,)),): 1}
    with pytest.raises(NotApplicableError):
        HarvestDamageSwap("fire", "lightning").outcomes(data, item)  # the row has no lightning mod


def test_an_ignite_hybrid_becomes_the_freeze_and_the_shock_hybrid_on_a_ring_that_rolls_them(data):
    both = {Influence.ELDER, Influence.SHAPER}
    item = rare(data, "Coral Ring", ExplicitMod("ChanceToIgniteAddedDamageUber2__", (0, 25, 50)), influences=both)
    assert results(HarvestDamageSwap("fire", "cold").outcomes(data, item)) == {(("ChanceToFreezeAddedDamageUber2", (0, 20, 41)),): 1}
    assert results(HarvestDamageSwap("fire", "lightning").outcomes(data, item)) == {(("ChanceToShockAddedDamageUber2", (0, 4, 82)),): 1}
    elder = rare(data, "Coral Ring", ExplicitMod("ChanceToIgniteAddedDamageUber2__", (0, 25, 50)), influences={Influence.ELDER})
    with pytest.raises(NotApplicableError, match="can spawn on this item"):
        HarvestDamageSwap("fire", "cold").outcomes(data, elder)  # the Shaper's freeze hybrid cannot roll on an Elder ring


def test_a_warlord_belt_s_fire_damage_becomes_the_redeemer_s_cold_damage_only_on_a_belt_of_both(data):
    mod = ExplicitMod("FireDamageInfluence1_", (18,))
    warlord = rare(data, "Leather Belt", mod, influences={Influence.WARLORD})
    with pytest.raises(NotApplicableError, match="can spawn on this item"):
        HarvestDamageSwap("fire", "cold").outcomes(data, warlord)
    both = rare(data, "Leather Belt", mod, influences={Influence.WARLORD, Influence.REDEEMER})
    assert results(HarvestDamageSwap("fire", "cold").outcomes(data, both)) == {(("ColdDamageInfluence1", (16,)),): 1}


# the mod types of the fire mods a fire to cold damage swap takes, among the mods an item rolls: typed from poedb's enabled rows with a
# `damage` mod, by reading each row's fire cell in the export. Before #1872 the rule of stat ids changed the first eight on an item; it
# also named the next four by their stat but found no target that rolls on the same item; the last eight it did not take at all
DAMAGE_FIRE_TYPES = {
    "FireDamage",  # added fire damage to attacks (rings, amulets, gloves, quivers)
    "FireDamagePercentage",
    "FireDamageWeaponPrefix",
    "TwoHandFireDamageWeaponPrefix",
    "LocalFireDamage",
    "LocalFireDamageTwoHand",
    "SpellAddedFireDamage",
    "SpellAddedFireDamageTwoHand",
    "FireDamagePercentagePrefix",  # the Warlord belt's; the cold one is the Redeemer's
    "SpellAddedFireDamageUber",  # the Elder helmet's; the cold one is the Shaper's
    "FireDamagePrefixFirePenetration",
    "LocalFireDamagePenetrationHybrid",
    "AddedFireDamageIfCritRecently",
    "ChanceToIgniteAddedDamage",  # becomes the freeze hybrid
    "ConvertPhysicalToFire",
    "PhysicalAddedAsFire",
    "FireDamageOverTimeMultiplier",
    "FireResistancePenetration",
    "LocalFirePenetration",
    "NearbyEnemyFireDamageResistance",  # the helmet aura: it carries both tags, the damage swap takes it
}


def _rolled(data, mod_id: str) -> bool:
    mod = data.mods[mod_id]
    return mod.domain == "item" and mod.generation_type in ("prefix", "suffix") and any(w.weight > 0 for w in mod.spawn_weights)


def test_the_source_sets_are_pinned(data):
    from crafting_system.actions.harvest_augment import DAMAGE_SOURCE_STATS, RESISTANCE_SOURCE_STATS, _swap_pairs

    damage = {old for old in _swap_pairs(data, DAMAGE_SOURCE_STATS, "fire", "cold") if _rolled(data, old)}
    assert len(damage) == 139 and {data.mods[old].type for old in damage} == DAMAGE_FIRE_TYPES
    assert sum(_rolled(data, old) for old in _swap_pairs(data, DAMAGE_SOURCE_STATS, "fire", "lightning")) == 125  # no lightning multiplier
    resistance = {old for old in _swap_pairs(data, RESISTANCE_SOURCE_STATS, "fire", "cold") if _rolled(data, old)}
    assert {data.mods[old].type for old in resistance} == {"FireResistance", "MaximumFireResist"} and len(resistance) == 11


def test_no_enabled_row_holds_a_critical_strike_multiplier_mod_an_item_rolls(data):
    # harvest_swap.damage_swap_excludes_crit_multiplier: the exclusion of 3.28.0 hotfix 8 changes nothing of the table's item rows
    assert not [
        mod_id
        for row in data.mod_equivalences
        for mod_id in row
        if mod_id is not None and _rolled(data, mod_id) and any("critical_strike_multiplier" in stat.id for stat in data.mods[mod_id].stats)
    ]
