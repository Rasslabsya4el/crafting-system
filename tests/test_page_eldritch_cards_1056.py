"""#1056 (cards part): an item card after a step says the Eldritch implicits its items hold.

The rule, with no craft named: where the plan keeps the Eldritch pair of an item (an Ember, an Ichor or an Orb of Conflict is offered, or
the target asks an Eldritch implicit), a card says each side's implicit as its items hold it: the wanted implicit with the grade and roll
asked where every item holds it; the same, "a lower grade or roll than asked", where every item holds it below; else "a Searing Exarch
implicit" (or Eater of Worlds) with its grade, "or none" where some hold none. The base's own implicit shows only where no item holds an
Eldritch one (it takes the base's place), with a note where some do. Before, every card but the target's drew the base's implicit alone,
and an Ember step's cards could not show what the step plays for.

The case, through the planner's entry: `research/835/r03-implicits.yaml` (#835), boots that hold every explicit asked and want the
Searing Exarch implicit "#% chance to Avoid being Shocked" at 40 or more, planned with the Embers and Ichors only and the committed
snapshot of the heavy routes (about a second). Rules: OR-13, OR-31, OR-46. The miss line's words ("the page cannot say what tells these
apart") are `cli/_route_view.py`'s, another lane's.
"""

import re
from pathlib import Path

import pytest
from abstraction_support import real_game_data

from crafting_system.abstraction import CompressedState, Flags, ImplicitSide, Status
from crafting_system.cli._route_card import _grades, _state_implicits
from crafting_system.cli._route_view import build_section, route_input
from crafting_system.items import Rarity
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.prices import load_price_file
from crafting_system.targets import load_target

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "research" / "835" / "r03-implicits.yaml"
PRICES = ROOT / "tests" / "fixtures" / "prices" / "routes-allflame-2026-07-31.json"
WANTED = "#% chance to Avoid being Shocked"
EXARCH = "searing exarch"


@pytest.fixture(scope="module")
def data():
    return real_game_data()


@pytest.fixture(scope="module")
def section(data):
    plan = plan_target(data, load_target(TARGET, data), load_price_file(PRICES), PlanSettings(recipe_starts=False, solver="envelope", methods=("eldritch-implicit-currency",)))
    return build_section(route_input(plan), data)


def _cards(row):
    yield row.after
    for outcome in row.outcomes:
        if outcome.card is not None:
            yield outcome.card
        yield from (look.card for look in outcome.looks)


def test_an_ember_step_s_cards_say_the_implicit_its_items_hold(section):
    embers = [row for row in section.rows if "Eldritch Ember" in row.title]
    assert embers
    implicits = [slot for row in embers for card in _cards(row) for slot in card.implicits]
    wanted = [slot for slot in implicits if slot.text == WANTED]
    assert wanted and all(slot.marks == (EXARCH,) and slot.tone == "wanted" and re.fullmatch(r"grade \d \(\w+\), roll 40 or more", slot.note) for slot in wanted)
    others = [slot for slot in implicits if slot.text != WANTED]
    assert others and all(slot.text.startswith("a Searing Exarch implicit") and slot.note.startswith("grade ") for slot in others)


def _state(grades: tuple[int, int], status: Status) -> CompressedState:
    sides = tuple(ImplicitSide(grade, (status if grade else Status.ABSENT,)) for grade in grades)
    return CompressedState(Flags(Rarity.RARE, False, frozenset()), (), (), (), sides)


class _Abstraction:
    def __init__(self, data, wish):
        from types import SimpleNamespace

        self.base_id = "Metadata/Items/Armours/Boots/BootsDex11"  # Velour Boots: no implicit of its own
        self.goal = SimpleNamespace(implicits=(wish,))


def test_the_implicit_of_each_side_is_said_by_what_every_item_holds(data):
    from crafting_system.abstraction import ImplicitWanted

    ids = frozenset(mod_id for mod_id in data.mods if mod_id.startswith("AvoidShockEldritchImplicit") and "Presence" not in mod_id)
    ab = _Abstraction(data, ImplicitWanted(ids, None, (40,)))
    held = _state_implicits(data, ab, [_state((3, 0), Status.PASSING)] * 2)
    assert [(slot.text, slot.marks) for slot in held] == [(WANTED, (EXARCH,))]
    below = _state_implicits(data, ab, [_state((3, 0), Status.BELOW)])
    assert below[0].note == "grade 3 (Grand), a lower grade or roll than asked"
    mixed = _state_implicits(data, ab, [_state((3, 0), Status.PASSING), _state((0, 0), Status.ABSENT), _state((2, 0), Status.ABSENT)])
    assert [(slot.text, slot.note) for slot in mixed] == [("a Searing Exarch implicit or none", "grade 2 or 3 (Greater or Grand)")]
    assert _state_implicits(data, ab, [_state((0, 0), Status.ABSENT)]) == ()  # Velour Boots have no implicit of their own
    assert _grades([4]) == "grade 4 (Exceptional)"
    assert _grades([2, 3]) == "grade 2 or 3 (Greater or Grand)"
    assert _grades([4, 5, 6]) == "grade 4 to 6 (Exceptional to Perfect)"
    assert _grades([2, 4, 6]) == "grade 2 or 4 or 6 (Greater or Exceptional or Perfect)"
    eater = _state_implicits(data, ab, [_state((0, 2), Status.ABSENT), _state((0, 0), Status.ABSENT)])
    assert [(slot.text, slot.marks, slot.note) for slot in eater] == [("an Eater of Worlds implicit or none", ("eater of worlds",), "grade 2 (Greater)")]


def test_a_base_implicit_shows_only_where_no_item_holds_an_eldritch_one_with_a_note_where_some_do(data):
    from types import SimpleNamespace

    from crafting_system.abstraction import ImplicitWanted

    base_id = next(base for base, item in data.base_items.items() if item.name == "Two-Toned Boots")  # an implicit of its own
    ids = frozenset(mod_id for mod_id in data.mods if mod_id.startswith("AvoidShockEldritchImplicit") and "Presence" not in mod_id)
    ab = SimpleNamespace(base_id=base_id, goal=SimpleNamespace(implicits=(ImplicitWanted(ids, None, (40,)),)))
    none = _state_implicits(data, ab, [_state((0, 0), Status.ABSENT)])
    assert none and all(slot.tone == "implicit" and not slot.marks for slot in none)
    some = _state_implicits(data, ab, [_state((0, 0), Status.ABSENT), _state((3, 0), Status.PASSING)])
    assert [slot.note for slot in some[:-1]] == ["unless an Eldritch implicit takes its place"] * len(none)
    assert some[-1].text == "a Searing Exarch implicit or none"
    every = _state_implicits(data, ab, [_state((3, 0), Status.PASSING)])
    assert [(slot.text, slot.marks) for slot in every] == [(WANTED, (EXARCH,))]


def test_the_page_lint_reads_the_new_notes_as_notes():
    from oracle.page_lint import _NOTE_OK

    for note in ("grade 3 (Grand), roll 40 or more", "grade 3 (Grand), a lower grade or roll than asked", "unless an Eldritch implicit takes its place", "T1, roll 6 or more"):
        assert _NOTE_OK.match(note), note
