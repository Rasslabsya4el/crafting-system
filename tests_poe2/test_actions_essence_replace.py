"""A Perfect or Corrupted essence on a rare (#1920, `actions.ReplaceWithEssence`), on the essences excerpt of #1859
(`fixtures/essences/`: Rawhide Boots, Iron Ring; Essence of the Abyss, of the Breach and of Hysteria, all three of tier Corrupted).

On Rawhide Boots Essence of Hysteria gives MovementVelocity5 (a prefix), Essence of the Abyss Mark of the Abyssal Lord as
EssenceAbyssPrefix or EssenceAbyssSuffix; the excerpt's other prefixes are IncreasedLife3 and the six DefencesPercent mods (one of
them, LocalIncreasedEvasionRatingPercent5, rolls on the base), its suffixes ChaosResist4, ItemFoundRarityIncrease2 and the
attributes. Every probability below is counted by hand from `essence.replace_mod_drawn_first` (the mod first, a half each for the
mark's two forms; then one removable mod of the mod's side when that side is full, else one of all) and `essence.removal_uniform`.
"""

from fractions import Fraction

import pytest
from test_actions_essence_several import ABYSS, BREACH, DEX_BOOTS, DESECRATED, HYSTERIA, INFINITE, RING, data, item  # noqa: F401

from crafting_system_poe2.actions import ActionRefused, ApplyEssence, ReplaceWithEssence
from crafting_system_poe2.actions import essence as essence_module
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side
from crafting_system_poe2.rules import Confidence, get_rule

PREFIXES = ("MovementVelocity5", "IncreasedLife3", "LocalIncreasedEvasionRatingPercent5")
SUFFIXES = ("ChaosResist4", "ItemFoundRarityIncrease2")


def made(outcomes):
    """Each outcome as (the mod removed or the unrevealed side, the crafted mod added) -> probability, checking the shape: one
    removed, one crafted mod added, rare, not corrupted, probabilities summing to exactly 1."""
    assert sum(outcome.probability for outcome in outcomes) == 1
    return {key: probability for key, probability in outcomes}


def shapes(before, outcomes):
    found = {}
    assert sum(outcome.probability for outcome in outcomes) == 1
    for outcome in outcomes:
        after = outcome.item
        assert after.rarity is Rarity.RARE and not after.corrupted
        (added,) = [mod for mod in after.mods if mod not in before.mods]
        assert added.crafted
        removed = [mod.mod_id for mod in before.mods if mod not in after.mods]
        removed += [side.value for side in set(before.unrevealed) if before.unrevealed.count(side) > after.unrevealed.count(side)]
        (gone,) = removed
        found[(gone, added.mod_id)] = found.get((gone, added.mod_id), 0) + outcome.probability
    return found


def test_the_claims_and_the_order_the_action_implements():
    order = get_rule("essence.replace_mod_drawn_first")
    assert order.confidence is Confidence.ASSUMED and order.value["order"] == essence_module.MOD_FIRST
    for rule in ("essence.removal_uniform", "essence.on_item_with_crafted_mod", "essence.abyss_side_equal"):
        assert get_rule(rule).confidence is Confidence.ASSUMED
    replace = get_rule("essence.perfect_and_corrupted_replace").value
    assert (replace["applies_to"], replace["removes"], replace["adds"]) == ("rare", 1, 1)
    assert set(replace["tiers"]) == {"perfect", "corrupted"}


def test_abyss_on_three_prefixes_and_two_suffixes_gives_the_prefix_mark_half_the_time(data):
    """The mark's form is drawn first, a half each. The prefix form finds the prefixes full, so one of the 3 prefixes leaves (1/6
    each); the suffix form has room, so one of all 5 mods leaves (1/10 each). A removal drawn first would give the prefix mark
    3/5 * 1/2 = 3/10 only (`essence.replace_mod_drawn_first` says why it is not taken)."""
    rare = item(data, DEX_BOOTS, Rarity.RARE, *PREFIXES, *SUFFIXES)
    found = shapes(rare, ReplaceWithEssence(ABYSS).outcomes(data, rare))
    assert sum(p for (_, added), p in found.items() if added == "EssenceAbyssPrefix") == Fraction(1, 2)
    assert {gone: p for (gone, added), p in found.items() if added == "EssenceAbyssPrefix"} == {mod: Fraction(1, 6) for mod in PREFIXES}
    assert {gone: p for (gone, added), p in found.items() if added == "EssenceAbyssSuffix"} == {
        mod: Fraction(1, 10) for mod in (*PREFIXES, *SUFFIXES)
    }


def test_abyss_on_a_full_item_removes_from_the_side_of_the_drawn_form(data):
    rare = item(data, DEX_BOOTS, Rarity.RARE, *PREFIXES, *SUFFIXES, "Dexterity6")
    found = shapes(rare, ReplaceWithEssence(ABYSS).outcomes(data, rare))
    sixth = Fraction(1, 6)
    assert found == {
        **{(mod, "EssenceAbyssPrefix"): sixth for mod in PREFIXES},
        **{(mod, "EssenceAbyssSuffix"): sixth for mod in (*SUFFIXES, "Dexterity6")},
    }


def test_a_fractured_mod_never_leaves_and_a_side_full_of_them_is_not_drawn(data):
    """Prefixes full, one of them fractured: the prefix form removes one of the other two (1/4 each)."""
    rare = item(data, DEX_BOOTS, Rarity.RARE, ExplicitMod("MovementVelocity5", fractured=True), *PREFIXES[1:], *SUFFIXES)
    found = shapes(rare, ReplaceWithEssence(ABYSS).outcomes(data, rare))
    assert {gone: p for (gone, added), p in found.items() if added == "EssenceAbyssPrefix"} == {mod: Fraction(1, 4) for mod in PREFIXES[1:]}
    assert ("MovementVelocity5", "EssenceAbyssSuffix") not in found
    assert {gone: p for (gone, added), p in found.items() if added == "EssenceAbyssSuffix"} == {
        mod: Fraction(1, 8) for mod in (*PREFIXES[1:], *SUFFIXES)
    }


def test_with_its_side_full_of_mods_it_cannot_remove_the_essence_is_refused(data, monkeypatch):
    """Hysteria's mod is a prefix; with the prefix side full of fractured mods no removal makes room. The item model allows one
    fractured mod, so the side's capacity is cut to that one prefix here."""
    rare = item(data, DEX_BOOTS, Rarity.RARE, ExplicitMod("IncreasedLife3", fractured=True), "ChaosResist4")
    monkeypatch.setattr(Item, "free", lambda self, data, side: (0 if side is Side.PREFIX else 2))
    assert ReplaceWithEssence(HYSTERIA).refusal(data, rare) == (
        "Essence of Hysteria adds a prefix, and the item's prefix slots are full of mods it cannot remove "
        "(essence.replace_mod_drawn_first)"
    )


def test_hysteria_with_room_on_its_side_removes_any_mod(data):
    rare = item(data, DEX_BOOTS, Rarity.RARE, "IncreasedLife3", "ChaosResist4", "ItemFoundRarityIncrease2")
    third = Fraction(1, 3)
    assert shapes(rare, ReplaceWithEssence(HYSTERIA).outcomes(data, rare)) == {
        (mod, "MovementVelocity5"): third for mod in ("IncreasedLife3", "ChaosResist4", "ItemFoundRarityIncrease2")
    }


def test_the_group_the_item_holds_is_read_before_the_removal(data):
    """MovementVelocity5 on the item: Hysteria is refused even though the removal might have taken it (the draw comes first)."""
    rare = item(data, DEX_BOOTS, Rarity.RARE, "MovementVelocity5", "ChaosResist4")
    assert ReplaceWithEssence(HYSTERIA).refusal(data, rare) == (
        "Essence of Hysteria adds MovementVelocity5, and the item already has a mod of its group MovementVelocity "
        "(essence.taken_group_refused)"
    )


def test_a_desecrated_mod_may_leave_and_an_unrevealed_slot_counts_as_one(data):
    revealed = Item.build(
        data, DEX_BOOTS, 82, Rarity.RARE, [ExplicitMod("IncreasedLife3"), ExplicitMod(DESECRATED, desecrated=True)]
    )
    half = Fraction(1, 2)
    assert shapes(revealed, ReplaceWithEssence(HYSTERIA).outcomes(data, revealed)) == {
        ("IncreasedLife3", "MovementVelocity5"): half,
        (DESECRATED, "MovementVelocity5"): half,
    }
    unrevealed = Item.build(data, DEX_BOOTS, 82, Rarity.RARE, [ExplicitMod("IncreasedLife3")], unrevealed=(Side.SUFFIX,))
    assert shapes(unrevealed, ReplaceWithEssence(HYSTERIA).outcomes(data, unrevealed)) == {
        ("IncreasedLife3", "MovementVelocity5"): half,
        ("suffix", "MovementVelocity5"): half,
    }
    assert ReplaceWithEssence(ABYSS).refusal(data, unrevealed) == (
        "Essence of the Abyss adds Mark of the Abyssal Lord, and the item has a desecrated mod (essence.abyss_mark_excludes_desecrated)"
    )


def test_an_item_with_a_crafted_mod_is_refused(data):
    rare = item(data, DEX_BOOTS, Rarity.RARE, "IncreasedLife3", ExplicitMod("Strength6", crafted=True))
    assert ReplaceWithEssence(HYSTERIA).refusal(data, rare) == (
        "the item already has 1 crafted mod(s), its limit, and Essence of Hysteria is not used on it "
        "(essence.on_item_with_crafted_mod, mod_limits.crafted_per_item)"
    )


def test_an_item_with_nothing_removable_is_refused(data):
    rare = item(data, DEX_BOOTS, Rarity.RARE, ExplicitMod("IncreasedLife3", fractured=True))
    assert ReplaceWithEssence(HYSTERIA).refusal(data, rare) == (
        "the item has no mod Essence of Hysteria can remove: fractured mods stay (essence.removal_uniform, fracturing_orb.locks_mod)"
    )


@pytest.mark.parametrize(
    ("essence", "base", "rarity", "reason"),
    [
        (HYSTERIA, DEX_BOOTS, Rarity.MAGIC, "Essence of Hysteria needs a rare item, this one is magic (essence.perfect_and_corrupted_replace)"),
        (
            INFINITE,
            DEX_BOOTS,
            Rarity.RARE,
            "Greater Essence of the Infinite is of tier Greater: only a corrupted or perfect essence replaces a mod on a rare item "
            "(essence.perfect_and_corrupted_replace); a greater, lesser, normal one makes a magic item rare "
            "(essence.lower_tiers_magic_to_rare)",
        ),
        (BREACH, DEX_BOOTS, Rarity.RARE, "Essence of the Breach gives no mod on Boots"),
    ],
)
def test_refusals(data, essence, base, rarity, reason):
    assert ReplaceWithEssence(essence).refusal(data, item(data, base, rarity, "IncreasedLife3")) == reason
    with pytest.raises(ActionRefused, match="^"):
        ReplaceWithEssence(essence).outcomes(data, item(data, base, rarity, "IncreasedLife3"))


def test_a_corrupted_item_is_refused_and_the_corrupted_tier_does_not_corrupt(data):
    corrupted = item(data, RING, Rarity.RARE, "IncreasedLife3", corrupted=True)
    assert ReplaceWithEssence(BREACH).refusal(data, corrupted) == (
        "CurrencyCorruptedEssenceBreach cannot be used on a corrupted item (item_mark.corrupted_ends_crafting)"
    )
    rare = item(data, RING, Rarity.RARE, "IncreasedLife3", "Strength6")
    found = shapes(rare, ReplaceWithEssence(BREACH).outcomes(data, rare))  # checks no outcome is corrupted
    assert found == {("IncreasedLife3", "EssenceBreach"): Fraction(1, 2), ("Strength6", "EssenceBreach"): Fraction(1, 2)}


def test_the_lower_essence_action_still_refuses_the_corrupted_tier(data):
    with pytest.raises(ActionRefused, match="replaces a mod on a rare"):
        ApplyEssence(HYSTERIA).outcomes(data, item(data, DEX_BOOTS, Rarity.MAGIC, "IncreasedLife3"))
