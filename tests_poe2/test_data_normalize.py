"""The committed excerpt of the repoe-fork PoE2 export normalizes into `GameData`; what is kept, what is dropped, and the
refusals (#1836). The excerpt was cut from the pinned 0.5.5.10 files: 12 mods, 6 bases and what they need."""

import copy
import json
from pathlib import Path

import pytest

from crafting_system_poe2.data.errors import RawFormatError
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.model import conflicts
from crafting_system_poe2.data.normalize import REPOE_FILES, normalize_augments, normalize_base_items, normalize_mods
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import parse_coe

FIXTURES = Path(__file__).parent / "fixtures" / "data"
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
BOOTS_DEX = "Metadata/Items/Armours/Boots/FourBootsDex1"
BOOTS_STR = "Metadata/Items/Armours/Boots/FourBootsStr1"


def raw_files() -> dict:
    return {name: json.loads((FIXTURES / "repoe" / name).read_text(encoding="utf-8")) for name in REPOE_FILES}


def fixture_data():
    return normalize_game_data(
        raw_files(), parse_coe((FIXTURES / "coe" / "data.json").read_bytes()), version="0.5.5.10", weights_pin=WEIGHTS_PIN
    )


def test_only_item_crafted_and_desecrated_affixes_are_kept():
    data = fixture_data()
    assert sorted((m.domain, m.generation_type, m.id) for m in data.mods.values()) == [
        ("crafted", "suffix", "StrIntMasterCraftedEvasionRating"),
        ("desecrated", "suffix", "AbyssModArmourJewelleryUlamanSuffixLightningChaosResistance"),
        ("item", "prefix", "EssenceAbyssPrefix"),  # essence-only mods of #1855's excerpt (spawn weight 0 everywhere)
        ("item", "prefix", "EssenceGrantedPassive"),
        ("item", "prefix", "IncreasedLife1"),
        ("item", "prefix", "MovementVelocity1"),
        ("item", "prefix", "MovementVelocity5"),
        ("item", "prefix", "TrapDamageOnWeapon1"),
        ("item", "suffix", "AlloySpiritOnBoots1"),
        ("item", "suffix", "EssenceAbyssSuffix"),
        ("item", "suffix", "FireResist1"),
        ("item", "suffix", "Strength1"),
    ]
    # dropped: a crafted `unique` (LifeCrafted1__), an item `corrupted` (Vaal implicit), a strongbox mod
    assert not {"LifeCrafted1__", "CorruptionLocalIncreasedEvasionRatingPercent1", "StrongboxChestItemQuantity1"} & set(data.mods)


def test_jewel_affixes_of_domain_misc_are_kept_and_its_unique_and_corrupted_mods_dropped():
    """The jewels' affixes are of domain `misc` (#1858): a misc prefix and suffix are kept, a misc `unique` (a unique jewel's
    fixed mod) and `corrupted` (Vaal outcome) are dropped like their item-domain kin. Hand-written from the excerpt's Strength1."""
    raw = raw_files()["mods.json"]
    for mod_id, generation_type in (("JewelPrefix", "prefix"), ("JewelSuffix", "suffix"), ("JewelUnique", "unique"), ("JewelVaal", "corrupted")):
        raw[mod_id] = {**copy.deepcopy(raw["Strength1"]), "domain": "misc", "generation_type": generation_type}
    mods = normalize_mods(raw)
    assert (mods["JewelPrefix"].domain, mods["JewelPrefix"].generation_type) == ("misc", "prefix")
    assert (mods["JewelSuffix"].domain, mods["JewelSuffix"].generation_type) == ("misc", "suffix")
    assert not {"JewelUnique", "JewelVaal"} & set(mods)


def test_a_mod_keeps_group_level_stats_essence_flag_and_can_roll_per_tag():
    data = fixture_data()
    speed = data.mods["MovementVelocity5"]
    assert speed.groups == ("MovementVelocity",)
    assert speed.required_level == 65
    assert [(s.id, s.min, s.max) for s in speed.stats] == [("base_movement_velocity_+%", 30, 30)]
    assert speed.is_essence_only is False
    assert data.mods["EssenceGrantedPassive"].is_essence_only is True
    strength = data.mods["Strength1"]
    assert strength.can_roll_on(data.base_items[BOOTS_STR].tags)
    assert not strength.can_roll_on(data.base_items[BOOTS_DEX].tags)  # `default` comes later with 0
    assert not data.mods["EssenceGrantedPassive"].can_roll_on(data.base_items[BOOTS_DEX].tags)
    assert conflicts(data.mods["MovementVelocity1"], speed)
    assert not conflicts(speed, strength)


def test_can_roll_agrees_with_the_exports_mods_by_base():
    """The export's own `mods_by_base` lists, per tag set, the prefixes and suffixes that can roll; the spawn tags give the
    same answer for the mods of the base's own domain (checked on the whole 0.5.5.10 export too: no disagreement in 1,880
    released item bases and 8 released jewels)."""
    data = fixture_data()
    for pool in data.mod_pools:
        listed = set(pool.mods.get("prefix", ())) | set(pool.mods.get("suffix", ()))
        for base_id in pool.bases:
            tags = data.base_items[base_id].tags
            domain = data.base_items[base_id].domain
            rollable = {m.id for m in data.mods.values() if m.domain == domain and m.can_roll_on(tags)}
            assert rollable == listed, (pool.item_class_name, base_id)


def test_bases_classes_tags_augments_and_translations():
    data = fixture_data()
    boots = data.base_items[BOOTS_DEX]
    assert (boots.item_class, boots.domain, boots.release_state) == ("Boots", "item", "released")
    assert boots.requirements[0] > 0 and boots.inventory_size == (2, 2)
    assert data.base_items["Metadata/Items/Currency/CurrencyWeaponQuality"].requirements == (0, 0, 0, 0)
    assert data.item_classes["Boots"].name == "Boots"
    assert "boots" in data.tags
    idol = data.augments["Metadata/Items/SoulCores/IdolCorrupted1"]
    assert any(e.targets == ("[MartialWeapon|Martial Weapon], Wand or Staff",) for e in idol.effects)  # a string target
    speed = next(t for t in data.stat_translations if t.ids == ("base_movement_velocity_+%",))
    assert speed.lines[0].string and speed.trade_stat_ids
    assert any(c.negated for t in data.stat_translations for line in t.lines for c in line.conditions)


def test_a_spawn_weight_other_than_0_or_1_is_refused():
    raw = raw_files()["mods.json"]
    raw["Strength1"]["spawn_weights"][0]["weight"] = 1000
    with pytest.raises(RawFormatError, match="0 or 1"):
        normalize_mods(raw)


@pytest.mark.parametrize(
    "spoil, message",
    [
        (lambda m: m.pop("groups"), "missing field 'groups'"),
        (lambda m: m.update(required_level=True), "'required_level' must be an integer"),
        (lambda m: m["stats"][0].update(min="5"), "'stats\\[0\\].min' must be an integer"),
        (lambda m: m.update(is_essence_only=0), "true or false"),
    ],
)
def test_a_kept_mod_of_the_wrong_shape_is_refused_by_name(spoil, message):
    raw = raw_files()["mods.json"]
    spoil(raw["Strength1"])
    with pytest.raises(RawFormatError, match=f"mod 'Strength1': .*{message}"):
        normalize_mods(raw)


def test_a_dropped_mod_is_not_validated_beyond_its_domain():
    raw = raw_files()["mods.json"]
    raw["StrongboxChestItemQuantity1"].pop("stats")
    assert "StrongboxChestItemQuantity1" not in normalize_mods(raw)


def test_other_refusals():
    with pytest.raises(RawFormatError, match="keyed by id"):
        normalize_mods([])
    bases = copy.deepcopy(raw_files()["base_items.json"])
    bases[BOOTS_DEX]["requirements"] = []
    with pytest.raises(RawFormatError, match="requirements"):
        normalize_base_items(bases)
    augments = raw_files()["augments.json"]
    next(iter(augments.values()))["type_id"] = 3
    with pytest.raises(RawFormatError, match="type_id"):
        normalize_augments(augments)


def test_the_first_tag_the_base_has_decides_even_when_a_later_one_says_yes():
    raw = raw_files()["mods.json"]
    raw["Strength1"]["spawn_weights"] = [
        {"tag": "dex_armour", "weight": 0},
        {"tag": "boots", "weight": 1},
        {"tag": "default", "weight": 0},
    ]
    strength = normalize_mods(raw)["Strength1"]
    assert not strength.can_roll_on(("dex_armour", "boots", "armour", "default"))
    assert strength.can_roll_on(("str_armour", "boots", "armour", "default"))
    assert not strength.can_roll_on(("ring",))  # no tag of the base listed: cannot roll
