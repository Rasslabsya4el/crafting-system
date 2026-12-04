"""#1866 point 1: a corrupted, mirrored or sanctified item takes no orb or essence of the planner (`item_mark.*`, stated by the
wiki). Every action is refused on each mark it can meet, naming the claim, and takes the same item without the mark. Sanctified
items are rare only (`omen.sanctification`), so that mark is tried on the actions that take a rare item."""

import pytest
from test_actions_rare import boots, data  # noqa: F401  (pytest fixture)

from crafting_system_poe2.actions import (
    ActionRefused,
    Alchemy,
    Annulment,
    ApplyEssence,
    Augmentation,
    Chaos,
    Exalted,
    Fracture,
    OrbTier,
    Regal,
    Transmutation,
)
from crafting_system_poe2.items import Rarity
from crafting_system_poe2.rules import Confidence, get_rule

RUIN = "Metadata/Items/Currency/CurrencyGreaterEssenceChaos"
MAGIC_ONE = ("MovementVelocity5",)
RARE_FOUR = ("MovementVelocity6", "IncreasedLife9", "Dexterity6", "ChaosResist1")

# (action, rarity, mods) of an item each action takes when it carries no mark
CASES = [
    (Transmutation(), Rarity.NORMAL, ()),
    (Transmutation(OrbTier.PERFECT), Rarity.NORMAL, ()),
    (Augmentation(), Rarity.MAGIC, MAGIC_ONE),
    (ApplyEssence(RUIN), Rarity.MAGIC, MAGIC_ONE),
    (Regal(), Rarity.MAGIC, MAGIC_ONE),
    (Exalted(), Rarity.RARE, RARE_FOUR),
    (Chaos(OrbTier.GREATER), Rarity.RARE, RARE_FOUR),
    (Alchemy(), Rarity.NORMAL, ()),
    (Annulment(), Rarity.RARE, RARE_FOUR),
    (Fracture(), Rarity.RARE, RARE_FOUR),
]
MARKS = ["corrupted", "mirrored", "sanctified"]


def test_the_three_marks_are_stated_claims_naming_their_field():
    for mark in MARKS:
        rule = get_rule(f"item_mark.{mark}_ends_crafting")
        assert rule.confidence is Confidence.STATED
        assert rule.value["mark"] == mark


MARKED_CASES = [
    pytest.param(action, rarity, mods, mark, id=f"{action.name}-{mark}")
    for action, rarity, mods in CASES
    for mark in MARKS
    if mark != "sanctified" or rarity is Rarity.RARE
]


@pytest.mark.parametrize(("action", "rarity", "mods", "mark"), MARKED_CASES)
def test_a_marked_item_is_refused_and_the_same_item_unmarked_is_not(data, action, rarity, mods, mark):
    assert action.refusal(data, boots(data, rarity, *mods)) is None
    marked = boots(data, rarity, *mods, **{mark: True})
    reason = action.refusal(data, marked)
    assert reason == f"{action.name} cannot be used on a {mark} item (item_mark.{mark}_ends_crafting)"
    with pytest.raises(ActionRefused) as raised:
        action.outcomes(data, marked)
    assert str(raised.value) == reason


@pytest.mark.parametrize(
    ("marks", "named"),
    [
        (("corrupted", "mirrored"), "corrupted"),
        (("corrupted", "sanctified"), "corrupted"),
        (("mirrored", "sanctified"), "mirrored"),
        (("corrupted", "mirrored", "sanctified"), "corrupted"),
    ],
)
def test_an_item_with_several_marks_is_refused_naming_the_first_of_corrupted_mirrored_sanctified(data, marks, named):
    """#1909 point 2: on a rare with two or three marks every action is refused, and the reason names one claim, the first of the
    order corrupted, mirrored, sanctified (`marks.MARKS`)."""
    marked = boots(data, Rarity.RARE, *RARE_FOUR, **dict.fromkeys(marks, True))
    for action in (Exalted(), Chaos(OrbTier.GREATER), Annulment(), ApplyEssence(RUIN)):
        assert action.refusal(data, marked) == f"{action.name} cannot be used on a {named} item (item_mark.{named}_ends_crafting)"
