"""The short recipe on the plain command's page and in the benchmark's record (#2196, OR-62, OR-59, OR-39).

The planner's entry searches the short recipe once, after the plan, and keeps it with the plan (`Plan.recipe`, #2261). The plain planning
command now asks for it on every run (the setting `recipe_time_share`, a setting of the machine) and its page opens with it, as the `page`
command's page of the same plan does; the page stage itself searches nothing. The setting's "none" searches none and the page is the full
plan alone. The benchmark's site plan (`--net`, the plan a user gets) carries the recipe the same way and its entry records it (found or
why not, its steps and its price beside the full plan's); the guided plan of a run with no net searches none. The world is the fixture R12.
"""

import re
from pathlib import Path

import pytest
from cli_support import price_file, read_json
from test_cli_benchmark import entry_of, run_benchmark
from test_cli_route_view import R12, TODAY, counted_in_states, run_command, stats_cache  # noqa: F401  (fixtures of the R12 command)
from items_support import DATA

import crafting_system.cli._benchmark as benchmark_module
from crafting_system.cli import _route_recipe, main
from crafting_system.cli._plan_file import load_plan
from crafting_system.config import RECIPE_TIME_SHARE
from crafting_system.planner import NoShortRecipe, ShortRecipe
from crafting_system.planner import _recipe_search

PAGE = "r12-lightning-amulet.route.html"


def _recipe_block(html: str) -> str:
    found = re.search(r'<section id="recipe">.*?</section>', html, re.S)
    assert found is not None, "the page opens with no recipe block"
    return found.group(0)


def _page_never_searches(monkeypatch):
    def searched(*args, **kwargs):
        raise AssertionError("the page searched a recipe: it must draw the one the plan holds")

    monkeypatch.setattr(_route_recipe, "recipe_beside", searched)


def test_the_plain_command_s_page_opens_with_the_recipe_the_plan_holds_as_the_page_command_draws_it(tmp_path, stats_cache, monkeypatch):  # noqa: F811
    _page_never_searches(monkeypatch)  # the search ran in the planner's entry, inside the plan's run; the page only draws it
    saved = tmp_path / "r12.plan"
    code, out = run_command(tmp_path, "--save-plan", str(saved), cache=stats_cache)
    assert code == 0

    plain = (out.parent / PAGE).read_text(encoding="utf-8")
    plan = load_plan(saved, DATA).plan
    assert isinstance(plan.recipe, (ShortRecipe, NoShortRecipe))
    block = _recipe_block(plain)
    assert plain.index('<section id="recipe">') < plain.index('id="policy"')  # the recipe first, the full plan below it

    again = tmp_path / "again.html"
    assert main(["page", str(saved), "--out", str(again)], data=DATA, env={"CRAFTING_CACHE_DIR": str(stats_cache)}) == 0
    assert block == _recipe_block(again.read_text(encoding="utf-8"))  # one recipe, worded once, whichever command draws the page


def test_the_plain_command_s_page_of_the_fixture_r12_opens_with_its_two_step_recipe(tmp_path, stats_cache):  # noqa: F811
    code, out = run_command(tmp_path, cache=stats_cache)
    assert code == 0

    block = _recipe_block((out.parent / PAGE).read_text(encoding="utf-8"))
    # the toy amulet: the drawn listing's check (#656: a bought fractured Rare comes with other mods, OR-43), then one Harvest reforge until
    # both mods sit (the plan itself, so 0% dearer)
    assert "<h2>Short recipe: 2 steps" in block


def test_a_machine_whose_setting_searches_no_recipe_gets_the_full_plan_alone(tmp_path, stats_cache, monkeypatch):  # noqa: F811
    def searched(*args, **kwargs):
        raise AssertionError("a recipe was searched with the setting 'none'")

    monkeypatch.setattr(_recipe_search, "find_recipe", searched)
    config = tmp_path / "crafting.toml"
    config.write_text('[planner]\nrecipe_time_share = "none"\n', encoding="utf-8")
    out = tmp_path / "out" / "policy.json"
    env = {"CRAFTING_CACHE_DIR": str(stats_cache), "CRAFTING_CONFIG": str(config)}
    assert main([str(R12), "--json", str(out)], data=DATA, prices=price_file(), env=env, today=TODAY) == 0

    html = (out.parent / PAGE).read_text(encoding="utf-8")
    assert '<section id="recipe">' not in html and 'id="policy"' in html


def test_the_benchmark_s_site_plan_records_its_recipe_and_the_guided_plan_searches_none(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(benchmark_module, "BENCHMARKS", benchmark_module.BENCHMARKS[:1])
    seen = []
    real = benchmark_module.plan_target

    def plan_target(data, target, prices, settings):
        plan = real(data, target, prices, settings)
        seen.append((settings.recipe_share, plan.recipe))
        return plan

    monkeypatch.setattr(benchmark_module, "plan_target", plan_target)

    code, path = run_benchmark(tmp_path / "site", "--net")
    assert code == 0
    ((share, recipe),) = seen
    assert share == RECIPE_TIME_SHARE and isinstance(recipe, ShortRecipe)
    entry = entry_of(read_json(path))
    assert entry["recipe"] == {
        "found": True, "reason": None, "plan_mean": pytest.approx(recipe.plan_mean), "steps": len(recipe.steps),
        "mean": pytest.approx(recipe.mean), "over_plan": pytest.approx(recipe.mean / recipe.plan_mean - 1.0),
    }  # fmt: skip
    assert f"  short recipe {len(recipe.steps)} step(s), mean " in capsys.readouterr().out

    seen.clear()
    code, path = run_benchmark(tmp_path / "guided")
    assert code == 0
    assert seen == [(None, None)] and entry_of(read_json(path))["recipe"] is None  # no net: the guided plan, no user's, searches none


def test_the_benchmark_records_why_a_plan_has_no_recipe():
    entry = benchmark_module.recipe_entry(NoShortRecipe("too large for the memory limit (6,144 MB)", 120.0, "memory"))
    assert entry == {"found": False, "reason": "too large for the memory limit (6,144 MB)", "plan_mean": 120.0, "steps": None, "mean": None, "over_plan": None}
    assert benchmark_module._recipe_summary(entry) == "  short recipe none: too large for the memory limit (6,144 MB)"
    assert benchmark_module.recipe_entry(None) is None


def test_a_fault_in_wording_the_recipe_keeps_the_plain_command_s_page_without_it_and_says_so(tmp_path, stats_cache, monkeypatch, capsys):  # noqa: F811
    from crafting_system.cli import _main

    def broken(*args, **kwargs):
        raise KeyError("a field the wording reads")

    monkeypatch.setattr(_main, "page_recipe", broken)
    code, out = run_command(tmp_path, cache=stats_cache)

    assert code == 0
    html = (out.parent / PAGE).read_text(encoding="utf-8")
    assert '<section id="recipe">' not in html and 'id="policy"' in html  # the full plan's page, as with no recipe
    assert f"{_main.RECIPE_NOT_DRAWN}: KeyError(" in capsys.readouterr().err


def test_a_recorded_page_writes_the_recipe_s_left_out_lists_without_their_labels_as_the_full_plan_s(tmp_path, stats_cache):  # noqa: F811
    from catalog_lists_support import FIXTURE_WORLD, LIST, page_without

    code, out = run_command(tmp_path, cache=stats_cache)
    assert code == 0
    html = page_without((out.parent / PAGE).read_text(encoding="utf-8"), FIXTURE_WORLD)

    block = _recipe_block(html)
    assert f"- This action has no price: {LIST}." in block and "Veiled Exalted Orb" not in block  # every new method would change it (#1277)
    assert block.count("- This action has no price: ") == 1  # a line that reads as an earlier one is left out, as in the full plan's list
