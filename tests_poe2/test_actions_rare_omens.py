"""The side omens of the rare orbs (#2015): Exalted with Sinistral, Dextral and Greater Exaltation, Chaos with Sinistral and Dextral
Erasure, Annulment with Sinistral and Dextral Annulment, on the excerpt `fixtures/actions/` (Rawhide Boots, item level 82).

Hand-worked from the excerpt's weights (`test_actions_rare.py`'s docstring lists them): prefixes MovementVelocity1..6 (6,000 in
all) and IncreasedLife1..9 (9,000); suffixes ChaosResist1..6 (1,500), ItemFoundRarityIncrease1..3 (3,000), Dexterity6 (1,000).

On rare boots with IncreasedLife9 (prefix) and Dexterity6 (suffix) the pool is MovementVelocity 6,000, ChaosResist 1,500,
ItemFoundRarityIncrease 3,000 (10,500 in all):
- a plain Exalted Orb gives movement speed with 6000/10500 = 4/7;
- with Omen of Sinistral Exaltation it draws among the prefixes only, movement speed alone: 1;
- with Omen of Dextral Exaltation among the suffixes only, 4,500: ChaosResist 1/3, ItemFoundRarityIncrease 2/3, movement speed 0;
- with Omen of Greater Exaltation two mods one after the other, the second from the item as it stands (`omen.greater_exaltation`,
  `omen.side_omens_on_orbs`). After ChaosResist the pool is 6000 + 3000 = 9000, after ItemFoundRarityIncrease 6000 + 1500 = 7500,
  after movement speed 4500. Neither mod is movement speed with 1500/10500 x 3000/9000 + 3000/10500 x 1500/7500 = 1/21 + 2/35 =
  11/105, so movement speed is one of them with 94/105; movement speed and ChaosResist 4/7 x 1/3 + 1/7 x 6000/9000 = 30/105,
  movement speed and ItemFoundRarityIncrease 4/7 x 2/3 + 2/7 x 6000/7500 = 64/105;
- with Greater and Dextral Exaltation both suffixes, ChaosResist and ItemFoundRarityIncrease, with 1; with Greater and Sinistral
  the first prefix is movement speed and then no prefix can roll: refused.

On rare boots with IncreasedLife9, ChaosResist4 and Dexterity6:
- Orb of Annulment with Omen of Dextral Annulment removes ChaosResist4 or Dexterity6, 1/2 each; with Omen of Sinistral Annulment
  IncreasedLife9 with 1;
- Chaos Orb with Omen of Sinistral Erasure removes IncreasedLife9 with 1, then adds from the item left (ChaosResist4, Dexterity6):
  MovementVelocity 6,000, IncreasedLife 9,000, ItemFoundRarityIncrease 3,000 (18,000): movement speed 1/3, life 1/2, item rarity
  1/6, each tier 1,000 of 18,000 = 1/18 (`chaos_orb.added_side`).
"""

from fractions import Fraction

import pytest
from test_actions_rare import BOOTS, by_mods, data, mod  # noqa: F401 (data: the fixture)

from crafting_system_poe2.actions import ActionRefused, Annulment, Chaos, Exalted, OrbTier
from crafting_system_poe2.actions import rare as rare_module
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side
from crafting_system_poe2.rules import get_rule

SINISTRAL, DEXTRAL = Side.PREFIX, Side.SUFFIX


def boots(data, *mods, rarity=Rarity.RARE, **states):
    return Item.build(data, BOOTS, 82, rarity, [m if isinstance(m, ExplicitMod) else ExplicitMod(m) for m in mods], **states)


def by_groups(data, outcomes, before: Item) -> dict[frozenset[str], Fraction]:
    """The probability of each set of mod groups the outcomes add to `before` (by the first group of each added mod)."""
    held = {m.mod_id for m in before.mods}
    found: dict[frozenset[str], Fraction] = {}
    for mods, probability in by_mods(outcomes).items():
        key = frozenset(data.mods[mod_id].groups[0] for mod_id in mods - held)
        found[key] = found.get(key, Fraction(0)) + probability
    return found


def removed(outcomes, before: Item) -> dict[str, Fraction]:
    found = {}
    for mods, probability in by_mods(outcomes).items():
        (gone,) = {m.mod_id for m in before.mods} - mods
        found[gone] = probability
    return found


def test_names_and_claim_values():
    assert Exalted(OrbTier.PLAIN, SINISTRAL).name == "Exalted Orb with Omen of Sinistral Exaltation"
    assert Exalted(OrbTier.GREATER, DEXTRAL).name == "Greater Exalted Orb with Omen of Dextral Exaltation"
    assert Exalted(OrbTier.PLAIN, None, True).name == "Exalted Orb with Omen of Greater Exaltation"
    assert Exalted(OrbTier.PERFECT, SINISTRAL, True).name == (
        "Perfect Exalted Orb with Omen of Greater Exaltation and Omen of Sinistral Exaltation"
    )
    assert Chaos(OrbTier.PLAIN, SINISTRAL).name == "Chaos Orb with Omen of Sinistral Erasure"
    assert Annulment(DEXTRAL).name == "Orb of Annulment with Omen of Dextral Annulment"
    assert (Exalted().name, Chaos().name, Annulment().name) == ("Exalted Orb", "Chaos Orb", "Orb of Annulment")
    assert get_rule("omen.greater_exaltation").value["effect"]["adds"] == rare_module.GREATER_ADDS
    assert get_rule("omen.side_omens_on_orbs").value["greater_needs"] == rare_module.GREATER_ADDS
    for omen in ("sinistral", "dextral"):
        side = SINISTRAL if omen == "sinistral" else DEXTRAL
        assert get_rule(f"omen.{omen}_exaltation").value["effect"]["adds_side"] == side.value
        assert get_rule(f"omen.{omen}_erasure").value["effect"]["removes_side"] == side.value
        assert get_rule(f"omen.{omen}_annulment").value["effect"]["removes_side"] == side.value
    edges = get_rule("omen.side_omens_on_orbs").value
    assert all(edges[key] == "refused" for key in ("side_full", "erasure_side_without_removable", "annulment_side_without_removable"))
    assert edges["greater_draws"] == "one_after_another"


# --- Exalted --------------------------------------------------------------------------------------------------------------------


def test_a_side_exaltation_draws_from_its_side_only(data):
    rare = boots(data, "IncreasedLife9", "Dexterity6")
    plain = by_groups(data, Exalted().outcomes(data, rare), rare)
    assert plain[frozenset({"MovementVelocity"})] == Fraction(4, 7)
    sinistral = Exalted(OrbTier.PLAIN, SINISTRAL).outcomes(data, rare)
    assert by_groups(data, sinistral, rare) == {frozenset({"MovementVelocity"}): 1}
    assert len(sinistral) == 6 and all(outcome.probability == Fraction(1, 6) for outcome in sinistral)
    dextral = by_groups(data, Exalted(OrbTier.PLAIN, DEXTRAL).outcomes(data, rare), rare)
    assert dextral == {frozenset({"ChaosResistance"}): Fraction(1, 3), frozenset({"ItemFoundRarityIncrease"}): Fraction(2, 3)}


def test_greater_exaltation_adds_two_mods_one_after_the_other(data):
    rare = boots(data, "IncreasedLife9", "Dexterity6")
    outcomes = Exalted(OrbTier.PLAIN, None, True).outcomes(data, rare)
    assert sum(outcome.probability for outcome in outcomes) == 1
    assert all(len(outcome.item.mods) == 4 for outcome in outcomes)
    found = by_groups(data, outcomes, rare)
    speed = sum(p for groups, p in found.items() if "MovementVelocity" in groups)
    assert speed == 1 - (Fraction(1500, 10500) * Fraction(3000, 9000) + Fraction(3000, 10500) * Fraction(1500, 7500)) == Fraction(94, 105)
    assert found == {
        frozenset({"MovementVelocity", "ChaosResistance"}): Fraction(30, 105),
        frozenset({"MovementVelocity", "ItemFoundRarityIncrease"}): Fraction(64, 105),
        frozenset({"ChaosResistance", "ItemFoundRarityIncrease"}): Fraction(11, 105),
    }
    dextral = Exalted(OrbTier.PLAIN, DEXTRAL, True).outcomes(data, rare)
    assert by_groups(data, dextral, rare) == {frozenset({"ChaosResistance", "ItemFoundRarityIncrease"}): 1}


def test_greater_exaltation_under_a_floor_cuts_both_draws(data):
    """A Perfect Exalted Orb (floor 50) with Greater Exaltation: MovementVelocity5 (65) and 6 (82) of movement speed,
    ItemFoundRarityIncrease3 (40, the best tier, kept) of item rarity, ChaosResist4..6 (56, 68, 81) of chaos resistance; no added mod
    below the floor except a ladder's best tier."""
    rare = boots(data, "IncreasedLife9", "Dexterity6")
    outcomes = Exalted(OrbTier.PERFECT, None, True).outcomes(data, rare)
    added = {m.mod_id for outcome in outcomes for m in outcome.item.mods} - {"IncreasedLife9", "Dexterity6"}
    assert added == {"MovementVelocity5", "MovementVelocity6", "ItemFoundRarityIncrease3", "ChaosResist4", "ChaosResist5", "ChaosResist6"}
    assert sum(outcome.probability for outcome in outcomes) == 1


def test_lumped_greater_exaltation_gives_the_same_distribution_over_groups(data):
    rare = boots(data, "IncreasedLife9", "Dexterity6")
    action = Exalted(OrbTier.PLAIN, None, True)
    lumped = action.outcomes(data, rare, lambda mod_id: None)
    assert len(lumped) < len(action.outcomes(data, rare))
    assert by_groups(data, lumped, rare) == by_groups(data, action.outcomes(data, rare), rare)


def test_exalt_omens_are_refused_when_their_side_cannot_take_the_add(data):
    life_and_three_suffixes = boots(data, "IncreasedLife9", "ChaosResist4", "ItemFoundRarityIncrease3", "Dexterity6")
    assert Exalted(OrbTier.PLAIN, DEXTRAL).refusal(data, life_and_three_suffixes) == (
        "Exalted Orb with Omen of Dextral Exaltation adds 1 mod(s) and the item has 0 free suffix slots "
        "(omen.dextral_exaltation, omen.side_omens_on_orbs)"
    )
    assert Exalted(OrbTier.PLAIN, SINISTRAL).refusal(data, life_and_three_suffixes) is None
    five = boots(data, "IncreasedLife9", "MovementVelocity6", "ChaosResist4", "ItemFoundRarityIncrease3", "Dexterity6")
    assert Exalted(OrbTier.PLAIN, None, True).refusal(data, five) == (
        "Exalted Orb with Omen of Greater Exaltation adds 2 mod(s) and the item has 1 free prefix or suffix slots "
        "(omen.greater_exaltation, omen.side_omens_on_orbs)"
    )
    assert Exalted(OrbTier.PLAIN, SINISTRAL).refusal(data, five) == (  # a prefix slot, but both prefix groups held
        "no mod can roll on this rare item (item level 82) (omen.sinistral_exaltation, omen.side_omens_on_orbs)"
    )
    rare = boots(data, "IncreasedLife9", "Dexterity6")
    assert Exalted(OrbTier.PLAIN, SINISTRAL, True).refusal(data, rare) == (
        "Exalted Orb with Omen of Greater Exaltation and Omen of Sinistral Exaltation adds 2 mods, and after 1 of them no prefix "
        "can roll on this rare item (item level 82) (omen.greater_exaltation, omen.side_omens_on_orbs)"
    )
    with pytest.raises(ActionRefused):
        Exalted(OrbTier.PLAIN, SINISTRAL, True).outcomes(data, rare)


# --- Annulment and Chaos ---------------------------------------------------------------------------------------------------------


def test_a_side_annulment_removes_only_its_side(data):
    rare = boots(data, "IncreasedLife9", "ChaosResist4", "Dexterity6")
    assert removed(Annulment(DEXTRAL).outcomes(data, rare), rare) == {"ChaosResist4": Fraction(1, 2), "Dexterity6": Fraction(1, 2)}
    assert removed(Annulment(SINISTRAL).outcomes(data, rare), rare) == {"IncreasedLife9": 1}
    magic = boots(data, "IncreasedLife9", "Dexterity6", rarity=Rarity.MAGIC)  # an Orb of Annulment acts on a magic item too
    assert removed(Annulment(DEXTRAL).outcomes(data, magic), magic) == {"Dexterity6": 1}


def test_a_sinistral_erasure_removes_the_prefix_then_adds_from_the_item_left(data):
    rare = boots(data, "IncreasedLife9", "ChaosResist4", "Dexterity6")
    outcomes = Chaos(OrbTier.PLAIN, SINISTRAL).outcomes(data, rare)
    assert all({"ChaosResist4", "Dexterity6"} <= {m.mod_id for m in outcome.item.mods} for outcome in outcomes)  # the suffixes stay
    left = boots(data, "ChaosResist4", "Dexterity6")
    assert by_groups(data, outcomes, left) == {
        frozenset({"MovementVelocity"}): Fraction(1, 3),
        frozenset({"IncreasedLife"}): Fraction(1, 2),
        frozenset({"ItemFoundRarityIncrease"}): Fraction(1, 6),
    }
    assert all(outcome.probability == Fraction(1000, 18000) for outcome in outcomes)
    dextral = Chaos(OrbTier.PLAIN, DEXTRAL).outcomes(data, rare)
    assert all(m.mod_id == "IncreasedLife9" for outcome in dextral for m in outcome.item.mods if m.mod_id.startswith("IncreasedLife"))
    assert sum(outcome.probability for outcome in dextral) == 1


def test_removal_omens_are_refused_when_their_side_holds_nothing_removable(data):
    suffixes = boots(data, "ChaosResist4", "Dexterity6")
    assert Annulment(SINISTRAL).refusal(data, suffixes) == (
        "Orb of Annulment with Omen of Sinistral Annulment removes a prefix, and the item has no prefix it can remove "
        "(omen.sinistral_annulment, omen.side_omens_on_orbs, fracturing_orb.locks_mod)"
    )
    fractured = boots(data, mod("IncreasedLife9", fractured=True), "Dexterity6")
    assert Chaos(OrbTier.PLAIN, SINISTRAL).refusal(data, fractured) == (
        "Chaos Orb with Omen of Sinistral Erasure removes a prefix, and the item has no prefix it can remove "
        "(omen.sinistral_erasure, omen.side_omens_on_orbs, fracturing_orb.locks_mod)"
    )
    assert Chaos(OrbTier.PLAIN, DEXTRAL).refusal(data, fractured) is None
    with pytest.raises(ActionRefused):
        Annulment(SINISTRAL).outcomes(data, suffixes)


@pytest.mark.parametrize("mark", ["corrupted", "mirrored", "sanctified"])
def test_every_omen_orb_refuses_a_marked_item(data, mark):
    rare = boots(data, "IncreasedLife9", "ChaosResist4", "Dexterity6", **{mark: True})
    actions = [
        *(Exalted(tier, side, greater) for tier in OrbTier for side in (None, SINISTRAL, DEXTRAL) for greater in (False, True)),
        *(Chaos(tier, side) for tier in OrbTier for side in Side),
        *(Annulment(side) for side in Side),
    ]
    for action in actions:
        reason = action.refusal(data, rare)
        assert reason is not None and mark in reason, (action.name, reason)
