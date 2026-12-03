"""The essence table of Craft of Exile's pinned file on the committed excerpt (#1855). The excerpt (cut from the pinned 0.5.5.5
file) keeps four entries and, of their item-class lists, only the boots one (code 23): Essence of Hysteria (one mod on boots),
Essence of the Abyss (two: its prefix and its suffix form), Lesser Essence of Flames (none on boots) and Mystic Alloy."""

import json
from pathlib import Path

import pytest

from crafting_system_poe2.data.errors import RawFormatError
from crafting_system_poe2.data.essences import normalize_essences
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.normalize import REPOE_FILES, normalize_base_items, normalize_mods
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import parse_coe

FIXTURES = Path(__file__).parent / "fixtures" / "data"
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
CURRENCY = "Metadata/Items/Currency/"
HYSTERIA = CURRENCY + "CurrencyCorruptedEssenceHysteria"
ABYSS = CURRENCY + "CurrencyCorruptedEssenceAbyss"
FLAMES = CURRENCY + "CurrencyLesserEssenceFire"
MYSTIC = CURRENCY + "CurrencyVerisiumAlloy8"
BOOTS = "Metadata/Items/Armours/Boots/FourBootsDex1"
SWORD = "Metadata/Items/Weapons/OneHandWeapons/OneHandSwords/FourOneHandSword1Endgame"


def raw_files() -> dict:
    return {name: json.loads((FIXTURES / "repoe" / name).read_text(encoding="utf-8")) for name in REPOE_FILES}


def raw_coe():
    return parse_coe((FIXTURES / "coe" / "data.json").read_bytes())


def fixture_data():
    return normalize_game_data(raw_files(), raw_coe(), version="0.5.5.10", weights_pin=WEIGHTS_PIN)


def normalize(coe):
    raw = raw_files()
    return normalize_essences(
        coe,
        normalize_mods(raw["mods.json"]),
        normalize_base_items(raw["base_items.json"]),
        known_mod_ids=frozenset(raw["mods.json"]),
    )


def test_an_essence_gives_its_mod_per_item_class():
    data = fixture_data()
    hysteria = data.essences[HYSTERIA]
    assert (hysteria.name, hysteria.tier, hysteria.is_alloy) == ("Essence of Hysteria", "Corrupted", False)
    assert dict(hysteria.mods) == {"Boots": ("MovementVelocity5",)}
    assert data.essence_mods(HYSTERIA, BOOTS) == ("MovementVelocity5",)
    assert data.essence_mods(ABYSS, BOOTS) == ("EssenceAbyssPrefix", "EssenceAbyssSuffix")  # alternatives, in file order


def test_a_class_the_essence_does_not_apply_to_gives_none():
    data = fixture_data()
    assert data.essence_mods(HYSTERIA, SWORD) == ()
    assert data.essence_mods(FLAMES, BOOTS) == ()
    assert data.essences[FLAMES].tier == "Lesser"


def test_alloys_are_loaded_apart_from_essences():
    data = fixture_data()
    assert set(data.essences) == {HYSTERIA, ABYSS, FLAMES}
    assert set(data.alloys) == {MYSTIC}
    mystic = data.alloys[MYSTIC]
    assert (mystic.name, mystic.tier, mystic.is_alloy) == ("Mystic Alloy", "Alloy", True)
    assert data.essence_mods(MYSTIC, BOOTS) == ("AlloySpiritOnBoots1",)
    with pytest.raises(KeyError):
        data.essence_mods(CURRENCY + "NoSuchEssence", BOOTS)


def test_an_essence_mod_unknown_to_repoe_is_refused_by_name():
    coe = raw_coe()
    coe["mods"]["entries"].append({"id": 777777, "key": "NotARepoeMod"})
    coe["essences"]["byessences"]["48"]["23"].append(777777)
    with pytest.raises(RawFormatError, match=r"Essence of Hysteria.*\('NotARepoeMod'\) is unknown to the repoe-fork export"):
        normalize(coe)


def test_an_essence_mod_the_model_drops_is_refused_by_name():
    coe = raw_coe()
    coe["essences"]["byessences"]["48"]["23"] = [5228]  # the strongbox mod: in the export, not kept
    with pytest.raises(RawFormatError, match="'StrongboxChestItemQuantity1' is in the repoe-fork export but not kept"):
        normalize(coe)


@pytest.mark.parametrize(
    "spoil, message",
    [
        (lambda c: c["essences"]["entries"][0].update(type=9), "is not one of the 6 tiers"),
        (lambda c: c["essences"]["types"].append({"id": "Mythic"}), "unknown tiers \\['Mythic'\\]"),
        (lambda c: c["essences"]["entries"][0].update(item=999), "is not a repoe-fork base"),
        (lambda c: c["essences"]["entries"][1].update(item=c["essences"]["entries"][0]["item"]), "already another essence"),
        (lambda c: c["essences"]["byessences"]["48"].update({"77": [449]}), "names no item class"),
        (lambda c: c["essences"]["byessences"]["48"].update({"23": "449"}), "a list of mod ids"),
    ],
)
def test_other_refusals(spoil, message):
    coe = raw_coe()
    spoil(coe)
    with pytest.raises(RawFormatError, match=message):
        normalize(coe)
