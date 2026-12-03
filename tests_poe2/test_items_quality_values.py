"""Rolled values of explicit mods and quality checked against the claims `quality.*` (#1861), on the committed excerpt
`fixtures/quality/` (made by its `make_excerpt.py`: Rawhide Boots, Iron Ring, Breach Ring, Rawhide Belt, Broadhead Quiver, Emerald;
repoe-fork 0.5.5.10).

The excerpt's stat ranges: IncreasedLife3 base_maximum_life 30..39; AddedPhysicalDamage4 4..6 and 8..11 (two stats, in that
order); EssenceBreach local_maximum_quality_+ 20..20.
"""

import json
from pathlib import Path

import pytest

from crafting_system_poe2.data import normalize as normalize_module
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import parse_coe
from crafting_system_poe2.items import ExplicitMod, Item, Quality, Rarity, StateError, ValueRangeError, quality_limit
from crafting_system_poe2.rules import Confidence, get_rule

FIXTURES = Path(__file__).parent / "fixtures" / "quality"
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
BOOTS = "Metadata/Items/Armours/Boots/FourBootsDex1"
RING = "Metadata/Items/Rings/FourRing1"
BREACH_RING = "Metadata/Items/Rings/FourRingBreach"
BELT = "Metadata/Items/Belts/FourBelt1"
QUIVER = "Metadata/Items/Quivers/FourQuiver1"
JEWEL = "Metadata/Items/Jewels/JewelDex"


@pytest.fixture(scope="module")
def data():
    raw = {name: json.loads((FIXTURES / "repoe" / name).read_text(encoding="utf-8")) for name in normalize_module.REPOE_FILES}
    return normalize_game_data(raw, parse_coe((FIXTURES / "coe" / "data.json").read_bytes()), version="0.5.5.10", weights_pin=WEIGHTS_PIN)


def build(data, base, *mods, quality=Quality(), rarity=Rarity.RARE):  # noqa: B008
    return Item.build(data, base, 82, rarity, mods, quality=quality)


# -- rolled values -----------------------------------------------------------------------------------------------------------------


def test_rolled_values_are_checked_against_the_stats_of_the_mod(data):
    low = build(data, RING, ExplicitMod("IncreasedLife3", values=(30,)), ExplicitMod("AddedPhysicalDamage4", values=[6, 8]))
    high = build(data, RING, ExplicitMod("IncreasedLife3", values=(39,)), ExplicitMod("AddedPhysicalDamage4", values=(6, 8)))
    untracked = build(data, RING, ExplicitMod("IncreasedLife3"), ExplicitMod("AddedPhysicalDamage4"))
    assert low.mods[0].values == (6, 8)  # mods sorted by id; a list is kept as a tuple, so the item stays hashable
    assert len({low, high, untracked}) == 3
    assert untracked.mods[1].values is None


@pytest.mark.parametrize(
    ("mod", "words"),
    [
        (ExplicitMod("IncreasedLife3", values=(40,)), "base_maximum_life rolled 40, outside its range 30..39"),
        (ExplicitMod("IncreasedLife3", values=(29,)), "rolled 29, outside its range 30..39"),
        (ExplicitMod("AddedPhysicalDamage4", values=(5, 12)), "attack_maximum_added_physical_damage rolled 12, outside its range 8..11"),
        (ExplicitMod("AddedPhysicalDamage4", values=(5,)), "has 2 stat(s), and 1 rolled value(s) were given"),
        (ExplicitMod("IncreasedLife3", values=()), "has 1 stat(s), and 0 rolled value(s)"),
    ],
)
def test_values_outside_the_stats_are_refused(data, mod, words):
    with pytest.raises(ValueRangeError) as raised:
        build(data, RING, mod)
    assert words in str(raised.value)


def test_values_must_be_integers():
    with pytest.raises(StateError, match="must be integers"):
        ExplicitMod("IncreasedLife3", values=(30.5,))
    with pytest.raises(StateError, match="must be integers"):
        ExplicitMod("IncreasedLife3", values=(True,))


# -- quality -------------------------------------------------------------------------------------------------------------------------


def test_the_quality_claims():
    assert get_rule("quality.default_max").value["max"] == 20
    stated = ("quality.default_max", "quality.raised_maximum", "quality.kept_when_maximum_drops", "quality.classes_without_quality")
    assert all(get_rule(rule).confidence is Confidence.STATED for rule in (*stated, "quality.catalyst_types"))
    assert len(get_rule("quality.catalyst_types").value["types"]) == 13


@pytest.mark.parametrize(
    ("base", "quality"),
    [
        (BOOTS, Quality(20)),
        (RING, Quality(20, "life")),
        (JEWEL, Quality(12, "attack")),
        (BELT, Quality()),
        (RING, Quality(0)),
        (RING, Quality(25)),  # plain quality on a ring (an Exceptional drop) is not refused
    ],
)
def test_quality_each_class_takes(data, base, quality):
    assert build(data, base, quality=quality).quality == quality


@pytest.mark.parametrize(
    ("base", "quality", "words"),
    [
        (BELT, Quality(5), "class Belt takes no quality, this one has 5% (quality.classes_without_quality)"),
        (QUIVER, Quality(5), "class Quiver takes no quality"),
        (BOOTS, Quality(10, "life"), "class Boots takes no catalyst quality type, this one has 'life' (quality.catalyst_types)"),
        (RING, Quality(10, "elemental"), "'elemental' is not a catalyst quality type"),
    ],
)
def test_quality_a_class_does_not_take_is_refused(data, base, quality, words):
    with pytest.raises(StateError) as raised:
        build(data, base, quality=quality)
    assert words in str(raised.value)


def test_the_negative_quality_refusal_names_its_claim():
    with pytest.raises(StateError, match=r"negative \(quality\.default_max\)"):
        Item(RING, 30, Rarity.RARE, quality=Quality(-1, "life"))


def test_the_quality_limit_of_each_base(data):
    """20 by default; 40 on a Breach Ring (its implicit, `quality.raised_maximum`); +20 for Essence of the Breach's mod. The 60 of
    both together is the data's sum (the mod's stat adds to the base's maximum), not a quoted figure."""
    assert quality_limit(data, build(data, RING)) == 20
    assert quality_limit(data, build(data, BREACH_RING)) == 40
    assert quality_limit(data, build(data, RING, ExplicitMod("EssenceBreach", crafted=True))) == 40
    assert quality_limit(data, build(data, BREACH_RING, ExplicitMod("EssenceBreach", crafted=True, values=(20,)))) == 60


def test_quality_above_the_limit_is_kept_when_the_maximum_drops(data):
    """A ring catalysed to 40% under Essence of the Breach's mod keeps 40% once the mod is gone (`quality.kept_when_maximum_drops`):
    the item is valid, its limit 20."""
    assert get_rule("quality.kept_when_maximum_drops").value["kept"] is True
    ring = build(data, RING, ExplicitMod("IncreasedLife3"), quality=Quality(40, "attack"))
    assert quality_limit(data, ring) == 20 and ring.quality.percent == 40
