"""The Fracturing Orb (#2034) on the committed excerpt `fixtures/actions/` (Rawhide Boots at item level 82, see
`test_actions_rare.py`'s docstring for its mods).

Hand-worked: the orb fractures one explicit mod that is not desecrated, each with equal chance (`fracturing_orb.choice_uniform`):
four mods give 1/4 each; four with one desecrated give 1/3 to each of the other three; three mods and an unrevealed desecrated
slot reach the four and give 1/3 to each mod.
"""

from fractions import Fraction

import pytest

from crafting_system_poe2.actions import ActionRefused, Annulment, Chaos, Fracture
from crafting_system_poe2.actions import fracture as fracture_module
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side
from crafting_system_poe2.rules import get_rule

from test_actions_rare import BOOTS, boots, data, mod  # noqa: F401 (the `data` fixture)

FOUR = ("MovementVelocity6", "IncreasedLife9", "Dexterity6", "ChaosResist6")


def fractured_by(outcomes) -> dict[str, Fraction]:
    """Each outcome by the id of its fractured mod; checks the probabilities sum to exactly 1 and the items are distinct."""
    assert sum(outcome.probability for outcome in outcomes) == 1
    found = {}
    for outcome in outcomes:
        (chosen,) = [m.mod_id for m in outcome.item.mods if m.fractured]
        found[chosen] = outcome.probability
    assert len(found) == len(outcomes)
    return found


def test_the_claims_still_say_what_the_action_reads():
    rule = get_rule("fracturing_orb.locks_mod")
    assert rule.value == {"applies_to": "rare", "min_mods": 4}
    assert fracture_module.MIN_MODS == 4 and fracture_module.FRACTURE_ON is Rarity.RARE
    assert get_rule("fracturing_orb.choice_uniform").confidence == "assumed"


def test_four_mods_each_fractured_with_one_quarter(data):
    rare = boots(data, Rarity.RARE, *FOUR)
    outcomes = Fracture().outcomes(data, rare)
    assert fractured_by(outcomes) == {mod_id: Fraction(1, 4) for mod_id in FOUR}
    for outcome in outcomes:  # nothing else changes: the same mods, the rarity, the base
        assert {m.mod_id for m in outcome.item.mods} == set(FOUR)
        assert outcome.item.rarity is Rarity.RARE and outcome.item.base_id == BOOTS


def test_a_crafted_mod_may_be_fractured(data):
    rare = boots(data, Rarity.RARE, "MovementVelocity6", "IncreasedLife9", "Dexterity6", mod("ChaosResist6", crafted=True))
    outcomes = Fracture().outcomes(data, rare)
    assert fractured_by(outcomes) == {mod_id: Fraction(1, 4) for mod_id in FOUR}
    (crafted,) = [o.item for o in outcomes if any(m.fractured and m.crafted for m in o.item.mods)]
    assert ExplicitMod("ChaosResist6", fractured=True, crafted=True) in crafted.mods


def test_a_desecrated_mod_counts_but_is_never_chosen(data):
    """Four mods, one of them desecrated: each of the other three with 1/3."""
    rare = boots(data, Rarity.RARE, "MovementVelocity6", "IncreasedLife9", "Dexterity6", mod("ChaosResist6", desecrated=True))
    outcomes = Fracture().outcomes(data, rare)
    assert fractured_by(outcomes) == {"MovementVelocity6": Fraction(1, 3), "IncreasedLife9": Fraction(1, 3), "Dexterity6": Fraction(1, 3)}
    assert all(mod("ChaosResist6", desecrated=True) in outcome.item.mods for outcome in outcomes)


def test_an_unrevealed_slot_counts_but_is_never_chosen(data):
    """Three mods and an unrevealed suffix: four, so legal; each mod with 1/3, the slot stays unrevealed."""
    rare = boots(data, Rarity.RARE, "MovementVelocity6", "IncreasedLife9", "Dexterity6", unrevealed=(Side.SUFFIX,))
    outcomes = Fracture().outcomes(data, rare)
    assert fractured_by(outcomes) == {"MovementVelocity6": Fraction(1, 3), "IncreasedLife9": Fraction(1, 3), "Dexterity6": Fraction(1, 3)}
    assert all(outcome.item.unrevealed == (Side.SUFFIX,) for outcome in outcomes)


def test_a_fractured_mod_then_stays_through_chaos_and_annulment(data):
    """After the orb, an Orb of Annulment removes one of the three others (1/3 each) and never the fractured one."""
    made = Fracture().outcomes(data, boots(data, Rarity.RARE, *FOUR))
    locked = next(o.item for o in made if ExplicitMod("MovementVelocity6", fractured=True) in o.item.mods)
    annulled = Annulment().outcomes(data, locked)
    assert [o.probability for o in annulled] == [Fraction(1, 3)] * 3
    assert all(ExplicitMod("MovementVelocity6", fractured=True) in o.item.mods for o in annulled)
    assert all(ExplicitMod("MovementVelocity6", fractured=True) in o.item.mods for o in Chaos().outcomes(data, locked))


def test_refusals_with_their_reasons(data):
    orb = Fracture()
    three = boots(data, Rarity.RARE, "MovementVelocity6", "IncreasedLife9", "Dexterity6")
    assert orb.refusal(data, three) == "Fracturing Orb needs at least 4 explicit mods, this item has 3 (fracturing_orb.locks_mod)"
    assert orb.refusal(data, boots(data, Rarity.MAGIC, "MovementVelocity6", "Dexterity6")) == (
        "Fracturing Orb needs a rare item, this one is magic (fracturing_orb.locks_mod)"
    )
    fractured = boots(data, Rarity.RARE, mod("MovementVelocity6", fractured=True), "IncreasedLife9", "Dexterity6", "ChaosResist6")
    assert orb.refusal(data, fractured) == (
        "the item is fractured already (MovementVelocity6), and Fracturing Orb needs an item not fractured yet (fracturing_orb.locks_mod)"
    )
    for mark, rule in (("corrupted", "corrupted"), ("mirrored", "mirrored"), ("sanctified", "sanctified")):
        marked = Item(BOOTS, 82, Rarity.RARE, tuple(ExplicitMod(m) for m in FOUR), **{mark: True})
        assert orb.refusal(data, marked) == f"Fracturing Orb cannot be used on a {mark} item (item_mark.{rule}_ends_crafting)"
        with pytest.raises(ActionRefused, match=mark):
            orb.outcomes(data, marked)
    assert orb.refusal(data, boots(data, Rarity.RARE, *FOUR)) is None
    with pytest.raises(ActionRefused, match="at least 4"):
        orb.outcomes(data, three)
