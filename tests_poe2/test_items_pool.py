"""The pool of an item (#1852): which mods an add can roll on it now, with Craft of Exile's weights (`ModWeights.weight`, the
owner's decision of 2026-12-03), on the committed excerpt `fixtures/items/`. Each expected pool below is written by hand from the
excerpt's records; the comments give the reasons each mod of the excerpt is in or out."""

import dataclasses
from types import MappingProxyType

import pytest
from test_items_model import AMULET, BOOTS, DESECRATED, JEWEL, data, jewel_data, mods  # noqa: F401  (pytest fixtures)

from crafting_system_poe2.items import ExplicitMod, Item, LimitRaise, Rarity, Side, pool, weighted_but_refused

P, S = Side.PREFIX, Side.SUFFIX


def entries(found) -> list[tuple[str, Side, int]]:
    return [(entry.mod_id, entry.side, entry.weight) for entry in found.entries]


def test_a_magic_boot(data):
    """Rawhide Boots, magic, item level 15, prefix IncreasedLife2: the prefix side is full (1 of 1). Suffixes of the excerpt with a
    required level of 15 or less that roll on boots: FireResist1 (1), FireResist2 (12), Dexterity1 (1), Dexterity2 (11).
    Out: FireResist3 (24) and up, Dexterity3 (22) and up, ChaosResist1 (16); Strength and CriticalStrikeChance1 do not roll on dex
    boots; the desecrated mod is drawn by no add."""
    item = Item.build(data, BOOTS, 15, Rarity.MAGIC, mods("IncreasedLife2"))
    found = pool(data, item)
    assert entries(found) == [
        ("Dexterity1", S, 1000),
        ("Dexterity2", S, 1000),
        ("FireResist1", S, 1000),
        ("FireResist2", S, 1000),
    ]
    assert found.total() == 4000 and found.unweighted == ()


def test_a_rare_amulet_with_a_fractured_mod(data):
    """Jade Amulet, rare, item level 20, fractured IncreasedLife3 and FireResist2: 2 prefixes and 2 suffixes free. Prefixes: the
    IncreasedLife group is taken (fractured mods count like any other); IncreasedMana1..3 (1, 6, 16) and SpellDamage1 (1) roll;
    MovementVelocity does not roll on amulets; SpellDamageRing1 is weighted 1 by Craft of Exile on amulets but the amulet's tags
    refuse it (#1846). Suffixes: the FireResist group is taken; ChaosResist1 (16, weight 250), CriticalStrikeChance1 (5),
    Dexterity1, 2 (1, 11), Strength1, 2 (1, 11). Out by level: ChaosResist2 (30), Dexterity3, Strength... (22)."""
    item = Item.build(data, AMULET, 20, Rarity.RARE, [ExplicitMod("IncreasedLife3", fractured=True), ExplicitMod("FireResist2")])
    found = pool(data, item)
    assert entries(found) == [
        ("IncreasedMana1", P, 1000),
        ("IncreasedMana2", P, 1000),
        ("IncreasedMana3", P, 1000),
        ("SpellDamage1", P, 1000),
        ("ChaosResist1", S, 250),
        ("CriticalStrikeChance1", S, 1000),
        ("Dexterity1", S, 1000),
        ("Dexterity2", S, 1000),
        ("Strength1", S, 1000),
        ("Strength2", S, 1000),
    ]
    assert found.total(P) == 4000 and found.total(S) == 5250


def test_a_rare_jewel(jewel_data):
    """Emerald, rare, item level 30, JewelAttackDamage (prefix) and JewelAttackSpeed (suffix): 1 prefix and 1 suffix free of 2 + 2.
    Every jewel mod of the excerpt has level 1 and Craft of Exile weight 1; the two on the item leave JewelElementalDamage,
    JewelEvasion (prefixes) and JewelAttackCriticalChance, JewelMovementSpeed (suffixes)."""
    item = Item.build(jewel_data, JEWEL, 30, Rarity.RARE, mods("JewelAttackDamage", "JewelAttackSpeed"))
    assert entries(pool(jewel_data, item)) == [
        ("JewelElementalDamage", P, 1),
        ("JewelEvasion", P, 1),
        ("JewelAttackCriticalChance", S, 1),
        ("JewelMovementSpeed", S, 1),
    ]
    full = Item.build(jewel_data, JEWEL, 30, Rarity.RARE, mods("JewelAttackDamage", "JewelElementalDamage", "JewelAttackSpeed"))
    assert entries(pool(jewel_data, full)) == [("JewelAttackCriticalChance", S, 1), ("JewelMovementSpeed", S, 1)]


def test_the_base_tags_win_over_a_craft_of_exile_weight_on_a_refused_pair(data):
    """#1846: on the excerpt Craft of Exile weighs 2 pairs the bases' tags refuse: TimeInfluenceMovementSpeed1 (chronomancy, 1000)
    on the boots and SpellDamageRing1 (genesis_tree_caster, 1) on the amulet. Neither is in a pool, even with room and level."""
    assert weighted_but_refused(data, BOOTS) == ("TimeInfluenceMovementSpeed1",)
    assert weighted_but_refused(data, AMULET) == ("SpellDamageRing1",)
    assert data.weights.weight("TimeInfluenceMovementSpeed1", BOOTS) == 1000
    boots = pool(data, Item.build(data, BOOTS, 100, Rarity.RARE))
    amulet = pool(data, Item.build(data, AMULET, 100, Rarity.RARE))
    assert "TimeInfluenceMovementSpeed1" not in boots.weights()
    assert "SpellDamageRing1" not in amulet.weights()
    assert DESECRATED not in boots.weights() and DESECRATED not in amulet.weights()


def test_a_mod_the_tags_admit_with_no_weight_is_listed_not_drawn(data):
    no_weight = dict(data.weights.classes[data.weights.class_of_base[BOOTS]].weights)
    del no_weight["Dexterity1"]
    classes = dict(data.weights.classes)
    class_id = data.weights.class_of_base[BOOTS]
    classes[class_id] = dataclasses.replace(classes[class_id], weights=MappingProxyType(no_weight))
    thinned = dataclasses.replace(data, weights=dataclasses.replace(data.weights, classes=MappingProxyType(classes)))
    found = pool(thinned, Item.build(thinned, BOOTS, 15, Rarity.MAGIC, mods("IncreasedLife2")))
    assert [entry.mod_id for entry in found.entries] == ["Dexterity2", "FireResist1", "FireResist2"]
    assert found.unweighted == ("Dexterity1",)


def test_the_plus_one_suffix_raise_opens_the_suffix_side(data):
    three = mods("FireResist1", "Dexterity1", "Strength1")
    plain = pool(data, Item.build(data, AMULET, 20, Rarity.RARE, three))
    assert plain.weights(S) == {}
    raised = pool(data, Item.build(data, AMULET, 20, Rarity.RARE, three, raised=LimitRaise(suffix=1)))
    assert raised.weights(S) == {"ChaosResist1": 250, "CriticalStrikeChance1": 1000}
    assert raised.weights(P) == plain.weights(P)


def test_an_unrevealed_slot_fills_its_side_and_a_normal_item_has_no_pool(data):
    two = mods("IncreasedLife2", "IncreasedMana1")
    assert pool(data, Item.build(data, AMULET, 20, Rarity.RARE, two)).weights(P) == {"SpellDamage1": 1000}
    assert pool(data, Item.build(data, AMULET, 20, Rarity.RARE, two, unrevealed=(Side.PREFIX,))).weights(P) == {}
    assert pool(data, Item.build(data, BOOTS, 80, Rarity.NORMAL)).entries == ()


@pytest.mark.parametrize("rarity", [Rarity.MAGIC, Rarity.RARE])
def test_the_crafted_mod_blocks_its_group(data, rarity):
    item = Item.build(data, BOOTS, 15, rarity, [ExplicitMod("FireResist1", crafted=True)])
    assert not any(mod_id.startswith("FireResist") for mod_id in pool(data, item).weights())
