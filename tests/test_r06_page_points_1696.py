"""Two page rules from the crafters' read of R06's page (#1696), on the real 3.29.3.3 dump with nothing solved.

Point 2: the catalyst step said "about 13.3" where the guide says 20, with no reason. The step now says what one catalyst adds at the item
level (the claim `catalyst.gain_formula_and_rounding`: on item level 84 one adds 1 point with 47.57% and 2 with 52.43%) and why the count is
not 20 (one point a catalyst is the gain from item level 95 up).

The tier odds of OR-31: a wanted tier the target takes only at a high enough roll (R06's "(10-12)% increased Attributes" T1, roll 12 or more)
fails at its low roll, so the essence step, whose aim it is, showed no line of the family at all. It now has its line, the tier marked with
the chance a use adds it at the roll asked (a third of the tier's: the roll is uniform over 10, 11, 12).

They skip without the cached dump.
"""

import dataclasses
from fractions import Fraction
from pathlib import Path

import pytest
from abstraction_support import real_game_data

from crafting_system.actions.catalyst import expected_catalysts, gain_law
from crafting_system.cli import make_plan
from crafting_system.cli._route_tiers import TierLine, TierShare, tier_lines
from crafting_system.cli._route_view import _View, catalyst_gain_words
from crafting_system.prices import load_price_file
from crafting_system.targets import load_target

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "examples" / "targets" / "r06-strength-heavy-belt.yaml"
ATTRIBUTES = "#% increased Attributes"


@pytest.fixture(scope="module")
def data():
    return real_game_data()


def test_the_catalyst_step_says_what_one_catalyst_adds_on_item_level_84_and_why_the_count_is_not_twenty():
    assert gain_law(84) == ((1, Fraction(1) - gain_law(84)[1][1]), (2, gain_law(84)[1][1]))
    uses = float(expected_catalysts(84, 20))
    words = catalyst_gain_words(84, uses, 20)
    assert words == (
        "One catalyst adds 1 or 2 points of quality on an item of level 84 (2 points on 52% of uses, 1.52 on average), so 20% takes 13.3 "
        "catalysts on average, not 20: a count of 20 is one point a catalyst, the gain on an item of level 95 or more (the gain depends on "
        "the item level since patch 3.25)."
    )
    # item level 75, the guide's own: 2 or 3 points, 9.53 catalysts (the figure the readers met on the page of 2026-11-25)
    assert "adds 2 or 3 points" in catalyst_gain_words(75, float(expected_catalysts(75, 20)), 20) and "9.53" in catalyst_gain_words(75, float(expected_catalysts(75, 20)), 20)
    # one point a catalyst: 20 of them, nothing to explain
    assert catalyst_gain_words(95, float(expected_catalysts(95, 20)), 20) == "One catalyst adds 1 point of quality on an item of level 95, so 20% takes 20 catalysts on average."
    # an item that starts with quality: the count is from there, so no "not 20"
    assert catalyst_gain_words(84, float(expected_catalysts(84, 20, 10)), 20).endswith("1.52 on average).")
    assert catalyst_gain_words(None, uses, 20) is None


def test_a_tier_taken_only_at_its_roll_is_marked_with_the_chance_at_that_roll():
    line = TierLine(ATTRIBUTES, (TierShare(1, 0.03, True, 0.01), TierShare(2, 0.03, False)), 0.94)
    assert _View.tier_text(line) == f"{ATTRIBUTES}: T1 3% (target only at the roll asked: 1% a use) · T2 3% · none 94%"


def test_the_essence_step_of_r06_shows_the_attributes_tier_line_with_its_roll(data):
    target = load_target(TARGET, data)
    named = ("essence", "exalted-orb", "catalyst", "blessed-orb")
    plan = make_plan(data, dataclasses.replace(target, actions=named), load_price_file(target.price_file), solve_it=False)
    essence = next(priced for priced in plan.offers if priced.label == "Deafening Essence of Rage")
    start = plan.abstraction.compress(target.start_item)
    lines = {line.text: line for line in tier_lines(plan.abstraction, essence.offer.action, [start], [1.0])}
    assert ATTRIBUTES in lines, sorted(lines)
    shares = {share.tier: share for share in lines[ATTRIBUTES].tiers}
    top = shares[1]
    assert top.wanted and top.chance > 0.0 and top.rolled == pytest.approx(top.chance / 3)  # 12 of 10, 11, 12, uniform
    assert all(share.rolled is None for tier, share in shares.items() if tier != 1)


def test_the_deafening_essence_gives_its_level_82_strength_on_an_item_level_75_belt(data):
    # point 3: the guide's belt is item level 75, the essence's Strength (StrengthEssence7_) has level 82. The claim
    # `essence.forced_mod_ignores_item_level` says it comes all the same; Craft of Exile agrees, 1000 of 1000 on an item level 81 quiver
    # (.claude/scratch/doubts13/doubts13c-report.json, item r04-essence-ilvl81) and on this belt (tools/coe_emulator/checks/1696-r06-essence.json).
    import random

    from crafting_system.actions import ApplyEssence
    from crafting_system.items import Influence, Item, Rarity

    assert data.mods["StrengthEssence7_"].required_level == 82
    belt = Item.build(data, base_id="Metadata/Items/Belts/Belt4", item_level=75, rarity=Rarity.NORMAL, influences=frozenset({Influence.HUNTER}))
    outcomes = ApplyEssence("Deafening Essence of Rage").outcomes(data, belt)
    assert outcomes.forced == "StrengthEssence7_"
    rng = random.Random(1696)
    assert all(any(entry.mod_id == "StrengthEssence7_" for entry in outcomes.sample(rng).mods) for _ in range(200))
