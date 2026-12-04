"""#1984: the text report of a plan says, by what a player sees, which item goes where after a use. R17's hinted plan sent one visible
loss three ways (a restart, an Exalted Orb, a restore of the imprint) with nothing on the lines to tell them apart: only whether the item
holds an imprint did. A step whose items go on to several steps now carries the route page's own list ("After each use", `_View.after_lines`,
the same rule as the page's), each line of which names its sign and one next step, and each outcome names the lines of that list that
take its items. A chance is never printed in e-notation, a step of many items says it is taken on any of them, and a step that
can add a wanted mod says the chance of each tier (OR-31).

Through the planner's entry on an invented amulet (the fixture data): +1 to Level of all Skill Gems, a Lightning and a Chaos Resistance,
made from a normal amulet with the Transmutation, Alteration, Augmentation, Regal and Exalted orbs, a Scouring and the Craicic Croaker's
imprint and its restore. After an Exalted Orb that leaves two unwanted suffixes the item is restored where it holds an imprint and
scoured where it does not. Rules: OR-15, OR-18, OR-20, OR-46.
"""

import re

import pytest
from cli_support import DAY, DEEP, price_file
from targets_support import DATA, parse

from crafting_system.budget import Budget
from crafting_system.cli._report import ReportStep, _step_lines, build_report, percent, render_text
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.prices import PriceEntry, PriceFile
from crafting_system.prices.provenance import EXCHANGE, Provenance

METHODS = ("transmutation-orb", "alteration-orb", "augmentation-orb", "regal-orb", "exalted-orb", "scouring-orb", "imprint", "restore")
PRICES = {"Orb of Transmutation": 0.05, "Orb of Alteration": 0.1, "Orb of Augmentation": 0.05, "Regal Orb": 0.5, "Exalted Orb": 2.0, "Orb of Scouring": 0.3, "Craicic Croaker": 1.0}  # fmt: skip
TARGET = """\
start_item:
  rarity: normal
requirements:
  - family: GlobalSkillGemLevel
    min_tier: any
  - family: LightningResistance
    min_tier: any
  - family: ChaosResistance
    min_tier: any
"""
KEPT = "an imprint of the item kept"


@pytest.fixture(scope="module")
def text():
    base = price_file()
    prices = dict(base.prices)
    for name, chaos in PRICES.items():
        prices[name] = PriceEntry(chaos, "poe.ninja", None, None, Provenance(EXCHANGE, "Test", DAY, DEEP))
    plan = plan_target(DATA, parse(TARGET), PriceFile("Test", base.fetched_at, base.chaos_per_divine, prices), PlanSettings(recipe_starts=False, budget=Budget.in_states(100_000), methods=METHODS))
    return render_text(build_report(plan, DATA), None)


def blocks(text: str) -> dict[str, list[str]]:
    """The policy's blocks by their title line."""
    policy = text[text.index("\nStep ") : text.index("\nResult")]
    found: dict[str, list[str]] = {}
    for line in policy.strip("\n").splitlines():
        if line.startswith("Step "):
            found[line] = []
            title = line
        else:
            found[title].append(line)
    return found


def block(text: str, title: str) -> list[str]:
    (lines,) = [lines for head, lines in blocks(text).items() if head.split(": ", 1)[1].startswith(title)]
    return lines


def listed(lines: list[str]) -> list[str]:
    """The numbered lines of the step's list "Where the item goes"."""
    at = next(i for i, line in enumerate(lines) if line.startswith("  Where the item goes: "))
    return [line.strip() for line in lines[at + 1 :] if re.match(r"\s+\d+\. ", line)]


def test_after_an_exalted_orb_the_imprint_held_tells_the_restore_from_the_scouring_on_the_list(text):
    lines = block(text, "Exalted Orb")
    rows = listed(lines)
    restore = [row for row in rows if f"go to step {step_of(text, 'Restore')} " in row]
    assert len(restore) == 1 and KEPT in restore[0]  # the sign a player sees: the item holds an imprint
    scour = [row for row in rows if f"go to step {step_of(text, 'Start over on the same item')} " in row]
    assert len(scour) == 1 and scour[0].split(". ", 1)[1].startswith("anything else")  # below the imprint's line: the rest
    assert rows.index(restore[0]) < rows.index(scour[0])  # the list is read from the top
    for row in rows:  # one next step a line
        assert len(re.findall(r"go to step \d+|use it again|: done ", row)) == 1, row


def test_an_outcome_that_does_not_say_its_sign_names_the_lines_of_the_list_that_take_its_items(text):
    # the Regal Orb sends items a player cannot tell from the outcome's words to the Exalted Orb or to the restore (the R17 case)
    lines = block(text, "Regal Orb")
    rows = listed(lines)
    restore = step_of(text, "Restore")
    (outcome,) = [line for line in lines if re.match(rf"\s+[0-9.]+%  step {restore}: ", line)]
    named = [int(n) for n in re.search(r"\(which items: lines? ([\d, and]+) of the list below\)", outcome).group(1).replace(" and", ",").split(", ")]
    assert named and all(f"go to step {restore} " in rows[n - 1] for n in named)
    assert any(KEPT in rows[n - 1] for n in named)


def test_a_step_of_one_way_on_carries_no_list(text):
    assert not any(line.startswith("  Where the item goes") for line in block(text, "Start over on the same item"))
    assert all("which items" not in line for line in block(text, "Start over on the same item"))


def test_a_step_of_many_items_says_the_player_s_item_is_any_of_them_and_the_text_is_ascii(text):
    lines = block(text, "Exalted Orb")
    assert re.fullmatch(r"  the item: any of \d+ different items \(by their mods\); what they all share: .*", lines[0])
    assert lines[1] == "  (each chance below is the average over these items)"
    assert "items take this action" not in text and "mixture of theirs" not in text
    assert text.isascii()


def test_a_small_chance_is_written_out_never_in_e_notation():
    assert percent(3.317e-07) == "0.00003317%"
    assert percent(1e-07) == "0.00001%"
    assert percent(0.0004002) == "0.04002%"  # unchanged above 1e-6
    assert percent(-1e-17) == "0%" and percent(1e-300) == "under 0.0000000001%"  # float noise, an extreme chance
    step = ReportStep(11, "Exalted Orb", 2, "rare", outcomes=())
    assert _step_lines(step)[1].startswith("  the item: any of 2 different items")


def step_of(text: str, title: str) -> str:
    """The number of the step whose title starts with `title`."""
    (number,) = [head.split(":")[0].removeprefix("Step ") for head in blocks(text) if head.split(": ", 1)[1].startswith(title)]
    return number


def test_a_step_that_can_add_a_wanted_mod_says_the_chance_of_each_tier(text):
    # OR-31: the crafter on R17's step 11 found no tier the Exalted Orb added; the text says the page's tier line
    tiers = [line for line in block(text, "Exalted Orb") if line.startswith("  tier chances: ")]
    assert any(line.startswith("  tier chances: +#% to Chaos Resistance: T1 ") and "none " in line for line in tiers)
    assert not any(line.startswith("  tier chances") for line in block(text, "Start over on the same item"))
