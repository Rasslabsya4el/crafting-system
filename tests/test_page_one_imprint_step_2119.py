"""#2119: an imprint and the imprint made over the one an item holds are one action of a player, so the route page draws them as one step.

R17's page had step 8 "Imprint with the Fenumal Plagued Arachnid" and step 14 "Imprint with the Fenumal Plagued Arachnid again (a new
imprint; this route only ever restores the newest one)": the same beast, the same price, the same next step (the Exalted Orb), told apart
only by an older imprint the item holds, which a player cannot see on it (OR-18: one action a player takes is one step). The planner keeps
two actions there (ADR-0060: an item holds one imprint, so a second one replaces it); the page now joins them (`_route_imprints`).

An invented plan, through the planner's entry: a magic Paua Amulet that wants +1 to Level of all Lightning Skill Gems, a Lightning
Resistance of 46 or more and a Life mod, made with Alterations, Augmentations, a Regal Orb, Annulments, a Craicic Croaker at 0.05 c and its
restore, with the rule that imprints only an item worth coming back to turned off (as `test_page_imprint_kinds_2058` does). The planner then
imprints at two places, one of them over an imprint the item holds. Rules: OR-18, OR-46.
"""

import re

import pytest
from cli_support import price_file
from targets_support import DATA

from crafting_system.cli import _route_view
from crafting_system.cli._report import build_report, render_text
from crafting_system.cli._route_view import build_section, route_input
from crafting_system.planner import PlanSettings, _plan, plan_target
from crafting_system.prices import PriceEntry
from crafting_system.targets import parse_target

TARGET = """base: Paua Amulet
item_level: 84
requirements:
  - stat: "+1 to Level of all Lightning Skill Gems"
  - family: LightningResistance
    min_roll: 46
  - family: IncreasedLife
start_item:
  rarity: magic
start: given
"""
BEAST = "Imprint with the Craicic Croaker"
PRICES = (("Craicic Croaker", 0.05), ("Orb of Alteration", 1.0), ("Orb of Augmentation", 0.5), ("Regal Orb", 1.0), ("Orb of Annulment", 10.0))
METHODS = ("alteration-orb", "augmentation-orb", "regal-orb", "annulment-orb", "imprint", "restore")


@pytest.fixture(scope="module")
def plan():
    prices = price_file()
    for name, chaos in PRICES:
        prices.prices[name] = PriceEntry(chaos, "poe.ninja")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(_plan, "IMPRINTS_WORTH_SAVING", False)
        return plan_target(DATA, parse_target(TARGET, DATA, source="amulet.yaml"), prices, PlanSettings(recipe_starts=False, solver="envelope", methods=METHODS))


@pytest.fixture(scope="module")
def apart(plan):
    """The page as the planner holds the two imprints: two steps."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(_route_view, "joined_imprints", lambda chain, offer_of: chain)
        return build_section(route_input(plan), DATA)


@pytest.fixture(scope="module")
def joined(plan):
    return build_section(route_input(plan), DATA)


def _imprints(section):
    return [row for row in section.rows if row.title.startswith(BEAST)]


def test_the_planner_imprints_over_an_imprint_held_and_the_page_drew_it_as_a_second_step(plan, apart):
    labels = {action.label for action in plan.view_policy.values()}
    assert BEAST in labels and f"{BEAST}, replacing imprint 1" in labels
    assert [row.title for row in _imprints(apart)] == [BEAST, f"{BEAST} again (a new imprint; this route only ever restores the newest one)"]


def test_the_page_draws_one_imprint_step_with_the_uses_of_both(apart, joined):
    (row,) = _imprints(joined)
    assert row.title == BEAST
    assert row.uses == pytest.approx(sum(each.uses for each in _imprints(apart)), rel=1e-9)
    assert len(joined.rows) == len(apart.rows) - 1
    (restore,) = [row for row in joined.rows if row.title.startswith("Restore the item to its imprint")]
    assert restore.title == f"Restore the item to its imprint (made at step {row.number})"


def test_joining_the_steps_changes_no_figure_of_the_plan(apart, joined):
    def costs(section):
        return [row.cost for row in section.rows if row.cost is not None]

    assert sum(costs(joined)) == pytest.approx(sum(costs(apart)), rel=1e-9)
    (row,) = _imprints(joined)
    assert row.cost == pytest.approx(sum(each.cost for each in _imprints(apart)), rel=1e-9)


def test_the_text_report_names_the_one_step_too(plan):
    text = render_text(build_report(plan, DATA), None, target_name="amulet.yaml")
    assert "again (a new imprint" not in text and "replacing imprint" not in text
    assert len(re.findall(rf"^Step \d+: {BEAST}$", text, re.M)) == 1


def test_the_imprint_and_the_restore_say_what_the_one_imprint_held_is(joined):
    """The crafter on R17's redrawn page: with the 'again (a new imprint ...)' title gone, nothing said a new imprint replaces the one held,
    nor that a restore uses it up."""
    from crafting_system.cli._route_view import IMPRINT_DOES, IMPRINT_RESTORE_DOES

    def does(row):
        fields = row.player if row.player is not None else row.fields
        return [line.text for field in fields if field.label == "What it does" for line in field.lines]

    (imprint,) = _imprints(joined)
    (restore,) = [row for row in joined.rows if row.title.startswith("Restore the item to its imprint")]
    assert IMPRINT_DOES in does(imprint) and IMPRINT_RESTORE_DOES in does(restore)
