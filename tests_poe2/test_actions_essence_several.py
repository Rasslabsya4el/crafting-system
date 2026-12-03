"""Which mod an essence gives when its table lists several (#1859), on the committed excerpt `fixtures/essences/` (made by its
`make_excerpt.py`: Rawhide Boots (dex), Rough Greaves (str), Iron Ring; repoe-fork 0.5.5.10, Craft of Exile 0.5.5.5).

The excerpt's lists, from Craft of Exile's essence table:
- Greater Essence of Enhancement on boots: the six local defence mods LocalIncreased...5; on Rawhide Boots only the evasion one rolls
  (spawn tag dex_armour), on Rough Greaves only the armour one (str_armour);
- Greater Essence of the Infinite on boots and rings: Strength6, Dexterity6, Intelligence6; all three roll on Iron Ring;
- Essence of the Abyss (tier Corrupted): EssenceAbyssPrefix, EssenceAbyssSuffix, no spawn tag on any base;
- Essence of the Breach (tier Corrupted): EssenceBreach on rings only; Essence of Hysteria (tier Corrupted): one mod per class.
"""

import json
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from crafting_system_poe2.actions import ApplyEssence, essence_draw
from crafting_system_poe2.actions import essence as essence_module
from crafting_system_poe2.data import normalize as normalize_module
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import parse_coe
from crafting_system_poe2.items import ExplicitMod, Item, ItemError, Rarity, Side
from crafting_system_poe2.rules import Confidence, get_rule

FIXTURES = Path(__file__).parent / "fixtures" / "essences"
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
DEX_BOOTS = "Metadata/Items/Armours/Boots/FourBootsDex1"
STR_BOOTS = "Metadata/Items/Armours/Boots/FourBootsStr1"
RING = "Metadata/Items/Rings/FourRing1"
CURRENCY = "Metadata/Items/Currency/"
ENHANCEMENT = CURRENCY + "CurrencyGreaterEssenceDefences"
INFINITE = CURRENCY + "CurrencyGreaterEssenceAttribute"
ABYSS = CURRENCY + "CurrencyCorruptedEssenceAbyss"
BREACH = CURRENCY + "CurrencyCorruptedEssenceBreach"
HYSTERIA = CURRENCY + "CurrencyCorruptedEssenceHysteria"
DESECRATED = "AbyssModArmourJewelleryUlamanSuffixLightningChaosResistance"


@pytest.fixture(scope="module")
def data():
    raw = {name: json.loads((FIXTURES / "repoe" / name).read_text(encoding="utf-8")) for name in normalize_module.REPOE_FILES}
    return normalize_game_data(raw, parse_coe((FIXTURES / "coe" / "data.json").read_bytes()), version="0.5.5.10", weights_pin=WEIGHTS_PIN)


def item(data, base, rarity, *mods, **states):
    return Item.build(data, base, 82, rarity, [m if isinstance(m, ExplicitMod) else ExplicitMod(m) for m in mods], **states)


def given(outcomes, before):
    """The crafted mod each outcome adds, to its probability; the probabilities sum to exactly 1."""
    assert sum(outcome.probability for outcome in outcomes) == 1
    found = {}
    for outcome in outcomes:
        (new,) = set(outcome.item.mods) - set(before.mods)
        assert new.crafted and outcome.item.rarity is Rarity.RARE
        found[new.mod_id] = outcome.probability
    return found


def test_the_claims_and_their_confidence():
    assumed = (
        "essence.several_mods_roll_on_base",
        "essence.several_mods_drawn_uniformly",
        "essence.abyss_side_equal",
        "essence.corrupted_tier_does_not_corrupt",
    )
    assert all(get_rule(rule).confidence is Confidence.ASSUMED for rule in assumed)
    assert get_rule("essence.abyss_mark_excludes_desecrated").confidence is Confidence.STATED
    assert get_rule("essence.corrupted_tier_does_not_corrupt").value["corrupts_item"] is False


@pytest.mark.parametrize(
    ("base", "mod"),
    [(DEX_BOOTS, "LocalIncreasedEvasionRatingPercent5"), (STR_BOOTS, "LocalIncreasedPhysicalDamageReductionRatingPercent5")],
)
def test_enhancement_gives_the_defence_mod_of_the_base(data, base, mod):
    """Six listed, one rolls on each base (`essence.several_mods_roll_on_base`): one outcome of probability 1."""
    assert len(data.essence_mods(ENHANCEMENT, base)) == 6
    magic = item(data, base, Rarity.MAGIC, "MovementVelocity5")
    assert given(ApplyEssence(ENHANCEMENT).outcomes(data, magic), magic) == {mod: 1}


def test_infinite_on_str_boots_gives_strength_only(data):
    magic = item(data, STR_BOOTS, Rarity.MAGIC, "MovementVelocity5")
    assert given(ApplyEssence(INFINITE).outcomes(data, magic), magic) == {"Strength6": 1}


def test_infinite_on_a_ring_draws_one_of_three_attributes(data):
    """All three roll on Iron Ring: a third each (`essence.several_mods_drawn_uniformly`)."""
    magic = item(data, RING, Rarity.MAGIC, "IncreasedLife3")
    third = Fraction(1, 3)
    assert given(ApplyEssence(INFINITE).outcomes(data, magic), magic) == {"Strength6": third, "Dexterity6": third, "Intelligence6": third}


def test_a_taken_attribute_leaves_the_draw_and_the_essence_is_not_refused(data):
    magic = item(data, RING, Rarity.MAGIC, "Strength6")
    assert ApplyEssence(INFINITE).refusal(data, magic) is None
    half = Fraction(1, 2)
    assert given(ApplyEssence(INFINITE).outcomes(data, magic), magic) == {"Dexterity6": half, "Intelligence6": half}


def test_every_listed_mod_taken_refuses_naming_both_claims(data):
    rare = item(data, RING, Rarity.RARE, "Strength6", "Dexterity6", "Intelligence6")
    draw = essence_draw(data, INFINITE, rare)
    assert draw.chances == ()
    assert draw.refusal == (
        "Greater Essence of the Infinite may add Strength6, Dexterity6, Intelligence6, and the item already has a mod of the group "
        "of each (essence.several_mods_drawn_uniformly, essence.taken_group_refused)"
    )


def test_were_untagged_mods_not_kept_the_abyss_mark_would_be_refused(data, monkeypatch):
    """The draw reads `essence.several_mods_roll_on_base` by its value: with untagged mods not kept, the Abyss mark (no spawn tag)
    is no longer given."""
    rule = get_rule("essence.several_mods_roll_on_base")
    monkeypatch.setattr(essence_module, "ROLLS_ON_BASE", replace(rule, value={"only_when_several": True, "keep_untagged": False}))
    rare = item(data, DEX_BOOTS, Rarity.RARE, "MovementVelocity5")
    assert "rolls on Rawhide Boots (essence.several_mods_roll_on_base)" in essence_draw(data, ABYSS, rare).refusal


def test_abyss_adds_its_mark_as_a_prefix_or_a_suffix_with_equal_chance(data):
    """Both forms have no spawn tag, so both stay (`essence.several_mods_roll_on_base`), a half each (`essence.abyss_side_equal`)."""
    rare = item(data, DEX_BOOTS, Rarity.RARE, "MovementVelocity5", "ChaosResist4")
    half = Fraction(1, 2)
    assert essence_draw(data, ABYSS, rare).chances == (("EssenceAbyssPrefix", half), ("EssenceAbyssSuffix", half))


def test_abyss_on_a_full_prefix_side_adds_the_suffix_form(data):
    rare = item(data, DEX_BOOTS, Rarity.RARE, "MovementVelocity5", "IncreasedLife3", "LocalIncreasedEvasionRatingPercent5")
    assert rare.free(data, Side.PREFIX) == 0
    assert essence_draw(data, ABYSS, rare).chances == (("EssenceAbyssSuffix", Fraction(1)),)


def test_abyss_with_both_sides_full_is_refused(data):
    full = item(data, DEX_BOOTS, Rarity.RARE, "MovementVelocity5", "IncreasedLife3", "LocalIncreasedEvasionRatingPercent5",
                "ChaosResist4", "ItemFoundRarityIncrease2", "Dexterity6")
    assert essence_draw(data, ABYSS, full).refusal == (
        "Essence of the Abyss adds a prefix or suffix, and the item's prefix and suffix slots are full"
    )


@pytest.mark.parametrize("states", [{"mods": (ExplicitMod(DESECRATED, desecrated=True),)}, {"unrevealed": (Side.SUFFIX,)}])
def test_abyss_on_an_item_with_a_desecrated_mod_is_refused(data, states):
    rare = Item.build(data, DEX_BOOTS, 82, Rarity.RARE, states.get("mods", ()), unrevealed=states.get("unrevealed", ()))
    assert essence_draw(data, ABYSS, rare).refusal == (
        "Essence of the Abyss adds Mark of the Abyssal Lord, and the item has a desecrated mod (essence.abyss_mark_excludes_desecrated)"
    )


@pytest.mark.parametrize("desecrated", [{"mods": (ExplicitMod(DESECRATED, desecrated=True),)}, {"unrevealed": (Side.SUFFIX,)}])
def test_the_item_model_never_holds_the_mark_with_a_desecrated_mod(data, desecrated):
    mods = (ExplicitMod("EssenceAbyssPrefix", crafted=True), *desecrated.get("mods", ()))
    with pytest.raises(ItemError, match=r"essence\.abyss_mark_excludes_desecrated"):
        Item.build(data, DEX_BOOTS, 82, Rarity.RARE, mods, unrevealed=desecrated.get("unrevealed", ()))
    Item.build(data, DEX_BOOTS, 82, Rarity.RARE, (ExplicitMod("EssenceAbyssPrefix", crafted=True),))  # alone it is an item


def test_breach_gives_its_quality_mod_on_rings_only(data):
    rare_ring = item(data, RING, Rarity.RARE, "IncreasedLife3")
    assert essence_draw(data, BREACH, rare_ring).chances == (("EssenceBreach", Fraction(1)),)
    assert essence_draw(data, BREACH, item(data, DEX_BOOTS, Rarity.RARE, "MovementVelocity5")).refusal == (
        "Essence of the Breach gives no mod on Boots"
    )


@pytest.mark.parametrize("essence", [ABYSS, BREACH, HYSTERIA])
def test_the_corrupted_tier_is_not_applied_to_a_magic_item_and_does_not_corrupt(data, essence):
    """Abyss and Breach are of tier Corrupted like Hysteria: each replaces a mod on a rare (another action) and none corrupts the
    item (`essence.corrupted_tier_does_not_corrupt`); the refusal says both."""
    reason = ApplyEssence(essence).refusal(data, item(data, RING, Rarity.MAGIC, "IncreasedLife3"))
    assert "is of tier Corrupted" in reason
    assert reason.endswith("and does not corrupt it (essence.corrupted_tier_does_not_corrupt)")


@pytest.mark.parametrize("essence", [ABYSS, BREACH, HYSTERIA, INFINITE])
def test_no_essence_is_used_on_a_corrupted_item(data, essence):
    """Abyss and Breach are refused on a corrupted item like every essence (`item_mark.corrupted_ends_crafting`), whatever their tier."""
    corrupted = item(data, RING, Rarity.MAGIC, "IncreasedLife3", corrupted=True)
    assert ApplyEssence(essence).refusal(data, corrupted) == (
        f"{essence.rsplit('/', 1)[-1]} cannot be used on a corrupted item (item_mark.corrupted_ends_crafting)"
    )


def test_with_the_item_level_gate_a_draw_keeps_the_mods_the_item_level_reaches(data, monkeypatch):
    """`essence.mod_ignores_item_level` flipped to a gate: a mod above the item level leaves the draw; none left is a refusal naming
    each. The excerpt's attribute mods are all of level 55 (EssenceAbyss* of level 1), so the ring at 54 is refused and at 55 not."""
    rule = get_rule("essence.mod_ignores_item_level")
    monkeypatch.setattr(essence_module, "ITEM_LEVEL", replace(rule, value={"item_level_gate": True}))
    low = Item.build(data, RING, 54, Rarity.MAGIC, [ExplicitMod("IncreasedLife3")])
    assert ApplyEssence(INFINITE).refusal(data, low) == (
        "Greater Essence of the Infinite adds Strength6 of level 55, Dexterity6 of level 55, Intelligence6 of level 55, above the "
        "item level 54 (essence.mod_ignores_item_level)"
    )
    assert len(ApplyEssence(INFINITE).outcomes(data, replace(low, item_level=55))) == 3


def test_an_unknown_essence_is_a_key_error_of_the_draw(data):
    with pytest.raises(KeyError, match="no essence or alloy"):
        essence_draw(data, CURRENCY + "NoSuchEssence", item(data, RING, Rarity.RARE))
