"""The printed plan's words a player reads (`planner/text.py`): the free reveal's price (#2067), an essence's own mod on the step that
uses it (#2043) and the one sign that tells apart items that look the same but take different actions (#2039).

Data and prices: as `test_planner_rare.py` (the planner's excerpt of Tasalian Greaves, the dated snapshot without its `bases`, the
base stated at 1 Exalted Orb unless a test says otherwise). Each plan here is one a test file next to this one hand-works; this file
checks its words, and that the words change no figure (the mean of each plan is the hand-worked one).
"""

from fractions import Fraction

import pytest
from test_planner_desecration import RIB, SINISTRAL, SINISTRAL_NAME
from test_planner_entry import GREATER_MIND, MOVEMENT_SPEED_BOOTS, RUIN, RUIN_NAME, ruin_priced, snapshot  # noqa: F401 (fixtures)
from test_planner_entry import data  # noqa: F401 (the fixture)
from test_planner_rare import BASE, SPEED_1, only
from test_planner_rare import snapshot as rare_snapshot  # noqa: F401 (the fixture)
from test_planner_rare_omens import ALCHEMY, DEAR, alchemy_classes

from crafting_system_poe2.items import Rarity
from crafting_system_poe2.planner import BoughtStart, StatedPrice, plan_target
from crafting_system_poe2.planner.choice import FREE_SHARE
from crafting_system_poe2.planner.text import plan_text
from crafting_system_poe2.targets import Requirement, Target

BOOTS_ID = "Metadata/Items/Armours/Boots/FourBootsStr6Endgame"
REVEAL = "Reveal the desecrated mod at the Well of Souls"
CODE_WORDS = ("desecration.reveal_costs_nothing", "token", "solver", "e-0")  # a code name, the solver's words, a token figure


def steps_of(lines: tuple[str, ...]) -> list[str]:
    """The lines of the numbered steps."""
    start = next(index for index, line in enumerate(lines) if line.startswith("Step 1."))
    end = next(index for index, line in enumerate(lines) if line.startswith("Considered:"))
    return [line for line in lines[start:end] if line]


# --- #2067: the free reveal ---------------------------------------------------------------------------------------------------


def test_the_free_reveal_reads_free_at_the_well_of_souls_with_no_token_figure(data, rare_snapshot):
    """`test_planner_desecration`'s plan with a Rib (SPEED_1, the base stated at 5,000): an Orb of Alchemy, a Rib with or without
    Omen of Sinistral Necromancy, then the reveal, which costs nothing. The solver counts it at `FREE_SHARE` of the cheapest offer (a
    token the mean carries, so the mean is the hand equation's with it); the player reads only that it is free: no code name, no
    token figure, on the step and in what was considered."""
    classes = alchemy_classes()
    free = Fraction(FREE_SHARE) * RIB
    hand = Fraction(DEAR.exalted) + ALCHEMY + classes[1] * (RIB + free) + (classes[2] + classes[3]) * (RIB + SINISTRAL + free)
    plan = plan_target(SPEED_1, only(rare_snapshot, "Orb of Alchemy", "Preserved Rib", SINISTRAL_NAME), data, base_price=DEAR, desecration=True)
    assert plan.mean_cost == pytest.approx(float(hand), rel=1e-12)  # the words change no figure

    lines = plan_text(plan, data)
    reveals = [line for line in lines if line.strip().startswith(REVEAL)]
    assert reveals and all(line == f"   {REVEAL} (free at the Well of Souls)" for line in reveals)
    considered = next(line for line in lines if line.startswith("Considered:"))
    assert f"{REVEAL} (free at the Well of Souls)" in considered
    for line in (*lines, *plan.lines()):
        assert not any(word in line for word in CODE_WORDS), line


def test_the_reveal_not_asked_for_reads_free_too(data, rare_snapshot):
    """Desecration turned off: the reveal stands among the goods not used, with the same plain words."""
    plan = plan_target(SPEED_1, only(rare_snapshot, "Orb of Alchemy", "Preserved Rib"), data, base_price=DEAR, desecration=False)
    line = next(line for line in plan_text(plan, data) if line.startswith("Not used unless you add --desecration"))
    assert f"{REVEAL} (free at the Well of Souls)" in line and not any(word in line for word in CODE_WORDS)


# --- #2043: an essence's own mod ----------------------------------------------------------------------------------------------


SPEED_AND_CHAOS = Target(
    BOOTS_ID, 82, Rarity.RARE, (Requirement(("MovementVelocity",)), Requirement(("ChaosResistance",), worst_tier=3))
)
MAGIC_SPEED = BoughtStart(
    "Tasalian Greaves", 82, Rarity.MAGIC, ("MovementVelocity6",), StatedPrice(20.0, "a figure the test states")
)


def test_an_essence_that_adds_a_mod_the_target_does_not_use_names_it_with_the_essence(data, snapshot):
    """Bought magic boots with MovementVelocity6 and a target that also wants chaos resistance tier 3: priced only Greater Essence of
    the Mind and the Greater Orb of Augmentation, the plan's first step is the Augmentation (chaos resistance 750 of 32000 of the
    suffixes) and then the essence, which makes it rare and adds IncreasedMana7 ("+(80-89) to maximum Mana", the only mod it gives on
    boots), a mod the target does not use. The step names that mod by its text and the essence (OR-47), not as "any prefix"."""
    assert data.essence_mods("Metadata/Items/Currency/CurrencyGreaterEssenceMana", BOOTS_ID) == ("IncreasedMana7",)
    prices = only(snapshot, "Greater Orb of Augmentation", "Greater Essence of the Mind")
    plan = plan_target(SPEED_AND_CHAOS, prices, data, start=MAGIC_SPEED, desecration=False)
    augmentation, mind, hit, bought = Fraction("0.100015"), GREATER_MIND, Fraction(750, 32000), Fraction(20)
    hand = bought + (augmentation + hit * mind + (1 - hit) * bought) / hit  # S = A + p M + (1 - p)(20 + S); the mean 20 + S
    assert plan.mean_cost == pytest.approx(float(hand), rel=1e-9)

    steps = steps_of(plan_text(plan, data))
    essence = steps.index("   Greater Essence of the Mind (0.09525 Exalted Orbs a use)")
    assert steps[essence + 1] == "   - then it turns rare and gains +(80-89) to maximum Mana · Greater Essence of the Mind: done"


def test_an_essence_that_adds_a_wanted_mod_names_it_with_the_essence_in_place_of_its_tier(data, ruin_priced):
    """The whole reference target (`test_planner_entry.test_the_whole_reference_target`): its last step, Greater Essence of Ruin,
    adds ChaosResist4 ("+(16-19)% to Chaos Resistance", tier 3), a mod the target wants. OR-47: an essence's mod carries the
    essence in place of the tier number."""
    plan = plan_target(MOVEMENT_SPEED_BOOTS, ruin_priced, data, desecration=False)
    lines = steps_of(plan_text(plan, data))
    ruin = [index for index, line in enumerate(lines) if line.startswith(f"   {RUIN_NAME} (")]
    assert ruin
    for index in ruin:
        assert lines[index + 1] == f"   - then it turns rare and gains +(16-19)% to Chaos Resistance · {RUIN_NAME}: done"
    assert float(RUIN) == 144.0
