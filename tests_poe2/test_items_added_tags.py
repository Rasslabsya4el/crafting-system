"""#1988: the tags an item's explicit mods add (`Mod.adds_tags`, `mod_weight.explicit_mods_add_tags`) are read by the pool, the kept
pool and the search's key, on the pinned repoe-fork export 0.5.5.10 (the fixture `pinned_export`; the CI job `poe2` fetches it and
requires it, #1973; elsewhere these tests are skipped where the cache does not hold it).

The hand-worked case, from the export's records. An Attuned Wand (tags wand, onehand, default: no `no_*_spell_mods` tag of its
own) at item level 20. `ColdDamagePrefixOnWeapon1` (prefix, group WeaponDamageTypePrefix) adds no_fire_spell_mods,
no_lightning_spell_mods, no_chaos_spell_mods and no_physical_spell_mods. Every suffix that reads one of those four before the wand
tag leaves the pool, with its Craft of Exile weight on the wand's class:

- IgniteChanceIncrease1 (level 15; no_fire_spell_mods 0, wand 1, ...), 1000;
- ShockChanceIncrease1 (level 15; no_lightning_spell_mods 0, wand 1, ...), 1000;
- the fire, lightning, chaos and physical spell gem level mods of weapons, tiers 1 (level 2, 1000) and 2 (level 18, 750): 4 x 1750.

That is 9,000 of weight. FreezeDamageIncrease1 reads no_cold_spell_mods, which the cold prefix does not add: it stays, as does the
cold spell gem level. The suffixes of the bare magic wand weigh 24,950 in all; with the cold prefix 15,950.

And the other way: `IgniteChanceIncrease1` adds no_cold_spell_mods, no_lightning_spell_mods and no_chaos_spell_mods. On a rare
Attuned Wand of item level 20 holding it, the cold, lightning and chaos spell damage prefixes of levels 2, 8 and 16 (500 each,
9 x 500 = 4,500) leave the prefixes, and the cold, lightning and chaos spell gem levels of tiers 1 and 2 (3 x 1750 = 5,250) and
FreezeDamageIncrease1 and ShockChanceIncrease1 (2 x 1000) leave the suffixes (7,250).
"""

import dataclasses
from collections import defaultdict

import pytest

from crafting_system_poe2.abstraction import Keying, state_of
from crafting_system_poe2.actions import Annulment, Chaos, Exalted, OrbTier
from crafting_system_poe2.actions.draw import pool_of
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side, item_tags, pool
from crafting_system_poe2.items.tiers import ladder_key, tier_table
from crafting_system_poe2.rules import get_rule

WAND = "Metadata/Items/Weapons/OneHandWeapons/Wands/FourWand3"  # Attuned Wand
FOCUS = "Metadata/Items/Armours/Focii/FourFocus3"  # Antler Focus
COLD = "ColdDamagePrefixOnWeapon1"
FIRE = "FireDamagePrefixOnWeapon1"
IGNITE = "IgniteChanceIncrease1"
CLAIM = get_rule("mod_weight.explicit_mods_add_tags")
ORBS = (*(orb(tier) for orb in (Exalted, Chaos) for tier in OrbTier), Annulment())


@pytest.fixture(scope="module")
def data(pinned_export):
    return pinned_export


def weights(found, side):
    return {entry.mod_id: entry.weight for entry in found.entries if entry.side is side}


def test_the_records_the_hand_numbers_read(data):
    assert data.version == "0.5.5.10"
    assert data.base_items[WAND].tags == ("wand", "onehand", "default")
    assert data.mods[COLD].adds_tags == ("no_fire_spell_mods", "no_lightning_spell_mods", "no_chaos_spell_mods", "no_physical_spell_mods")
    assert data.mods[IGNITE].adds_tags == ("no_cold_spell_mods", "no_lightning_spell_mods", "no_chaos_spell_mods")
    assert [(spawn.tag, spawn.can_roll) for spawn in data.mods[IGNITE].spawn_tags][:2] == [("no_fire_spell_mods", False), ("wand", True)]


def test_a_cold_spell_prefix_on_a_wand_refuses_the_ignite_and_shock_suffixes_and_the_other_spell_gem_levels(data):
    bare = weights(pool(data, Item.build(data, WAND, 20, Rarity.MAGIC)), Side.SUFFIX)
    cold = Item.build(data, WAND, 20, Rarity.MAGIC, [ExplicitMod(COLD)])
    assert cold.added_tags(data) == frozenset(data.mods[COLD].adds_tags)
    held = weights(pool(data, cold), Side.SUFFIX)
    gone = {mod_id: bare[mod_id] for mod_id in bare.keys() - held.keys()}
    assert gone == {
        "IgniteChanceIncrease1": 1000,
        "ShockChanceIncrease1": 1000,
        **{f"Global{element}SpellGemsLevelWeapon1": 1000 for element in ("Fire", "Lightning", "Chaos", "Physical")},
        **{f"Global{element}SpellGemsLevelWeapon2": 750 for element in ("Fire", "Lightning", "Chaos", "Physical")},
    }
    assert held.keys() <= bare.keys() and {"FreezeDamageIncrease1", "GlobalColdSpellGemsLevelWeapon1"} <= held.keys()
    assert sum(bare.values()) == 24_950 and sum(held.values()) == 15_950


def test_an_ignite_suffix_on_a_wand_refuses_the_cold_lightning_and_chaos_spell_prefixes(data):
    bare = pool(data, Item.build(data, WAND, 20, Rarity.RARE))
    found = pool(data, Item.build(data, WAND, 20, Rarity.RARE, [ExplicitMod(IGNITE)]))
    prefixes = weights(bare, Side.PREFIX).keys() - weights(found, Side.PREFIX).keys()
    assert prefixes == {f"{element}DamagePrefixOnWeapon{tier}" for element in ("Cold", "Chaos") for tier in (1, 2)} | {
        "ColdDamagePrefixOnWeapon3_",
        "ChaosDamagePrefixOnWeapon3",
        "LightningDamagePrefixOnWeapon1_",
        "LightningDamagePrefixOnWeapon2",
        "LightningDamagePrefixOnWeapon3",
    }
    assert found.total(Side.PREFIX) == bare.total(Side.PREFIX) - 4_500
    # the ignite group itself (1000) leaves by its group, then 3 x 1750 of gem levels and 2 x 1000 by the tags
    assert found.total(Side.SUFFIX) == bare.total(Side.SUFFIX) - 1_000 - 7_250


def test_on_a_focus_a_cold_spell_prefix_changes_no_suffix(data):
    """FireDamagePrefixOnWeapon1 and its kind read the focus tag first, and no suffix of a focus reads a no_*_spell_mods tag."""
    assert data.mods[COLD].can_roll_on(item_tags(data, FOCUS))
    bare = weights(pool(data, Item.build(data, FOCUS, 82, Rarity.MAGIC)), Side.SUFFIX)
    held = weights(pool(data, Item.build(data, FOCUS, 82, Rarity.MAGIC, [ExplicitMod(COLD)])), Side.SUFFIX)
    assert held == bare


def test_the_kept_pool_is_not_served_to_an_item_whose_mods_add_other_tags(data):
    """A cold and a fire spell prefix share their one mod group, so the items differ only in the tags their mods add."""
    cold = Item.build(data, WAND, 82, Rarity.RARE, [ExplicitMod(COLD)])
    fire = Item.build(data, WAND, 82, Rarity.RARE, [ExplicitMod(FIRE)])
    assert cold.groups(data) == fire.groups(data)
    first, second = pool_of(data, cold), pool_of(data, fire)
    assert "FreezeDamageIncrease1" in first.weights() and "IgniteChanceIncrease1" not in first.weights()
    assert "IgniteChanceIncrease1" in second.weights() and "FreezeDamageIncrease1" not in second.weights()
    assert second == pool(data, fire)


def test_a_refusing_tag_refuses_a_whole_ladder_and_leaves_the_other_tiers_as_they_were(data):
    """The claim's last sentence, on every tag set of a released base: for each set of tags a mod adds, and for all of them at
    once, the ladders the tags leave keep every rung and every tier, and a ladder the tags touch is gone whole."""
    added_sets = {mod.adds_tags for mod in data.mods.values() if mod.adds_tags}
    added_sets.add(tuple(sorted({tag for tags in added_sets for tag in tags})))
    bases: dict[frozenset[str], str] = {}
    for base in data.base_items.values():
        if base.release_state == "released":
            bases.setdefault(frozenset(base.tags).union(base.implicit_tags), base.id)
    touched_bases = 0
    for base_id in sorted(bases.values()):
        plain = tier_table(data, base_id)
        for added in sorted(added_sets):
            table = tier_table(data, base_id, frozenset(added))
            assert table.keys() <= plain.keys(), (base_id, added)
            assert all(plain[mod_id] == tier for mod_id, tier in table.items()), (base_id, added)
            ladders: dict[tuple, set[bool]] = defaultdict(set)
            for mod_id in plain:
                ladders[ladder_key(data.mods[mod_id])].add(mod_id in table)
            assert all(len(kept) == 1 for kept in ladders.values()), (base_id, added)
            touched_bases += table.keys() != plain.keys()
    assert touched_bases > 0


def test_the_claim_counts_the_mods_that_add_tags(data):
    adders = [mod for mod in data.mods.values() if mod.adds_tags]
    assert len(adders) == 166 and "166 prefixes and suffixes" in CLAIM.statement
    assert {mod.generation_type for mod in adders} == {"prefix", "suffix"}
    assert {tag for mod in adders for tag in mod.adds_tags} == {
        f"no_{element}_spell_mods" for element in ("fire", "cold", "lightning", "chaos", "physical")
    }
    by_group: dict[tuple[str, ...], int] = defaultdict(int)
    for mod in adders:
        by_group[mod.groups] += 1
    assert dict(by_group) == {
        ("WeaponDamageTypePrefix",): 80,  # the spell damage prefixes
        ("IncreaseSocketedGemLevel",): 65,  # the spell gem levels
        ("IgniteChanceIncrease",): 7,
        ("FreezeDamageIncrease",): 7,
        ("ShockChanceIncrease",): 7,
    }
    for mod in adders:
        assert not any(spawn.tag in mod.adds_tags for spawn in mod.spawn_tags), mod.id  # never its own


def test_the_state_tells_apart_two_spell_prefixes_of_one_group(data):
    cold = state_of(Item.build(data, WAND, 82, Rarity.RARE, [ExplicitMod(COLD)]), data, lambda _: ())
    fire = state_of(Item.build(data, WAND, 82, Rarity.RARE, [ExplicitMod(FIRE)]), data, lambda _: ())
    assert cold.slots[0].groups == fire.slots[0].groups and cold != fire
    assert cold.slots[0].tags == tuple(sorted(data.mods[COLD].adds_tags))


def test_on_a_wand_no_group_the_added_tags_touch_is_junk(data):
    """The cast speed suffix is the goal; every other group of the wand's pool meets nothing. The spell damage prefixes, the spell
    gem levels and the ignite, freeze and shock suffixes add or read the tags, so they stay explicit; the others are junk."""
    start = Item.build(data, WAND, 82, Rarity.NORMAL)
    cast = {entry.mod_id for entry in pool(data, dataclasses.replace(start, rarity=Rarity.RARE)).entries}
    cast = {mod_id for mod_id in cast if data.mods[mod_id].groups == ("IncreasedCastSpeed",)}
    key = Keying.of(data, start, lambda mod_id: (0,) if mod_id in cast else (), ORBS)
    junk = {groups[0] for groups in key.junk}
    assert {"WeaponDamageTypePrefix", "IncreaseSocketedGemLevel", "IgniteChanceIncrease", "FreezeDamageIncrease"}.isdisjoint(junk)
    assert "ShockChanceIncrease" not in junk and "IncreasedCastSpeed" not in junk
    assert {"Intelligence", "IncreasedMana", "ManaRegeneration"} <= junk
