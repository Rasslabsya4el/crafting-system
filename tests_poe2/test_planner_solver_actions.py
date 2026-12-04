"""The PoE2 search hands the solver plain actions only (#1931): through `plan_target`, every action the walk yields is a
`crafting_system.solver.Action` with no `extra_inputs`, never a `VariantAction` or a `Peek`, and every kind of action the
`actions` package exports is among those walked.

The packed solve (`solver.pack_model`) refuses anything else with a `ValueError`, which would end `plan_target` in a raw exception,
not a `PlanRefused` (OR-13). The day the search yields one (an omen's choice, a reveal), or an action kind is added that this walk
does not reach, a test here fails, and that action needs the solver that takes it before it is offered.

Data and prices as `test_planner_rare_state.py`: the small rare target of item level 1, every action of the snapshot offered, the
Perfect and Corrupted essences and the Fracturing Orb (#2034) too, the base stated at 1 Exalted Orb.
"""

import inspect

from test_planner_entry import data  # noqa: F401 (data: the fixture)
from test_planner_rare import BASE, snapshot  # noqa: F401 (snapshot: the fixture)
from test_planner_rare_state import BOOTS, SMALL

from crafting_system import solver
from crafting_system_poe2 import actions as actions_module
from crafting_system_poe2.planner import entry as entry_module
from crafting_system_poe2.planner import offers_for, plan_target
from crafting_system_poe2.planner.offers import action_name


def exported_actions() -> set[type]:
    """Every kind of action the `actions` package exports (a class with `outcomes`), its base class aside."""
    found = {
        getattr(actions_module, name) for name in actions_module.__all__
        if inspect.isclass(getattr(actions_module, name)) and hasattr(getattr(actions_module, name), "outcomes")
    }  # fmt: skip
    found.discard(actions_module.Action)
    return found


def test_every_action_the_search_yields_to_the_solver_is_a_plain_action_with_no_extra_inputs(data, snapshot, monkeypatch):
    yielded = []
    packing = entry_module.pack_model

    class Recorded:
        def __init__(self, search):
            self.search = search

        def is_goal(self, state):
            return self.search.is_goal(state)

        def actions(self, state):
            for action in self.search.actions(state):
                assert type(action) is solver.Action and not action.extra_inputs, action  # before `pack_model` raises on it
                yielded.append(action)
                yield action

    def pack_model(search, starts):
        return packing(Recorded(search), starts)

    monkeypatch.setattr(entry_module, "pack_model", pack_model)
    plan = plan_target(
        SMALL, snapshot, data, base_price=BASE, replacing_essences=True, fracturing=True, desecration=True, price_bound=False
    )  # every offer walked, none left out by the price bound (#2047)

    assert plan.steps and len(yielded) > 1000

    walked = {move.action for move in {action.label for action in yielded} if not move.restart}
    offered = offers_for(data, BOOTS, snapshot, replacing_essences=True, fracturing=True, desecration=True).offered
    kinds = {type(offer.action) for offer in offered if action_name(data, offer.action) in walked}
    assert kinds == exported_actions()  # a new kind of action is walked here, or this fails until it is
    assert any(move.restart for move in {action.label for action in yielded})
