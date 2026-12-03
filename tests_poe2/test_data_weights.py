"""Craft of Exile's PoE2 weights matched to the repoe-fork ids on the committed excerpt (#1836, owner 2026-12-03: these weights are
the truth). The excerpt keeps three of Craft of Exile's classes (9: dexterity boots, 12: strength boots, 92: a strongbox class
of its own), their bases, and the weights of the excerpt's mods; one item was hand-written (`BaseNotInRepoe`) to test the
drop of a base the export does not have."""

import json
from pathlib import Path

import pytest

from crafting_system_poe2.data.coverage import weight_coverage
from crafting_system_poe2.data.errors import RawFormatError
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.model import WeightProvenance
from crafting_system_poe2.data.normalize import REPOE_FILES, normalize_base_items, normalize_mods
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import normalize_weights, parse_coe

FIXTURES = Path(__file__).parent / "fixtures" / "data"
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
BOOTS = "Metadata/Items/Armours/Boots/"
TRAP = "Metadata/Items/Weapons/TwoHandWeapons/Traps/FourTrap1"
DNT_SWORD = "Metadata/Items/Weapons/OneHandWeapons/OneHandSwords/FourOneHandSword1Endgame"
PROVENANCE = WeightProvenance("estimated", "Craft of Exile", "0.5.5.5", "2026-11-26")


def raw_files() -> dict:
    return {name: json.loads((FIXTURES / "repoe" / name).read_text(encoding="utf-8")) for name in REPOE_FILES}


def raw_coe():
    return parse_coe((FIXTURES / "coe" / "data.json").read_bytes())


def fixture_data():
    return normalize_game_data(raw_files(), raw_coe(), version="0.5.5.10", weights_pin=WEIGHTS_PIN)


def test_weights_are_matched_by_repoe_id_per_class_of_bases():
    weights = fixture_data().weights
    assert weights.provenance == PROVENANCE
    assert sorted(weights.classes) == [9, 12]
    assert weights.classes[9].item_class == weights.classes[12].item_class == "Boots"
    assert weights.classes[9].bases == (BOOTS + "FourBootsDex1", BOOTS + "FourBootsDex2")
    assert dict(weights.classes[9].weights) == {
        "IncreasedLife1": 1000,
        "MovementVelocity1": 1000,
        "MovementVelocity5": 1000,
        "FireResist1": 1000,
        "AbyssModArmourJewelleryUlamanSuffixLightningChaosResistance": 1,
    }
    assert weights.weight("Strength1", BOOTS + "FourBootsStr1") == 1000
    assert weights.weight("Strength1", BOOTS + "FourBootsDex2") is None  # not in the dexterity class
    assert weights.weight("MovementVelocity1", TRAP) is None  # a base in no class


def test_what_the_match_drops_is_counted():
    assert dict(fixture_data().weights.dropped) == {
        "weights of mods not kept": 1,  # the Vaal implicit on class 9
        "weights of mods unknown to repoe": 0,
        "bases unknown to repoe": 2,  # the strongbox chest and the hand-written base
        "classes with no known base": 1,  # class 92
    }


def test_a_mod_unknown_to_the_export_is_counted_apart():
    raw = raw_files()
    mods = normalize_mods(raw["mods.json"])
    known = frozenset(raw["mods.json"]) - {"CorruptionLocalIncreasedEvasionRatingPercent1"}
    weights = normalize_weights(raw_coe(), mods, normalize_base_items(raw["base_items.json"]), PROVENANCE, known_mod_ids=known)
    assert weights.dropped["weights of mods unknown to repoe"] == 1
    assert weights.dropped["weights of mods not kept"] == 0


def test_coverage_lists_rollable_pairs_without_a_weight():
    """By hand: the three boots bases take 4 prefixes and suffixes each (life, two speeds, fire resistance) plus strength on
    the strength boots: 13 pairs, all weighted. The [DNT] sword (strength) and the trap (trap damage) are in no class: 2
    unweighted pairs. The desecrated mod has a weight but is not counted (not drawn by spawn tags)."""
    data = fixture_data()
    coverage = weight_coverage(data)
    assert (coverage.rollable, coverage.weighted) == (15, 13)
    assert sorted(coverage.unweighted) == [("Strength1", DNT_SWORD), ("TrapDamageOnWeapon1", TRAP)]
    assert coverage.weighted_not_rollable == ()
    assert coverage.unweighted_on_classed_bases(data) == ()
    assert coverage.mods_with_no_weight_anywhere(data) == ("TrapDamageOnWeapon1",)  # Strength1 has one on the strength boots
    assert coverage.by_domain == {"item": (15, 13), "misc": (0, 0)}  # the excerpt has no jewel


def test_coverage_counts_the_jewel_pairs_of_domain_misc():
    """On the item-model excerpt (#1858), by hand: the Emerald (tags jewel, dexjewel) takes all six jewel affixes of the excerpt
    (three prefixes, three suffixes, each with `dexjewel` 1), and Craft of Exile's class 71 weighs each of them 1: 6 pairs, all
    weighted, counted under `misc`. No item-domain mod is counted on the jewel, nor a jewel mod on the boots or the amulet."""
    from test_items_model import JEWEL, load_fixture

    data = load_fixture()
    coverage = weight_coverage(data)
    assert coverage.by_domain["misc"] == (6, 6)
    assert coverage.by_domain["item"] == (70, 70)
    assert (coverage.rollable, coverage.weighted) == (76, 76)
    jewel_mods = sorted(m.id for m in data.mods.values() if m.domain == "misc")
    assert jewel_mods == sorted(
        ["JewelAttackDamage", "JewelElementalDamage", "JewelEvasion", "JewelAttackSpeed", "JewelMovementSpeed", "JewelAttackCriticalChance"]
    )
    assert all(data.weights.weight(mod, JEWEL) == 1 for mod in jewel_mods)
    assert data.weights.dropped["weights of mods not kept"] == 0  # the jewel weights were counted here before #1858


def test_parse_coe_refuses_what_is_not_its_file():
    with pytest.raises(RawFormatError, match="must start with"):
        parse_coe(b'{"classes": {}}')
    with pytest.raises(RawFormatError, match="not valid JSON"):
        parse_coe(b"coedata={nope};")
    assert parse_coe(b"\xef\xbb\xbfcoedata={}; \n") == {}


def test_a_class_spanning_two_item_classes_or_a_bad_weight_is_refused():
    raw = raw_files()
    mods, bases = normalize_mods(raw["mods.json"]), normalize_base_items(raw["base_items.json"])
    coe = raw_coe()
    coe["items"]["entries"].append({"id": 1, "key": TRAP, "class": 9})
    with pytest.raises(RawFormatError, match="several item classes"):
        normalize_weights(coe, mods, bases, PROVENANCE)
    coe = raw_coe()
    coe["classmods"]["9"]["78"] = -1
    with pytest.raises(RawFormatError, match="a weight"):
        normalize_weights(coe, mods, bases, PROVENANCE)
    coe = raw_coe()
    coe["classmods"]["9"]["123456"] = 5
    with pytest.raises(RawFormatError, match="not in the mods table"):
        normalize_weights(coe, mods, bases, PROVENANCE)


def test_a_base_in_two_classes_or_a_class_listed_twice_is_refused():
    raw = raw_files()
    mods, bases = normalize_mods(raw["mods.json"]), normalize_base_items(raw["base_items.json"])
    coe = raw_coe()
    coe["items"]["entries"].append({"id": 2, "key": BOOTS + "FourBootsDex1", "class": 12})
    with pytest.raises(RawFormatError, match="two classes"):
        normalize_weights(coe, mods, bases, PROVENANCE)
    coe = raw_coe()
    coe["classes"]["entries"].append(dict(coe["classes"]["entries"][0]))
    with pytest.raises(RawFormatError, match="listed twice"):
        normalize_weights(coe, mods, bases, PROVENANCE)


def test_a_weight_is_returned_where_the_spawn_tags_refuse():
    """Craft of Exile weighs mods only an augment lets roll; the lookup gives the number, coverage lists the pair apart."""
    raw = raw_files()
    raw["mods.json"]["FireResist1"]["spawn_weights"] = [{"tag": "boots", "weight": 0}, {"tag": "default", "weight": 0}]
    data = normalize_game_data(raw, raw_coe(), version="0.5.5.10", weights_pin=WEIGHTS_PIN)
    assert data.weights.weight("FireResist1", BOOTS + "FourBootsDex1") == 1000
    assert ("FireResist1", BOOTS + "FourBootsDex1") in weight_coverage(data).weighted_not_rollable
