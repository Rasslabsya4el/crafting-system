"""The short recipe is part of the plan's result (#2261, OR-62, OR-39, OR-40): searched once, in the run that makes the plan, and kept with it.

The planner's entry (`plan_target`) searches the recipe after the answer when the run's settings give it a share of the time limit
(`PlanSettings.recipe_share`), under the run's memory net, and keeps it (`Plan.recipe`: the recipe, or `NoShortRecipe` with its reason). The
plan file saves it with the plan; the `page` command prints what the plan holds and searches nothing. A plan saved before #2261 holds no
recipe: its page says so in one sentence, and `--search-recipe` asks for the search. Plans come from the planner's entry on the invented
two-mod amulet of `test_page_recipe_2094`.
"""

import math
from pathlib import Path

import pytest
from cli_support import price_file
from items_support import DATA
from test_cli_route_view import TWO_LEAVES, counted_in_states, run_command, stats_cache  # noqa: F401  (fixtures of the R12 command)

from crafting_system.budget import Budget
from crafting_system.cli import main
from crafting_system.cli import _route_recipe
from crafting_system.cli._plan_file import load_plan, save_plan
from crafting_system.cli._route_recipe import NO_RECIPE_TITLE
from crafting_system.config import RECIPE_TIME_SHARE, load_config
from crafting_system.planner import (
    RECIPE_NOT_KEPT,
    NoShortRecipe,
    PlanError,
    PlanSettings,
    ShortRecipe,
    check_recipe_share,
    held_recipe,
    plan_target,
    recipe_beside,
    recipe_seconds,
)
from crafting_system.planner import _recipe_search
from crafting_system.prices import PriceEntry
from crafting_system.targets import parse_target, start_price_key


def _inputs():
    target = parse_target(TWO_LEAVES, DATA, source="two.yaml")
    prices = price_file(start=None)
    prices.prices[start_price_key(DATA, target)] = PriceEntry(4.0, "trade-api")
    return target, prices


@pytest.fixture(scope="module")
def with_recipe():
    target, prices = _inputs()
    return plan_target(DATA, target, prices, PlanSettings(recipe_share=RECIPE_TIME_SHARE)), target


def _no_search(monkeypatch):
    """Make any recipe search fail the test: the page must print what the plan holds."""

    def searched(*args, **kwargs):
        raise AssertionError("the page searched a recipe")

    monkeypatch.setattr(_recipe_search, "find_recipe", searched)
    monkeypatch.setattr(_route_recipe, "recipe_beside", searched)


def _page(plan, target, tmp_path: Path, *extra: str) -> str:
    path = save_plan(tmp_path / "two.plan", plan, target, DATA, "two.yaml")
    out = tmp_path / "two.html"
    assert main(["page", str(path), "--out", str(out), *extra], data=DATA) == 0
    return out.read_text(encoding="utf-8")


# --- the planner's entry ---------------------------------------------------------------------------------------------------------


def test_a_run_given_a_recipe_share_keeps_the_recipe_the_search_finds_with_the_plan(with_recipe):
    plan, _ = with_recipe

    assert isinstance(plan.recipe, ShortRecipe)
    again = recipe_beside(plan)  # the search asked apart on the same plan: the same recipe
    assert isinstance(again, ShortRecipe)
    assert math.isclose(plan.recipe.mean, again.mean, rel_tol=1e-12)
    assert held_recipe(plan) is plan.recipe


def test_a_run_given_no_share_searches_no_recipe_and_the_plan_says_so(monkeypatch):
    target, prices = _inputs()
    _no_search(monkeypatch)

    plan = plan_target(DATA, target, prices)  # the planner's default: no recipe asked

    assert plan.recipe is None
    held = held_recipe(plan)
    assert isinstance(held, NoShortRecipe) and held.reason == RECIPE_NOT_KEPT
    assert math.isclose(held.plan_mean, float(plan.craft_mean + plan.start_price.chaos))


def test_a_search_the_run_gives_no_time_keeps_its_reason_with_the_plan():
    target, prices = _inputs()
    budget = Budget(aim_seconds=None, seconds=300.0, memory_mb=None, gap=0.0)

    plan = plan_target(DATA, target, prices, PlanSettings(budget=budget, recipe_share=1e-12))  # 3e-10 s: the search stops before a price

    assert isinstance(plan.recipe, NoShortRecipe) and plan.recipe.reason
    assert held_recipe(plan) is plan.recipe


def test_the_search_takes_its_share_of_the_first_time_limit_or_the_finders_own_budget_with_none():
    assert recipe_seconds(Budget(aim_seconds=60.0, seconds=600.0, memory_mb=4_096.0), 0.25) == 150.0
    assert recipe_seconds(Budget(aim_seconds=60.0, seconds=1_800.0, memory_mb=None), 0.1) == pytest.approx(180.0)
    assert recipe_seconds(None, 0.25) == _recipe_search.SECONDS
    assert recipe_seconds(Budget(aim_seconds=None, seconds=None, memory_mb=None), 0.25) == _recipe_search.SECONDS
    assert recipe_seconds(Budget.in_states(1_000), 0.25) == _recipe_search.SECONDS  # a run counted in states has no time net


@pytest.mark.parametrize("share", [0, -0.5, 1.5, math.nan, math.inf, True, "a quarter"])
def test_a_share_that_is_not_above_0_and_at_most_1_is_refused(share):
    with pytest.raises(PlanError, match="share of the time limit"):
        check_recipe_share(share)
    target, prices = _inputs()
    with pytest.raises(PlanError, match="share of the time limit"):  # refused before anything is planned
        plan_target(DATA, target, prices, PlanSettings(recipe_share=share))


def test_a_share_of_1_and_none_are_taken():
    check_recipe_share(1)
    check_recipe_share(None)


# --- the plan file and the page --------------------------------------------------------------------------------------------------


def test_the_plan_file_keeps_the_recipe(with_recipe, tmp_path: Path):
    plan, target = with_recipe

    loaded = load_plan(save_plan(tmp_path / "two.plan", plan, target, DATA, "two.yaml"), DATA)

    assert isinstance(loaded.plan.recipe, ShortRecipe) and loaded.plan.recipe == plan.recipe


def test_the_page_of_a_saved_plan_prints_its_recipe_and_searches_none(with_recipe, tmp_path: Path, monkeypatch):
    plan, target = with_recipe
    _no_search(monkeypatch)

    page = _page(plan, target, tmp_path)

    assert page.index('<section id="recipe">') < page.index('<section id="policy">')
    assert f"Price: {plan.recipe.mean:,.2f} c a craft, the start item included." in page


def test_the_page_of_a_plan_whose_search_found_none_says_the_searchs_reason_and_searches_none(with_recipe, tmp_path: Path, monkeypatch):
    plan, target = with_recipe
    from dataclasses import replace

    none = NoShortRecipe("the cheapest recipe found costs 9.00 c, 50.0% over the full plan", plan.recipe.plan_mean, searched=("round 1 of 4",))
    _no_search(monkeypatch)

    page = _page(replace(plan, recipe=none), target, tmp_path)

    assert f"<h2>{NO_RECIPE_TITLE}</h2>" in page
    assert f"No short recipe for this plan: {none.reason}. The full plan below is the plan to follow" in page
    assert "round 1 of 4" in page  # what the search did, as the run that made the plan said it


def test_a_plan_saved_before_the_recipe_was_kept_prints_at_once_with_one_sentence(with_recipe, tmp_path: Path, monkeypatch):
    plan, target = with_recipe
    from dataclasses import replace

    old = replace(plan)
    object.__delattr__(old, "recipe")  # a Plan pickled before #2261: no such field in its state, read back as the default
    assert old.recipe is None
    path = save_plan(tmp_path / "old.plan", old, target, DATA, "two.yaml")
    assert "recipe" not in vars(load_plan(path, DATA).plan)
    _no_search(monkeypatch)

    out = tmp_path / "old.html"
    assert main(["page", str(path), "--out", str(out)], data=DATA) == 0
    page = out.read_text(encoding="utf-8")

    assert f"<h2>{NO_RECIPE_TITLE}</h2>" in page
    assert f"No short recipe for this plan: {RECIPE_NOT_KEPT}. The full plan below is the plan to follow" in page


def test_the_search_is_asked_for_explicitly(with_recipe, tmp_path: Path):
    plan, target = with_recipe
    from dataclasses import replace

    old = replace(plan)
    object.__delattr__(old, "recipe")

    page = _page(old, target, tmp_path, "--search-recipe")

    assert f"Price: {plan.recipe.mean:,.2f} c a craft, the start item included." in page  # the search, run by the page, finds the same recipe
    assert RECIPE_NOT_KEPT not in page


# --- the settings and the plain command ------------------------------------------------------------------------------------------


def test_the_share_is_a_setting_of_the_machine(tmp_path: Path):
    assert load_config({}, project_root=tmp_path).recipe_time_share == RECIPE_TIME_SHARE == 0.25
    (tmp_path / "crafting.toml").write_text('[planner]\nrecipe_time_share = "none"\n')
    assert load_config({}, project_root=tmp_path).recipe_time_share is None
    (tmp_path / "crafting.toml").write_text("[planner]\nrecipe_time_share = 0.1\n")
    assert load_config({}, project_root=tmp_path).recipe_time_share == 0.1
    for bad in ("0", "1.5", "true"):
        (tmp_path / "crafting.toml").write_text(f"[planner]\nrecipe_time_share = {bad}\n")
        with pytest.raises(ValueError, match="recipe_time_share"):
            load_config({}, project_root=tmp_path)


def test_the_plain_command_saves_the_recipe_with_the_plan(tmp_path: Path, stats_cache, monkeypatch):  # noqa: F811
    saved = tmp_path / "r12.plan"
    code, _ = run_command(tmp_path, "--save-plan", str(saved), cache=stats_cache)
    assert code == 0

    plan = load_plan(saved, DATA).plan
    assert isinstance(plan.recipe, (ShortRecipe, NoShortRecipe))  # searched in the run, kept with the plan: the recipe or its reason
    _no_search(monkeypatch)
    out = tmp_path / "r12.html"
    assert main(["page", str(saved), "--out", str(out)], data=DATA) == 0
    assert RECIPE_NOT_KEPT not in out.read_text(encoding="utf-8")


def test_a_recipe_search_that_fails_keeps_the_plan_and_says_the_fault(monkeypatch):
    from crafting_system.planner import _recipe

    def broken(*args, **kwargs):
        raise KeyError("a mod the world does not know")

    monkeypatch.setattr(_recipe, "recipe_beside", broken)
    target, prices = _inputs()

    plan = plan_target(DATA, target, prices, PlanSettings(recipe_share=RECIPE_TIME_SHARE))

    assert isinstance(plan.recipe, NoShortRecipe)
    assert plan.recipe.reason.startswith("the search stopped on a fault of this code (KeyError(")
    assert math.isfinite(plan.craft_mean)  # the plan the run made is the answer all the same


def _asked(monkeypatch, raises: BaseException | None = None) -> list:
    """Replace the search by one that notes the memory net it was given (and raises `raises`, when given)."""
    from crafting_system.planner import _recipe

    nets: list = []

    def noted(plan, *args, memory_mb=None, **kwargs):
        nets.append(memory_mb)
        if raises is not None:
            raise raises
        return NoShortRecipe("noted", float(plan.craft_mean + plan.start_price.chaos))

    monkeypatch.setattr(_recipe, "recipe_beside", noted)
    return nets


def test_the_search_runs_under_the_runs_memory_net_or_the_machines_default_share_with_no_budget(monkeypatch):
    from crafting_system.budget import default_memory_mb

    target, prices = _inputs()
    nets = _asked(monkeypatch)

    plan_target(DATA, target, prices, PlanSettings(budget=Budget(aim_seconds=None, seconds=300.0, memory_mb=3_000.0), recipe_share=0.5))
    plan_target(DATA, target, prices, PlanSettings(recipe_share=0.5))  # no budget: the search's memory checks still have a net (#2274)

    assert nets == [3_000.0, default_memory_mb()]


def test_a_search_stopped_by_memory_says_the_memory_limit_not_a_fault(monkeypatch):
    from crafting_system.planner._recipe import MEMORY_RULE

    target, prices = _inputs()
    _asked(monkeypatch, MemoryError())

    plan = plan_target(DATA, target, prices, PlanSettings(budget=Budget(aim_seconds=None, seconds=300.0, memory_mb=3_000.0),
                                                          recipe_share=0.5))

    assert isinstance(plan.recipe, NoShortRecipe) and plan.recipe.rule == MEMORY_RULE
    assert plan.recipe.reason == "too large for the memory limit (3,000 MB)"


def test_an_approximate_answer_keeps_the_reason_it_has_no_recipe_and_searches_none(with_recipe, monkeypatch):
    import dataclasses

    from crafting_system.planner import _entry

    plan, _ = with_recipe
    nets = _asked(monkeypatch)

    kept = _entry._with_recipe(dataclasses.replace(plan, recipe=None, approximation="a coarser step"), 0.25, None)

    assert nets == []
    assert isinstance(kept.recipe, NoShortRecipe) and kept.recipe.reason == _entry.RECIPE_APPROXIMATE
