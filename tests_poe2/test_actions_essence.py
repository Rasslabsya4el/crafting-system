"""A Lesser, normal or Greater essence on a magic item (#1863), on the committed excerpt `fixtures/actions/`. Its essences, with
their mods on boots (Craft of Exile's essence table): Greater Essence of Ruin (ChaosResist4), Lesser Essence of the Body
(IncreasedLife3), Greater Essence of the Infinite (Strength6, Dexterity6, Intelligence6: of which only Dexterity6 rolls on these dex boots, #1859), Greater Essence of Flames
(none on boots), Essence of Hysteria (tier Corrupted, MovementVelocity5), Perfect Essence of Ruin (tier Perfect)."""

from dataclasses import replace
from fractions import Fraction

import pytest
from test_actions_magic import BOOTS, boots, data  # noqa: F401  (pytest fixture)

from crafting_system_poe2.actions import ActionRefused, ApplyEssence
from crafting_system_poe2.actions import essence as essence_module
from crafting_system_poe2.items import ExplicitMod, Item, LimitRaise, Rarity
from crafting_system_poe2.rules import Confidence, get_rule

CURRENCY = "Metadata/Items/Currency/"
RUIN = CURRENCY + "CurrencyGreaterEssenceChaos"
BODY = CURRENCY + "CurrencyLesserEssenceLife"
INFINITE = CURRENCY + "CurrencyGreaterEssenceAttribute"
FLAMES = CURRENCY + "CurrencyGreaterEssenceFire"
HYSTERIA = CURRENCY + "CurrencyCorruptedEssenceHysteria"
PERFECT_RUIN = CURRENCY + "CurrencyPerfectEssenceChaos"


def test_greater_essence_of_ruin_makes_magic_boots_rare_with_its_crafted_mod_and_keeps_the_others(data):
    magic = boots(data, Rarity.MAGIC, "MovementVelocity5", "ItemFoundRarityIncrease2")
    (outcome,) = ApplyEssence(RUIN).outcomes(data, magic)
    assert outcome.probability == Fraction(1)
    assert outcome.item == Item.build(
        data,
        BOOTS,
        82,
        Rarity.RARE,
        [ExplicitMod("MovementVelocity5"), ExplicitMod("ItemFoundRarityIncrease2"), ExplicitMod("ChaosResist4", crafted=True)],
    )
    assert ApplyEssence(RUIN).refusal(data, magic) is None


def test_on_a_one_mod_magic_item(data):
    magic = boots(data, Rarity.MAGIC, "MovementVelocity5")
    (outcome,) = ApplyEssence(RUIN).outcomes(data, magic)
    assert outcome.item.rarity is Rarity.RARE
    assert outcome.item.mods == (ExplicitMod("ChaosResist4", crafted=True), ExplicitMod("MovementVelocity5"))


def test_a_raised_crafted_limit_takes_a_second_crafted_mod(data):
    """With an augment's +1 crafted mod (`LimitRaise.crafted`) a magic item holding a crafted mod still takes the essence's."""
    magic = Item.build(data, BOOTS, 82, Rarity.MAGIC, [ExplicitMod("MovementVelocity5", crafted=True)], raised=LimitRaise(crafted=1))
    (outcome,) = ApplyEssence(RUIN).outcomes(data, magic)
    assert sum(mod.crafted for mod in outcome.item.mods) == 2


@pytest.mark.parametrize(
    ("essence", "rarity", "mods", "words"),
    [
        (RUIN, Rarity.NORMAL, (), "needs a magic item, this one is normal (essence.lower_tiers_magic_to_rare)"),
        (RUIN, Rarity.RARE, ("MovementVelocity5",), "needs a magic item, this one is rare"),
        (HYSTERIA, Rarity.MAGIC, ("ChaosResist1",), "is of tier Corrupted"),
        (PERFECT_RUIN, Rarity.MAGIC, ("MovementVelocity5",), "is of tier Perfect"),
        (FLAMES, Rarity.MAGIC, ("MovementVelocity5",), "gives no mod on Boots"),
        (INFINITE, Rarity.MAGIC, ("Dexterity6",), "adds Dexterity6, and the item already has a mod of its group Dexterity"),
        (BODY, Rarity.MAGIC, ("IncreasedLife2",), "already has a mod of its group IncreasedLife (essence.taken_group_refused)"),
        (CURRENCY + "NoSuchEssence", Rarity.MAGIC, (), "not in the game data, not an essence"),
    ],
)
def test_refusals(data, essence, rarity, mods, words):
    item = boots(data, rarity, *mods)
    reason = ApplyEssence(essence).refusal(data, item)
    assert reason is not None and words in reason
    with pytest.raises(ActionRefused) as raised:
        ApplyEssence(essence).outcomes(data, item)
    assert str(raised.value) == reason


def test_the_infinite_on_dex_boots_gives_dexterity_only(data):
    """#1859: of Strength6, Dexterity6 and Intelligence6 only Dexterity6 rolls on Rawhide Boots (`essence.several_mods_roll_on_base`)."""
    magic = boots(data, Rarity.MAGIC, "MovementVelocity5")
    (outcome,) = ApplyEssence(INFINITE).outcomes(data, magic)
    assert outcome.probability == 1
    assert ExplicitMod("Dexterity6", crafted=True) in outcome.item.mods


def test_an_item_at_its_crafted_limit_is_refused(data):
    magic = Item.build(data, BOOTS, 82, Rarity.MAGIC, [ExplicitMod("MovementVelocity5", crafted=True)])
    reason = ApplyEssence(RUIN).refusal(data, magic)
    assert reason is not None and "mod_limits.crafted_per_item" in reason


def test_a_lesser_essence_on_magic_boots(data):
    """Lesser Essence of the Body gives IncreasedLife3 on boots, crafted; the suffix stays."""
    magic = boots(data, Rarity.MAGIC, "ItemFoundRarityIncrease2")
    (outcome,) = ApplyEssence(BODY).outcomes(data, magic)
    assert outcome.item == Item.build(
        data, BOOTS, 82, Rarity.RARE, [ExplicitMod("ItemFoundRarityIncrease2"), ExplicitMod("IncreasedLife3", crafted=True)]
    )


def test_an_item_already_holding_the_essences_own_mod_is_refused(data):
    """#1877: magic boots with ChaosResist4 (from an Augmentation) and Greater Essence of Ruin, whose mod on boots is ChaosResist4:
    a refusal with its reason, not a raised GroupConflictError (the group is taken: `essence.taken_group_refused`)."""
    magic = boots(data, Rarity.MAGIC, "ChaosResist4")
    reason = ApplyEssence(RUIN).refusal(data, magic)
    assert reason is not None and "adds ChaosResist4, and the item already has a mod of its group" in reason
    with pytest.raises(ActionRefused):
        ApplyEssence(RUIN).outcomes(data, magic)


def test_a_taken_group_is_refused_by_its_claim(data):
    """#1866 point 3: magic boots with IncreasedLife2 and a Lesser Essence of the Body (IncreasedLife3) are refused, naming the claim;
    the claim is assumed (on #1848) and says refused."""
    rule = get_rule("essence.taken_group_refused")
    assert rule.confidence is Confidence.ASSUMED and rule.value["refused"] is True
    reason = ApplyEssence(BODY).refusal(data, boots(data, Rarity.MAGIC, "IncreasedLife2"))
    assert reason == (
        "Lesser Essence of the Body adds IncreasedLife3, and the item already has a mod of its group IncreasedLife "
        "(essence.taken_group_refused)"
    )


def test_the_essence_mod_is_added_below_its_required_level(data):
    """#1866 point 2: ChaosResist4 needs level 56; on magic boots of item level 10 the Greater Essence of Ruin still adds it
    (`essence.mod_ignores_item_level`, assumed, on #1848). An Orb of Augmentation could not roll it there."""
    rule = get_rule("essence.mod_ignores_item_level")
    assert rule.confidence is Confidence.ASSUMED and rule.value["item_level_gate"] is False
    assert data.mods["ChaosResist4"].required_level == 56
    magic = boots(data, Rarity.MAGIC, "MovementVelocity1", item_level=10)
    (outcome,) = ApplyEssence(RUIN).outcomes(data, magic)
    assert ExplicitMod("ChaosResist4", crafted=True) in outcome.item.mods
    assert outcome.item.item_level == 10


def test_were_the_item_level_gate_claimed_the_essence_would_be_refused_below_it(data, monkeypatch):
    """The action reads `essence.mod_ignores_item_level` by its value: flipped to a gate, the same essence is refused there."""
    rule = get_rule("essence.mod_ignores_item_level")
    monkeypatch.setattr(essence_module, "ITEM_LEVEL", replace(rule, value={"item_level_gate": True}))
    reason = ApplyEssence(RUIN).refusal(data, boots(data, Rarity.MAGIC, "MovementVelocity1", item_level=10))
    assert reason == (
        "Greater Essence of Ruin adds ChaosResist4 of level 56, above the item level 10 (essence.mod_ignores_item_level)"
    )
    assert ApplyEssence(RUIN).refusal(data, boots(data, Rarity.MAGIC, "MovementVelocity1", item_level=56)) is None


def test_were_a_taken_group_not_refused_by_the_claim_the_item_model_still_refuses_it(data, monkeypatch):
    """#1909 point 1: flipped to not refused, `essence.taken_group_refused` lets Lesser Essence of the Body (IncreasedLife3) past the
    draw on magic boots holding IncreasedLife2, and the item model's own group rule (`Item.validate`) still refuses the rare it
    would make. So the claim alone does not change what the action does: were the game found to do otherwise, the model's group rule
    changes with the claim, as its statement says."""
    rule = get_rule("essence.taken_group_refused")
    magic = boots(data, Rarity.MAGIC, "IncreasedLife2")
    monkeypatch.setattr(essence_module, "TAKEN_GROUP", replace(rule, value={"refused": False}))
    assert essence_module.essence_draw(data, BODY, replace(magic, rarity=Rarity.RARE)).chances == (("IncreasedLife3", Fraction(1)),)
    reason = ApplyEssence(BODY).refusal(data, magic)
    assert reason == (
        "Lesser Essence of the Body would add IncreasedLife3, and the item it makes is not one: mods IncreasedLife2 and IncreasedLife3 "
        "share the mod group IncreasedLife; they exclude each other"
    )
    with pytest.raises(ActionRefused):
        ApplyEssence(BODY).outcomes(data, magic)
