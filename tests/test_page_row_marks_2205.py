"""#2205: a step's list rows carry a mark of their own ("Row 4."), never a bare number a player reads as a step's.

The rule, with no craft named: a row of a step's list is marked "Row N." and every place of the page that names a row says "row N" (the
failure lines, "Result of row N" on the item cards). Before, the rows read "4. ... go to step 4": one number twice, the row and the step.

The case, through the planner's entry: invented boots holding the one explicit asked (Fire Resistance) and asking an Eldritch implicit,
planned with the Embers, Ichors and the Orb of Conflict (a few seconds): its steps have lists. Rules: OR-15, OR-46.
"""

import re
from pathlib import Path

import pytest
from abstraction_support import real_game_data

from crafting_system.cli._report import build_report
from crafting_system.cli._route_view import build_section, route_input, route_page
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.prices import load_price_file
from crafting_system.targets import load_target

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / "tests" / "fixtures" / "prices" / "routes-allflame-2026-07-31.json"
TARGET = f"""
base: Velour Boots
item_level: 100
influence: []
requirements:
  - family: FireResistance
    min_tier: 2
implicits:
  - stat: "#% chance to Avoid being Shocked"
    min_roll: 40
start_item:
  rarity: rare
  mods:
    - mod: FireResist7
      values: [43]
start: given
price_file: {PRICES.as_posix()}
"""


@pytest.fixture(scope="module")
def plan(tmp_path_factory):
    data = real_game_data()
    path = tmp_path_factory.mktemp("t2205") / "boots.yaml"
    path.write_text(TARGET, encoding="utf-8")
    settings = PlanSettings(recipe_starts=False, solver="envelope", methods=("eldritch-implicit-currency", "orb-of-conflict"))
    return data, plan_target(data, load_target(path, data), load_price_file(PRICES), settings)


def test_every_row_of_a_step_s_list_is_marked_as_a_row(plan):
    data, made = plan
    section = build_section(route_input(made), data)
    rows = [line.text for row in section.rows for field in (row.player or row.fields) for line in field.lines if re.search(r": (go to step|use it again|done)", line.text)]
    rows = [text for text in rows if re.match(r"(Row )?\d+\. ", text)]
    assert rows, "the plan's steps have lists"
    assert all(re.match(r"Row \d+\. ", text) for text in rows), rows


def test_no_list_row_or_card_caption_names_a_row_by_a_bare_number(plan):
    data, made = plan
    page = route_page(build_report(made, data), data)
    assert re.search(r"Row \d+\. ", page)
    assert not re.search(r">\d+\. [^<]*: (go to step|use it again)", page)
    assert not re.search(r"Result \d", page) and "Result of row 1" in page
