"""The block against the guide never takes the page down: a failure of the guide's pricing is said, not raised (#1699).

R05's saved plan of tmeas9 (main 7e8dc85a, made before the finish steps of #1234 kept their chain) loads with its catalyst finish's `law`
at the field's default, empty: pricing the guide's route on it hung the finish after the goals and `with_finish_chain` read `law[0]`, an
IndexError through `reference_beside`, and the page was not built. The plan of t1234/R05, saved with the chain, builds.

* A finish step with no chain is a stated error (`FinishChainMissing`), not an IndexError.
* A plan shaped like tmeas9's (a catalyst finish with no chain), hand-built from R12's small plan: the page builds, and its block says the
  guide's route is not compared and why. Where the route file records a figure (R17, a failure planted in the pricing) the block says that
  figure as recorded beside the reason.
* The memory net met while the guide is priced, and a route the model cannot price, are said the same way, each with its own reason.
"""

from __future__ import annotations

import dataclasses
from fractions import Fraction

import pytest
from test_page_guide_block_1584 import PRICES, R12, R17, REFORGE, ROOT, _block, _page

from crafting_system.budget import MEMORY, Binding, BudgetExceeded
from crafting_system.cli import _reference_guide, make_plan, reference_beside
from crafting_system.cli._route import RouteError, recorded_cost_of
from crafting_system.items import CatalystType
from crafting_system.planner._finish_steps import FinishChainMissing, with_finish_chain
from crafting_system.planner._quality_finish import QualityFinish
from crafting_system.prices import load_price_file
from crafting_system.targets import QualityRequirement, load_target

CLASSIC_OFFERS = True  # tests/conftest.py: this module plans a part of a real route (#886)


@pytest.fixture(scope="module")
def data():
    from abstraction_support import real_game_data

    return real_game_data()


@pytest.fixture(scope="module")
def r12(data):
    target = load_target(R12, data)
    return target, make_plan(data, target, load_price_file(PRICES), methods=(REFORGE,))


def hollow(plan, finish: QualityFinish | None = None):
    """`plan` as tmeas9's R05 loads: a catalyst finish whose chain is empty (a `QualityFinish` saved before it had one)."""
    if finish is None:
        finish = QualityFinish(QualityRequirement(CatalystType.INTRINSIC, 20), 0, plan.offers[0], Fraction(10), (), ())
    assert finish.catalyst is not None
    return dataclasses.replace(plan, quality_finish=dataclasses.replace(finish, law=()))


def test_a_finish_with_no_chain_is_a_stated_error(r12):
    _, plan = r12
    (step,) = hollow(plan).finish_steps
    with pytest.raises(FinishChainMissing, match="holds no chain"):
        with_finish_chain({}, lambda state: True, (step,))


def test_a_plan_whose_finish_has_no_chain_gets_its_page_and_the_block_says_why(data, r12, tmp_path):
    target, plan = r12
    broken = hollow(plan)
    beside = reference_beside(data, broken, target)
    assert beside is not None and beside.refused == _reference_guide.OLD_PLAN and beside.cost() == (None, False)

    page, _ = _page(data, broken, target, "r12-hollow", tmp_path)

    assert _block(page) == [f"not compared with the guide's route: {_reference_guide.OLD_PLAN}"]


def test_a_recorded_figure_is_said_beside_the_reason(data, tmp_path, monkeypatch):
    target = load_target(R17, data)
    part = dataclasses.replace(target, requirements=target.requirements[:1])
    plan = make_plan(data, part, load_price_file(PRICES), methods=("Orb of Transmutation", "Orb of Alteration", "Intrinsic Catalyst"))

    def fails(*args, **kwargs):  # R17's guide is priced on its own plan, which holds its chain: the failure is planted
        raise IndexError("tuple index out of range")

    monkeypatch.setattr(_reference_guide, "_priced", fails)
    beside = reference_beside(data, plan, target)
    assert beside is not None and beside.refused == _reference_guide.FAILED
    assert beside.cost() == (recorded_cost_of(ROOT / "examples" / "routes" / "r17-lightning-talisman.yaml"), True)

    page, words = _page(data, plan, target, "r17-refused", tmp_path)

    (line,) = _block(page)
    assert f"the figure its file records; not priced on this plan: {_reference_guide.FAILED}" in line, line


@pytest.mark.parametrize(("raised", "why"), [(BudgetExceeded(Binding("the guide's pricing", MEMORY, 12_288.0, 12_300.0, "the plan in hand")), _reference_guide.NET_MET), (RouteError("no such step"), _reference_guide.NOT_PRICED)])
def test_the_memory_net_and_an_unpriced_route_are_said_with_their_reason(data, r12, monkeypatch, raised, why):
    target, plan = r12

    def refuse(*args, **kwargs):
        raise raised

    monkeypatch.setattr(_reference_guide, "_priced", refuse)
    beside = reference_beside(data, plan, target)
    assert beside is not None and beside.refused == why and beside.cost() == (None, False)
