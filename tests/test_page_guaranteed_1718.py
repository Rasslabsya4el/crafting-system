"""A step says what the plan guarantees on every item it is used on, where its action needs it (#1718, OR-16, OR-46).

Readers called R13's and R04's Fracturing Orb steps illegal as written ("it needs 4 mods", one counted a 4-mod belt as 3), and R11's bench
craft ("is a suffix free?"), though the plan only sends items that meet the rule (the orb's legality, `actions/fracture.py` MIN_MODS;
the bench's free slot). The step's "What it does" now says it as a fact of the items that come there: the mods they hold and that none is
fractured (`FRACTURE_MET`), the bench's free slot (`BENCH_JOINED`), the free slot an Exalted Orb needs (`ROOM_FOR_ONE`). Said only where
it holds on every item the step is used on, known mod by mod.

The Exalted Orb through the planner's entry on the toy boots of `listing_support` (the plan of `test_page_one_item_tpage9`); the bench
craft on the hand-made belt of the route-view goldens; the Fracturing Orb on hand-made items (no small target plans one).
"""

import dataclasses
from types import SimpleNamespace

from test_cli_route_view import INPUTS, page_of
from items_support import DATA  # noqa: F401  (the fixture's data loads the rules the toy plans read)
from listing_support import prices, rare_toy

from crafting_system.actions.fracture import MIN_MODS
from crafting_system.cli import make_plan
from crafting_system.cli._route_view import BENCH_JOINED, FRACTURE_MET, ROOM_FOR_ONE, _View, route_input
from crafting_system.prices import PriceEntry
from crafting_system.targets import parse_target
from test_page_one_item_tpage9 import TARGET


def test_an_exalted_orb_step_says_every_item_that_comes_has_room_for_the_mod():
    data = rare_toy()
    aim = dataclasses.replace(parse_target(TARGET, data, source="toy-one-item.yaml"), actions=("chaos-orb", "exalted-orb", "annulment-orb"))
    priced = prices(None)
    extra = {name: PriceEntry(1.0, "fixture") for name in ("Exalted Orb", "Orb of Annulment", "Chaos Orb")}
    plan = make_plan(data, aim, dataclasses.replace(priced, prices={**priced.prices, **extra}))
    view = _View(route_input(plan), data, None, "", True)
    (exalt,) = [step for step in view.flow.steps if step.action is not None and step.action.label == "Exalted Orb"]
    assert all(sum(view._free_slots(state)) > 0 for state in exalt.states)  # the plan's guarantee, read off its items
    assert ROOM_FOR_ONE in view.does_lines(exalt)


def test_a_bench_craft_says_every_item_that_comes_has_the_free_slot_it_needs():
    page = page_of(INPUTS["bench"]())
    assert f"at the crafting bench, in a free prefix{BENCH_JOINED}" in page


def _fracture(*counts, fractured=False):
    """`_View.guaranteed_lines` on a Fracturing Orb step whose items hold `counts` mods each."""
    states = [SimpleNamespace(slots=(None,) * n, fractured=(("x",) if fractured else ())) for n in counts]
    fake = SimpleNamespace(reader=SimpleNamespace(tracked=True))
    return _View.guaranteed_lines(fake, SimpleNamespace(states=states), SimpleNamespace(label="Fracturing Orb"))


def test_the_page_s_minimum_is_the_orb_s():
    from crafting_system.cli._route_view import FRACTURE_MIN_MODS

    assert FRACTURE_MIN_MODS == MIN_MODS


def test_a_fracturing_orb_step_says_the_mods_its_items_hold_where_every_one_meets_the_rule():
    assert _fracture(4, 5, 6) == [FRACTURE_MET.format(held="4 to 6", need=4)]
    assert _fracture(4, 4) == ["Every item that comes here holds 4 mods (the orb needs at least 4) and no fractured mod."]
    assert _fracture(3, 5) == []  # an item the orb refuses: no guarantee is said
    assert _fracture(5, fractured=True) == []
