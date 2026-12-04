"""The printed plan's words a player reads (`planner/text.py`): the free reveal's price (#2067), an essence's own mod on the step that
uses it (#2043) and the one sign that tells apart items that look the same but take different actions (#2039).

Data and prices: as `test_planner_rare.py` (the planner's excerpt of Tasalian Greaves, the dated snapshot without its `bases`, the
base stated at 1 Exalted Orb unless a test says otherwise). Each plan here is one a test file next to this one hand-works; this file
checks its words, and that the words change no figure (the mean of each plan is the hand-worked one). The plan of #2039 (`narrowed`)
is the search's on the whole snapshot with its base; its tests read its words and check its signs against the search's own key and
the item pools, not a hand-worked mean.
"""

import re
from fractions import Fraction

import pytest
from test_planner_desecration import RIB, SINISTRAL, SINISTRAL_NAME
from test_planner_entry import GREATER_MIND, MOVEMENT_SPEED_BOOTS, RUIN, RUIN_NAME, ruin_priced, snapshot  # noqa: F401 (fixtures)
from test_planner_entry import PRICES, data  # noqa: F401 (the fixture)
from test_planner_rare import BASE, SPEED_1, only
from test_planner_rare import snapshot as rare_snapshot  # noqa: F401 (the fixture)
from test_planner_rare_omens import ALCHEMY, DEAR, alchemy_classes

from crafting_system_poe2.actions import floored
from crafting_system_poe2.items import Rarity, Side, pool
from crafting_system_poe2.planner import BoughtStart, StatedPrice, plan_target
from crafting_system_poe2.planner.choice import FREE_SHARE
from crafting_system_poe2.planner.text import plan_text
from crafting_system_poe2.prices.price_file import load_price_file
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


# --- #2039: items that look the same but take different actions ---------------------------------------------------------------


_MARKUP = re.compile(r"\[(?:[^|\]]*\|)?([^\]]*)\]")  # a mod's text as the game shows it, its numbers left out
_NUMBERS = re.compile(r"\(\d+-\d+\)|\d+")
NARROWED_REFERENCE = Target(  # reference craft 1 narrowed as #2039 names it: movement speed and chaos resistance tier 3 or better
    BOOTS_ID, 82, Rarity.RARE, (Requirement(("MovementVelocity",)), Requirement(("ChaosResistance",), worst_tier=3))
)
LOOKS = "Rare Tasalian Greaves: +(16-19)% to Chaos Resistance · T3 or better; any prefix the target does not use"
ALIKE = {  # step number: its line, on the snapshot with no desecration (the command's default)
    14: f"{LOOKS}; any suffix the target does not use; any suffix the target does not use, when its prefix the target does not use "
    "weighs less than 5,000 among the tiers of modifier level 35 or more",
    15: f"{LOOKS}; any suffix the target does not use; any suffix the target does not use, when its prefix the target does not use "
    "weighs at least 5,000 among the tiers of modifier level 35 or more",
    16: "Magic Tasalian Greaves: 35% increased Movement Speed · T1; any suffix the target does not use, when its suffix the target "
    "does not use weighs less than 5,000 among the tiers of modifier level 35 or more",
    19: "Magic Tasalian Greaves: 35% increased Movement Speed · T1; any suffix the target does not use, when its suffix the target "
    "does not use weighs at least 5,000 among the tiers of modifier level 35 or more",
    24: f"{LOOKS}; any prefix the target does not use; any suffix the target does not use; any suffix the target does not use, when "
    "the prefixes it can still gain weigh, over every tier, less than 2.07 times what they weigh among the tiers of modifier level "
    "35 or more",
    25: f"{LOOKS}; any prefix the target does not use; any suffix the target does not use; any suffix the target does not use, when "
    "the prefixes it can still gain weigh, over every tier, at least 2.07 times what they weigh among the tiers of modifier level "
    "35 or more",
}


@pytest.fixture(scope="module")
def narrowed(data):
    return plan_target(NARROWED_REFERENCE, load_price_file(PRICES), data, desecration=False)


def test_items_that_look_the_same_but_take_different_actions_are_named_by_one_sign(data, narrowed):
    """The plan of #2039 (the narrowed reference craft 1, the whole snapshot, no desecration): three pairs of steps whose items read
    the same, each named by the one sign its action turns on: the weight its mods the target does not use block, or the ratio of
    the pool left to the prefixes over every tier to that among the tiers a Greater Exalted Orb draws (modifier level 35 or more).
    A rare's state stands for items whose junk differs but blocks the same weights, so no mod held is a sign there.
    No step lists sets of mods, and a catch that leads to either step of a pair says both."""
    lines = plan_text(narrowed, data)
    headers = {int(line.split(".")[0][5:]): line.split(". ", 1)[1] for line in lines if line.startswith("Step ")}
    for number, words in ALIKE.items():
        assert headers[number] == words
    assert sum(1 for words in headers.values() if ", when " in words) == len(ALIKE)
    assert not any(" / " in line or "other sets" in line for line in lines)
    assert any(line.endswith(": step 24 or step 25") for line in lines) and any(line.endswith(": step 14 or step 15") for line in lines)
    assert sum(1 for line in lines if line.startswith("A weight is Craft of Exile's spawn weight")) == 1


def test_the_sign_holds_on_every_state_of_its_steps(data, narrowed):
    """The sign is the decision's on every state of the plan behind those steps, read independently of the words: for steps 14 and
    15, the search's own key (`Junk.weights`, the weight a junk mod blocks under each floor: none, modifier level 35, 50) puts the
    Exalted Orb's states under 5,000 and the others at 5,000 or more; for steps 24 and 25, the pool of each state's item
    (`items.pool`, cut by `actions.floored`) gives the ratio on each side of 2.07."""
    rare = [  # the rares holding chaos resistance and junk only, as steps 14, 15, 24 and 25
        step for step in narrowed.steps if step.state.rarity is Rarity.RARE and not step.move.restart
        and [slot.groups for slot in step.state.slots] == [("ChaosResistance",)]
    ]
    one_prefix = [s for s in rare if len(s.state.junk) == 3 and sum(j.side is Side.PREFIX for j in s.state.junk) == 1]
    assert {s.move.action for s in one_prefix} == {"Exalted Orb", "Greater Exalted Orb with Omen of Greater Exaltation"}
    for step in one_prefix:
        (prefix,) = (junk for junk in step.state.junk if junk.side is Side.PREFIX)
        assert len(prefix.weights) == 3
        assert (prefix.weights[1][0] < 5000) == (step.move.action == "Exalted Orb")

    two_prefixes = [s for s in rare if len(s.state.junk) == 4 and sum(j.side is Side.PREFIX for j in s.state.junk) == 2]
    assert {s.move.action for s in two_prefixes} == {"Exalted Orb", "Greater Exalted Orb"}
    for step in two_prefixes:
        left = [sum(e.weight for e in floored(data, pool(data, step.item), floor).entries if e.side is Side.PREFIX) for floor in (None, 35)]
        assert (left[0] / left[1] < 2.07) == (step.move.action == "Exalted Orb")


def test_an_essence_step_that_leads_on_names_its_mod_once(data, narrowed):
    """#2043 on a step that is not the last: in the plan of #2039, Greater Essence of the Mind on magic boots with movement speed
    and a suffix makes them rare and adds IncreasedMana7; the catch names that mod with the essence and does not say it again as "any
    prefix the target does not use", and the next step's item holds it as such a prefix (a rare keeps no crafted mark the plan's
    actions read, `abstraction.keying`)."""
    lines = plan_text(narrowed, data)
    mind = "   Greater Essence of the Mind (0.09525 Exalted Orbs a use)"
    catches = [lines[index + 1] for index, line in enumerate(lines) if line == mind]
    gains = "   - then it turns rare and gains +(80-89) to maximum Mana · Greater Essence of the Mind"
    assert sorted(catches) == [f"{gains}: done", f"{gains}: step 26"]
    assert next(line for line in lines if line.startswith("Step 26.")) == (
        "Step 26. Rare Tasalian Greaves: 35% increased Movement Speed · T1; any prefix the target does not use; any suffix the target "
        "does not use"
    )


def test_two_essences_on_items_that_look_the_same_are_told_apart_by_the_mod_one_cannot_go_on(data):
    """Chaos resistance tier 3 or better alone, the whole snapshot, no desecration: on magic boots with chaos resistance and a prefix
    the target does not use, the plan uses Greater Essence of the Mind unless that prefix is the mana it would add (the essence is
    refused where its group is held), then Greater Essence of Grounding. Pool weights do not tell the two apart (a life prefix and a
    mana prefix block as much); the sign is the mod held, and each state's item agrees with its step's sign. A magic item's state
    holds its mods by their groups (no junk keyed by weight), so the mod one item holds every item of the state holds."""
    target = Target(BOOTS_ID, 82, Rarity.RARE, (Requirement(("ChaosResistance",), worst_tier=3),))
    plan = plan_target(target, load_price_file(PRICES), data, desecration=False)
    lines = plan_text(plan, data)
    alike = [line for line in lines if line.startswith("Step ") and ", when " in line]
    assert [line.split(", when ", 1)[1] for line in alike] == ["it holds no +# to maximum Mana", "it holds +# to maximum Mana"]
    assert [lines[lines.index(line) + 1].split(" (")[0].strip() for line in alike] == [
        "Greater Essence of the Mind",
        "Greater Essence of Grounding",
    ]
    behind = [  # the states of the two steps: magic, chaos resistance and one prefix the target does not use
        step
        for step in plan.steps
        if step.state.rarity is Rarity.MAGIC
        and sorted(bool(slot.meets) for slot in step.state.slots) == [False, True]
        and any(not slot.meets and slot.side is Side.PREFIX for slot in step.state.slots)
    ]
    assert {step.move.action for step in behind} == {"Greater Essence of the Mind", "Greater Essence of Grounding"}
    for step in behind:
        texts = {_NUMBERS.sub("#", _MARKUP.sub(r"\1", data.mods[mod.mod_id].text)) for mod in step.item.mods}
        assert ("+# to maximum Mana" in texts) == (step.move.action == "Greater Essence of Grounding")
