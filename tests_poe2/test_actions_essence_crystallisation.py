"""A Perfect or Corrupted essence with a Crystallisation omen (#1934, `ReplaceWithEssence.omen`), on the essences excerpt of #1859
(`fixtures/essences/`, as `test_actions_essence_replace.py`): Rawhide Boots, Essence of Hysteria (MovementVelocity5, a prefix) and
Essence of the Abyss (the mark as EssenceAbyssPrefix or EssenceAbyssSuffix, a half each).

Every probability below is counted by hand from `omen.crystallisation_with_essence`: the mod is drawn as
`essence.replace_mod_drawn_first` says, among the mods whose side has room once a mod of the omen's side has left (the omen's side,
or a side with a free slot); then one removable mod of the omen's side leaves, with equal chance, whatever the drawn mod's side.
Sinistral removes a prefix (`omen.sinistral_crystallisation`), Dextral a suffix (`omen.dextral_crystallisation`).
"""

from fractions import Fraction

import pytest
from test_actions_essence_replace import PREFIXES, SUFFIXES, shapes
from test_actions_essence_several import ABYSS, DEX_BOOTS, HYSTERIA, data, item  # noqa: F401 (data: the fixture)

from crafting_system_poe2.actions import ActionRefused, ReplaceWithEssence
from crafting_system_poe2.actions import essence as essence_module
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side
from crafting_system_poe2.rules import Confidence, get_rule

SINISTRAL, DEXTRAL = "Omen of Sinistral Crystallisation", "Omen of Dextral Crystallisation"


def test_the_claims_the_action_reads():
    for rule, side, name in (("omen.sinistral_crystallisation", "prefix", SINISTRAL), ("omen.dextral_crystallisation", "suffix", DEXTRAL)):
        claim = get_rule(rule)
        assert claim.confidence is Confidence.STATED and claim.value["effect"]["removes_side"] == side
        assert essence_module.CRYSTALLISATION[Side(side)].value["item"] == name
    used = get_rule("omen.crystallisation_with_essence")
    assert used.confidence is Confidence.ASSUMED
    assert dict(used.value) == {
        "removal_side": "omens_side",
        "mod_draw": "fits_after_removal",
        "omen_side_without_removable": "refused",
        "both_omens": "refused",
    }


def test_names():
    assert ReplaceWithEssence(ABYSS, Side.PREFIX).name == f"CurrencyCorruptedEssenceAbyss with {SINISTRAL}"
    assert ReplaceWithEssence(ABYSS, Side.SUFFIX).omen_name == DEXTRAL
    assert ReplaceWithEssence(ABYSS).omen_name is None and ReplaceWithEssence(ABYSS).name == "CurrencyCorruptedEssenceAbyss"


def test_abyss_with_sinistral_on_three_prefixes_and_two_suffixes_removes_a_prefix_whatever_the_form(data):
    """Both forms have room (the prefix one after the omen's removal, the suffix one in a free slot): a half each. A prefix leaves
    either way, one of 3: 1/6 for each pair. Without the omen the suffix form would remove one of all 5 mods (1/10 each)."""
    rare = item(data, DEX_BOOTS, Rarity.RARE, *PREFIXES, *SUFFIXES)
    found = shapes(rare, ReplaceWithEssence(ABYSS, Side.PREFIX).outcomes(data, rare))
    sixth = Fraction(1, 6)
    assert found == {(mod, form): sixth for mod in PREFIXES for form in ("EssenceAbyssPrefix", "EssenceAbyssSuffix")}


def test_abyss_with_dextral_on_three_prefixes_and_two_suffixes_draws_only_the_suffix_form(data):
    """The prefixes are full and the omen makes room only among the suffixes: the prefix form is not drawn (Craft of Exile fails it
    with nothing spent), the suffix form is drawn every time and one of the 2 suffixes leaves, a half each."""
    rare = item(data, DEX_BOOTS, Rarity.RARE, *PREFIXES, *SUFFIXES)
    found = shapes(rare, ReplaceWithEssence(ABYSS, Side.SUFFIX).outcomes(data, rare))
    assert found == {(mod, "EssenceAbyssSuffix"): Fraction(1, 2) for mod in SUFFIXES}


def test_abyss_with_either_omen_on_a_full_item(data):
    """Both sides full: only the omen's side has room after the removal, so the mark comes on the omen's side; one of its 3 mods
    leaves, 1/3 each."""
    rare = item(data, DEX_BOOTS, Rarity.RARE, *PREFIXES, *SUFFIXES, "Dexterity6")
    third = Fraction(1, 3)
    assert shapes(rare, ReplaceWithEssence(ABYSS, Side.PREFIX).outcomes(data, rare)) == {
        (mod, "EssenceAbyssPrefix"): third for mod in PREFIXES
    }
    assert shapes(rare, ReplaceWithEssence(ABYSS, Side.SUFFIX).outcomes(data, rare)) == {
        (mod, "EssenceAbyssSuffix"): third for mod in (*SUFFIXES, "Dexterity6")
    }


def test_hysteria_with_dextral_adds_its_prefix_and_removes_a_suffix(data):
    """Hysteria's mod is a prefix with a free prefix slot; the omen removes one of the 3 suffixes, 1/3 each, and the item ends with
    3 prefixes and 2 suffixes. Without the omen one of all 5 mods would leave (1/5 each)."""
    suffixes = (*SUFFIXES, "Dexterity6")
    rare = item(data, DEX_BOOTS, Rarity.RARE, "IncreasedLife3", "LocalIncreasedEvasionRatingPercent5", *suffixes)
    third = Fraction(1, 3)
    assert shapes(rare, ReplaceWithEssence(HYSTERIA, Side.SUFFIX).outcomes(data, rare)) == {
        (mod, "MovementVelocity5"): third for mod in suffixes
    }
    assert shapes(rare, ReplaceWithEssence(HYSTERIA).outcomes(data, rare)) == {
        (mod, "MovementVelocity5"): Fraction(1, 5) for mod in ("IncreasedLife3", "LocalIncreasedEvasionRatingPercent5", *suffixes)
    }


def test_a_fractured_mod_of_the_omens_side_stays(data):
    """Sinistral on fractured MovementVelocity5, IncreasedLife3, LocalIncreasedEvasionRatingPercent5 and 2 suffixes: the removal
    is over the 2 other prefixes, and both forms have room: 1/4 each pair."""
    rare = item(data, DEX_BOOTS, Rarity.RARE, ExplicitMod("MovementVelocity5", fractured=True), *PREFIXES[1:], *SUFFIXES)
    found = shapes(rare, ReplaceWithEssence(ABYSS, Side.PREFIX).outcomes(data, rare))
    assert found == {(mod, form): Fraction(1, 4) for mod in PREFIXES[1:] for form in ("EssenceAbyssPrefix", "EssenceAbyssSuffix")}


def test_an_unrevealed_desecrated_slot_of_the_omens_side_counts_as_one(data):
    rare = Item.build(
        data, DEX_BOOTS, 82, Rarity.RARE, [ExplicitMod("IncreasedLife3"), ExplicitMod("ChaosResist4")], unrevealed=(Side.SUFFIX,)
    )
    half = Fraction(1, 2)
    assert shapes(rare, ReplaceWithEssence(HYSTERIA, Side.SUFFIX).outcomes(data, rare)) == {
        ("ChaosResist4", "MovementVelocity5"): half,
        ("suffix", "MovementVelocity5"): half,
    }


@pytest.mark.parametrize("prefix", [(), (ExplicitMod("IncreasedLife3", fractured=True),)])
def test_with_no_removable_mod_on_the_omens_side_it_is_refused(data, prefix):
    rare = item(data, DEX_BOOTS, Rarity.RARE, *prefix, *SUFFIXES)
    reason = (
        f"Essence of Hysteria with {SINISTRAL} removes a prefix, and the item has no prefix it can remove "
        "(omen.crystallisation_with_essence, omen.sinistral_crystallisation)"
    )
    assert ReplaceWithEssence(HYSTERIA, Side.PREFIX).refusal(data, rare) == reason
    with pytest.raises(ActionRefused, match="no prefix it can remove"):
        ReplaceWithEssence(HYSTERIA, Side.PREFIX).outcomes(data, rare)


def test_with_its_side_full_and_the_omen_on_the_other_it_is_refused(data, monkeypatch):
    """Hysteria's prefix with the prefix side full and Dextral: the removal makes room only among the suffixes. The excerpt has too
    few prefixes for Hysteria to fill the side, so its capacity is cut here as in `test_actions_essence_replace.py`."""
    rare = item(data, DEX_BOOTS, Rarity.RARE, "IncreasedLife3", "ChaosResist4")
    monkeypatch.setattr(Item, "free", lambda self, data, side: (0 if side is Side.PREFIX else 2))
    assert ReplaceWithEssence(HYSTERIA, Side.SUFFIX).refusal(data, rare) == (
        f"Essence of Hysteria adds a prefix, and the item's prefix slots are full, and {DEXTRAL} makes room only among the "
        "suffixes (omen.crystallisation_with_essence, omen.dextral_crystallisation)"
    )


def test_the_essences_other_refusals_stand_with_the_omen(data):
    crafted = item(data, DEX_BOOTS, Rarity.RARE, "IncreasedLife3", ExplicitMod("Strength6", crafted=True))
    assert "its limit" in ReplaceWithEssence(HYSTERIA, Side.PREFIX).refusal(data, crafted)
    taken = item(data, DEX_BOOTS, Rarity.RARE, "MovementVelocity5", "ChaosResist4")
    assert "already has a mod of its group" in ReplaceWithEssence(HYSTERIA, Side.PREFIX).refusal(data, taken)
    corrupted = item(data, DEX_BOOTS, Rarity.RARE, "IncreasedLife3", corrupted=True)
    assert ReplaceWithEssence(HYSTERIA, Side.PREFIX).refusal(data, corrupted) == (
        f"CurrencyCorruptedEssenceHysteria with {SINISTRAL} cannot be used on a corrupted item (item_mark.corrupted_ends_crafting)"
    )
