"""#2222: a Harvest swap takes a mod only through a row of the game's Mod Equivalencies table, and a mod in no row is refused with its name.

The sweep of 5 Dec found the damage swap Fire to Cold refused on a rare Sceptre holding `LocalAddedFireDamage11`, local added Fire
Damage (102-140) to (207-242), while `LocalAddedFireDamage10_` swaps. The table is read by mod id, row by row, from the game's own
table (poedb's datamined Mod Equivalencies, `src/crafting_system/data/mod_equivalencies.json`); it pairs no tier by its index, so a
tier missing from it is a tier the game's table leaves out. Local added Fire has eleven tiers in 3.29.3.3 and Cold and Lightning ten:
the eleventh, unlike the ten, has a spawn weight on one tag only, `deepwater_sword`, which no base of the export carries, and the table
(405 rows, read 2026-12-03, patch 3.30.0E shown) has no row for its text; Craft of Exile's data has no such tier either (its top local
Fire tier on one-handed weapons is (89-121) to (180-210)). So the game swaps it into nothing, and the honest answer is the refusal,
named (`docs/research/2026-12-05-harvest-swap-top-tier.md`).

On the real 3.29.3.3 data, through the planner's entry (`plan_target`): the item with tier 10 is planned with one swap, certain (its
row pairs it with `LocalAddedColdDamage10__`, which a Sceptre rolls at item level 82); the item with tier 11 is refused, and the
refusal names the mod and the reason instead of only "no policy reaches the goal". Each mod of a kind and element the table's enabled
rows use that has no row is listed and checked: none spawns on a base of the export with no influence.
These skip cleanly when the dump is not cached (CI has it). Rules: OR-13 (say why), OR-23 (all known evidence), OR-55.
"""

import dataclasses
import datetime

import pytest
from abstraction_support import real_game_data

import crafting_system.cli  # noqa: F401  (names the presenter a finished plan needs, #882)
from crafting_system.items import ExplicitMod
from crafting_system.planner import PlanError, PlanSettings, plan_target
from crafting_system.planner._no_plan import no_plan_answer
from crafting_system.prices import PriceEntry, PriceFile
from crafting_system.targets import parse_target

VIVID, RANCOUR, START = 0.02, 10.0, 5.0  # Chaos: one use of the Fire to Cold damage swap is 500 Vivid and one Rancour, 20 c here

TARGET = """base: Metadata/Items/Weapons/OneHandWeapons/OneHandMaces/Sceptre9
item_level: 83
influence: []
requirements:
  - family: ColdDamage
    not_crafted: true
start_item:
  rarity: rare
  mods:
    - mod: {mod}
      values: {values}
start: bought
"""


@pytest.fixture(scope="module")
def data():
    return real_game_data()


def _prices() -> PriceFile:
    prices = {"Vivid Crystallised Lifeforce": PriceEntry(VIVID, "test"), "Crystallised Rancour": PriceEntry(RANCOUR, "test")}
    return PriceFile("Test", datetime.datetime(2026, 12, 5, tzinfo=datetime.UTC), 300.0, prices)


def _plan(data, mod: str, values: str):
    target = parse_target(TARGET.format(mod=mod, values=values), data, source="sceptre.yaml")
    settings = PlanSettings(methods=("harvest-damage-swap",), start_price=START, recipe_starts=False)
    return target, plan_target(data, target, _prices(), settings)


def test_the_tenth_fire_tier_is_swapped_into_the_tenth_cold_tier_in_one_certain_use(data):
    assert ("LocalAddedFireDamage10_", "LocalAddedColdDamage10__", "LocalAddedLightningDamage10") in data.mod_equivalences
    _, plan = _plan(data, "LocalAddedFireDamage10_", "[100, 200]")
    assert plan.mean_remaining == pytest.approx(500 * VIVID + RANCOUR, rel=1e-12)  # one use, and the goal is met for certain
    assert {action.label for action in plan.view_policy.values()} == {"Harvest Swap Damage Fire to Cold"}


def test_the_eleventh_fire_tier_has_no_row_and_its_refusal_names_the_mod_and_the_game_s_table(data):
    assert not any("LocalAddedFireDamage11" in row for row in data.mod_equivalences)
    # Since #2256 a target file can no longer hold this item (its mod rolls on no Sceptre, so `parse_target` refuses it on the mod's line,
    # `tests/test_start_mod_sources_2256.py`); the item is built directly, so the planner's own refusal stays under test.
    target = parse_target(TARGET.format(mod="LocalAddedFireDamage10_", values="[100, 200]"), data, source="sceptre.yaml")
    start = target.start_item.changed(data, mods=(ExplicitMod("LocalAddedFireDamage11", (120, 225)),))
    target = dataclasses.replace(target, start_item=start)
    settings = PlanSettings(methods=("harvest-damage-swap",), start_price=START, recipe_starts=False)
    with pytest.raises(PlanError) as refused:
        plan_target(data, target, _prices(), settings)
    words = str(refused.value)
    assert "The start item takes none of the offered methods" in words
    assert (
        "Harvest Swap Damage Fire to Cold: a Harvest damage swap cannot be used here: Adds (102-140) to (207-242) Fire Damage "
        "(LocalAddedFireDamage11) has no cold equivalent in the game's table (Mod Equivalencies)"
    ) in words
    answer = no_plan_answer(refused.value, target)
    assert any("LocalAddedFireDamage11" in line and "no cold equivalent" in line for line in answer.why)


def test_a_mod_with_a_row_whose_target_cannot_spawn_on_the_item_is_named_with_that_reason(data):
    """The reason of the other refusal, a row whose mod the item cannot roll (harvest_swap.target_spawns_on_the_item): the tier-11 mod is
    put in a row of its own with the tenth Cold tier, so the row exists and the Fire mod cannot spawn on a Sceptre."""
    world = dataclasses.replace(data, mod_equivalences=(("LocalAddedFireDamage11", "LocalAddedColdDamage10__", None),))
    with pytest.raises(PlanError, match=r"LocalAddedFireDamage11\) has the cold equivalent .*LocalAddedColdDamage10__\) in the game's table, but the mod itself is not a mod that can spawn on this item"):
        _plan(world, "LocalAddedFireDamage11", "[120, 225]")


INFLUENCES = ("_shaper", "_elder", "_crusader", "_eyrie", "_basilisk", "_adjudicator")


def test_every_mod_of_a_kind_the_table_swaps_that_a_plain_base_rolls_has_a_row(data):
    """The check of the ticket for every element pair: of the mod types the table's enabled rows use, every prefix or suffix of the item
    domain with no row spawns on no plain base of the export (its tags are an influence's, which pairs no element with another, or a tag
    no base carries, as the eleventh local Fire tier's `deepwater_sword`). A new pin whose table misses a tier a plain base rolls fails here."""
    in_row = {mod_id for row in data.mod_equivalences for mod_id in row if mod_id}
    types = {data.mods[mod_id].type for mod_id in in_row if mod_id in data.mods}
    base_tags = {tag for base in data.base_items.values() for tag in base.tags}
    rowless = {
        mod_id: [weight.tag for weight in mod.spawn_weights if weight.weight > 0]
        for mod_id, mod in data.mods.items()
        if mod.type in types and mod.domain == "item" and mod.generation_type in ("prefix", "suffix") and mod_id not in in_row
    }
    plain = {mod_id: tags for mod_id, tags in rowless.items() if any(tag in base_tags and not tag.endswith(INFLUENCES) for tag in tags)}
    assert plain == {}
    rolling = {mod_id: tags for mod_id, tags in rowless.items() if tags}
    influenced = {mod_id for mod_id, tags in rolling.items() if all(tag.endswith(INFLUENCES) for tag in tags)}
    assert (len(rolling), len(influenced), set(rolling) - influenced) == (42, 41, {"LocalAddedFireDamage11"})  # (docs/research note, 2026-12-05)
    assert rowless["LocalAddedFireDamage11"] == ["deepwater_sword"] and "deepwater_sword" not in base_tags
