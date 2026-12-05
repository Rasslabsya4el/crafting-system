"""The short recipe's "start over" is the plan's own restart, at its price, and only where it can be used (#2154, OR-13, OR-59).

Before #2154 a plan with no restart offer (a given start item, never bought again) had its "start over" priced at the start price, 0 for a
given item: a recipe could print a free start over. On the invented worlds of `test_short_recipe` (one complication at a time, each mean
worked by hand): a given start whose reset is a 1 c orb prices the line at the orb; a start with no restart refuses the line; an item the
restart cannot be used on refuses it too; and the plan's own world (`plan_world`) of a given start with no restart has none.
"""

from __future__ import annotations

import json
import math

import pytest
from test_short_recipe import LIFE_PRESENT, roll_draft, roll_world

from crafting_system.planner import RECIPE_START_OVER, DraftLine, DraftStep, RecipeDraft, RecipeRefused, RecordedWorld, record_world, short_recipe

START_OVER = RECIPE_START_OVER


def over_draft() -> RecipeDraft:
    """'Roll' until Life shows, else start over; then 'Fix'."""
    return RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PRESENT,), 1),), START_OVER), DraftStep(1, "Fix", (), None)), 0)


def given_world(reset: float):
    """`roll_world` with a given start item (it costs nothing) whose reset is an orb of `reset` Chaos."""
    world = roll_world(start_price=0.0)
    world.restart_price = reset
    return world


def test_a_given_start_whose_reset_is_a_1_c_orb_prices_start_over_at_the_orb():
    # V = 1 + 1/4*2 + 1/2*(1 + V) -> V = 4; the start costs nothing
    r = short_recipe(given_world(1.0), over_draft())

    assert math.isclose(r.mean, 4.0)


def test_a_start_with_no_restart_refuses_a_start_over_line():
    with pytest.raises(RecipeRefused, match="no way to start it over"):
        short_recipe(given_world(math.inf), over_draft())


def test_an_item_the_restart_cannot_be_used_on_refuses_the_line():
    world = given_world(1.0)
    world.restarts_at = lambda state: state != "X"  # the junk item X keeps what the orb cannot wipe

    with pytest.raises(RecipeRefused, match="cannot be used on"):
        short_recipe(world, over_draft())


def test_a_recorded_world_keeps_where_the_restart_can_be_used_and_that_there_is_none():
    world = given_world(1.0)
    world.restarts_at = lambda state: state != "X"
    with pytest.raises(RecipeRefused, match="cannot be used on"):
        short_recipe(RecordedWorld(json.loads(json.dumps(record_world(world, roll_draft())))), over_draft())
    none = RecordedWorld(json.loads(json.dumps(record_world(given_world(math.inf), roll_draft()), allow_nan=False)))
    with pytest.raises(RecipeRefused, match="no way to start it over"):
        short_recipe(none, over_draft())


def test_the_plan_world_of_a_given_start_with_no_restart_has_no_start_over():
    import dataclasses

    from cli_support import R12
    from targets_support import DATA

    import crafting_system.cli  # noqa: F401 - names the presenter of plans
    from crafting_system.planner import PlanSettings, plan_target
    from crafting_system.planner._recipe_plan import PlanWorld
    from crafting_system.targets import StartKind, load_target
    import datetime

    from crafting_system.prices import PriceEntry, PriceFile
    from crafting_system.prices.provenance import EXCHANGE, Provenance

    entry = PriceEntry(1.0, "poe.ninja", None, None, Provenance(EXCHANGE, "Test", "2026-10-30", 1e9))
    prices = PriceFile("Test", datetime.datetime(2026, 10, 30, tzinfo=datetime.UTC), 300.0, {"Orb of Scouring": entry})
    r12 = dataclasses.replace(load_target(R12, DATA), start=StartKind.GIVEN)  # a Rare start: no orb gives it back
    plan = plan_target(DATA, r12, prices, PlanSettings(recipe_starts=False, methods=("chaos-orb",)))
    world = PlanWorld(plan)

    assert plan.start_price.given and math.isinf(world.restart_price) and not world.restarts_at(plan.start)


def test_the_search_on_a_world_with_no_start_over_finds_a_recipe_with_no_start_over_line():
    """`twin_world` (`test_short_recipe_search`) with a given start and no restart: rolling again on both look-alikes, V = 1 + 9/10 V = 10."""
    from test_short_recipe_search import twin_world

    from crafting_system.planner import ShortRecipe, recipe_beside

    world = twin_world()
    world.start_price, world.restart_price, world.plan_mean = 0.0, math.inf, 6.0

    r = recipe_beside(world, max_over=1.0)

    assert isinstance(r, ShortRecipe) and math.isclose(r.mean, 10.0)
    assert r.start_over is None
    assert all(c.to != START_OVER for st in r.steps for c in st.catches)
    assert all(st.otherwise is None or st.otherwise.to != START_OVER for st in r.steps)
