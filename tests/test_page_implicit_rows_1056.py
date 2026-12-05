"""#1056 (the miss line): a step's list rows name the Eldritch implicit that parts its items.

The rule, with no craft named: where the plan keeps the Eldritch pair of an item, what a player sees of it is a trait of the item like a
mod (`_View._traits`): each side's grade (0 for none), and each implicit the target asks of a side, held as asked or below it. A step's
rows then part its items by them, in the cards' words (`implicit_row_words`, `cli/_route_card.py`): the wish as the target's card says it,
"a lower grade or roll than asked", "an Eater of Worlds implicit · grade 4 to 6 (Exceptional to Perfect)". Before, the traits held no implicit, so every Ember,
Ichor and Orb of Conflict step whose items go on different ways read "the page cannot say what tells these apart".

The case, through the planner's entry: invented boots that hold the one explicit asked (Fire Resistance) and want the Searing Exarch
implicit "#% chance to Avoid being Shocked" at 40 or more, planned with the Embers, Ichors and the Orb of Conflict and the committed
snapshot of the heavy routes (a few seconds). Rules: OR-13, OR-31, OR-46.
"""

from pathlib import Path

import numpy as np
import pytest
from abstraction_support import real_game_data

from crafting_system.cli._report import build_report
from crafting_system.cli._route_card import implicit_row_words
from crafting_system.cli._route_view import ALIKE_WORDS, _conditions, build_section, route_input, route_page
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
WANTED = "#% chance to Avoid being Shocked"


@pytest.fixture(scope="module")
def data():
    return real_game_data()


@pytest.fixture(scope="module")
def plan(data, tmp_path_factory):
    path = tmp_path_factory.mktemp("t1056") / "boots.yaml"
    path.write_text(TARGET, encoding="utf-8")
    settings = PlanSettings(recipe_starts=False, solver="envelope", methods=("eldritch-implicit-currency", "orb-of-conflict"))
    return plan_target(data, load_target(path, data), load_price_file(PRICES), settings)


def test_no_eldritch_step_says_it_cannot_tell_its_items_apart(plan, data):
    page = route_page(build_report(plan, data), data)
    assert "Eldritch Ember" in page and "Orb of Conflict" in page
    assert ALIKE_WORDS not in page


def test_the_rows_of_an_ember_and_a_conflict_step_name_the_implicit(plan, data):
    section = build_section(route_input(plan), data)
    rows = {row.title: [(outcome.words, outcome.place) for outcome in row.outcomes] for row in section.rows}
    ember = next(said for title, said in rows.items() if "Eldritch Ember" in title)
    assert ember[0] == (f"no {WANTED} implicit of any grade or roll", "use it again")
    assert ember[1][0] == "an Eater of Worlds implicit · grade 4 to 6 (Exceptional to Perfect)" and ember[1][1].startswith("go to step")
    assert ember[-1][0] == ""  # anything else: the wish below the roll asked, and no Eater implicit (the Ichor's step)
    conflict = rows["Orb of Conflict"]
    assert [words for words, _ in conflict] == [
        "it has every mod the target asks",
        "a Searing Exarch implicit · grade 1 (Lesser)",
        "an Eater of Worlds implicit · grade 3 to 6 (Grand to Perfect)",
        "",
    ]
    assert all(ALIKE_WORDS not in place for said in rows.values() for _, place in said)


def test_an_eldritch_side_s_grades_are_said_one_at_a_time_then_as_ranges(data):
    noun = lambda key: implicit_row_words(data, None, key[1], "side", key[2])  # noqa: E731
    said = [(sign, words, test.tolist()) for sign, words, test in _conditions(("eldritch", 1), np.array([0, 4, 6]), noun)]
    assert said == [
        ("without", "an Eater of Worlds implicit", [True, False, False]),
        ("with", "an Eater of Worlds implicit · grade 4 (Exceptional)", [False, True, False]),
        ("with", "an Eater of Worlds implicit · grade 6 (Perfect)", [False, False, True]),
        ("with", "an Eater of Worlds implicit · grade 4 or 6 (Exceptional or Perfect)", [False, True, True]),
        ("with", "an Eater of Worlds implicit · grade 6 (Perfect)", [False, False, True]),
        ("with", "an Eater of Worlds implicit or none · grade 4 (Exceptional)", [True, True, False]),
    ]


def test_a_wished_implicit_is_said_as_the_target_card_says_it(data, plan):
    wish = plan.abstraction.goal.implicits[0]
    assert implicit_row_words(data, wish, 0, "met") == f"{WANTED} · roll 40 or more"
    assert implicit_row_words(data, wish, 0, "below") == f"{WANTED} · a lower grade or roll than asked"


def test_a_wish_both_sides_can_hold_is_said_with_its_side(data):
    """A wish whose mods sit on both Eldritch sides (AllDamage on gloves) is two traits, one per side: each row names the side, else the
    two read alike and the table kept one (checker on #1056)."""
    from types import SimpleNamespace

    from crafting_system.abstraction import ImplicitWanted
    from crafting_system.cli._route_card import eldritch_wishes
    from crafting_system.cli._route_view import _View

    ids = frozenset(mod_id for mod_id, mod in data.mods.items() if "AllDamage" in mod.families and "Eldritch" in mod_id)
    view = SimpleNamespace(data=data, ab=SimpleNamespace(goal=SimpleNamespace(implicits=(ImplicitWanted(ids, None, ()),))))
    view._eldritch_wishes = eldritch_wishes(data, view.ab)
    assert [at for at, _, _ in view._eldritch_wishes] == [0, 1]
    said = [_View._noun(view, ("implicit", at, 0)) for at in (0, 1)]
    assert said[0] != said[1] and "(searing exarch)" in said[0] and "(eater of worlds)" in said[1]
