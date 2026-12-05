"""The route page opens with the short recipe (#2094, #1816 point 3; the owner's «Короткий + полный» of 2026-11-30, OR-62).

Where the planner gives a short recipe beside the plan, the page the `page` command writes opens with it, says its price beside the full
plan's, and keeps the full plan, complete, in a closed element below it; where the planner gives none, the page opens with one sentence that
says so and the full plan stays open. The plan comes from the planner's one entry (`plan_target`) on an invented two-mod amulet; the recipe
is the one the plan holds, searched in that run (#2261), or the planner's `recipe_beside`, which the page asks with `--recipe-seconds` or a draft.
"""

import re
from pathlib import Path

import pytest
from cli_support import price_file
from items_support import DATA
from catalog_lists_support import FIXTURE_WORLD
from route_view_support import assert_golden
from test_cli_route_view import TWO_LEAVES, counted_in_states, run_command, stats_cache  # noqa: F401  (fixtures of the stored R12 page)

from crafting_system.cli import main
from crafting_system.cli._plan_file import save_plan
from crafting_system.cli._report import build_report
from crafting_system.cli._route_recipe import FULL_PLAN_TITLE, NO_RECIPE_TITLE, TRADE_WORDS, WHERE_FULL, drafted_words, recipe_view
from crafting_system.cli._route_view import route_page
from crafting_system.config import load_config
from crafting_system.planner import NoShortRecipe, PlanSettings, RecipeDraft, ShortRecipe, plan_target, recipe_beside
from crafting_system.prices import PriceEntry
from crafting_system.targets import buy_spec_of, parse_target, start_price_key


@pytest.fixture(scope="module")
def planned():
    target = parse_target(TWO_LEAVES, DATA, source="two.yaml")
    prices = price_file(start=None)
    prices.prices[start_price_key(DATA, target)] = PriceEntry(4.0, "trade-api")
    return plan_target(DATA, target, prices, PlanSettings(recipe_share=0.25)), target  # the recipe searched with the plan and kept (#2261)


def _policy_section(page: str) -> str:
    """The full plan's section of a page, whole."""
    return re.search(r'<section id="policy">.*?</section>(?=\n|<|$)', page, re.S).group(0)


def _old_page(plan, target) -> str:
    """The page as it was before #2094: no recipe asked."""
    return route_page(build_report(plan, DATA), DATA, buy_spec=buy_spec_of(DATA, target), cache_dir=load_config().cache_dir)


def _written(planned, tmp_path: Path, *extra: str) -> str:
    plan, target = planned
    path = save_plan(tmp_path / "two.plan", plan, target, DATA, "two.yaml")
    out = tmp_path / "two.html"
    assert main(["page", str(path), "--out", str(out), *extra], data=DATA) == 0
    return out.read_text(encoding="utf-8")


def test_a_plan_with_a_short_recipe_opens_with_it_and_its_price_beside_the_full_plans(planned, tmp_path: Path):
    plan, target = planned
    recipe = recipe_beside(plan)
    assert isinstance(recipe, ShortRecipe)  # the planner's answer on this target: the page must show it

    page = _written(planned, tmp_path)

    assert page.index('<section id="recipe">') < page.index('<section id="policy">')
    assert re.search(r"<h2>Short recipe: \d+ steps?", page)
    price = f"Price: {recipe.mean:,.2f} c a craft, the start item included."
    assert price in page
    if recipe.over_plan > 0.0005:  # the price of simplicity, said against the full plan's cost
        assert f"The full plan costs {recipe.plan_mean:,.2f} c: this recipe is" in page and "the price of a recipe this short" in page
    else:
        assert f"the same as the full plan ({recipe.plan_mean:,.2f} c)" in page
    assert page.index(price) < page.index("In short")  # the recipe's price is read before the full plan's
    assert page.index(WHERE_FULL) < page.index('<details id="full-plan">')  # where the full plan is, and that its numbers are its own
    buy = re.search(r'<div class="rp"><div>Buy: [^<]*</div><div><a href="([^"]+)"[^>]*>' + TRADE_WORDS, page)
    assert buy is not None and buy.group(1) in _policy_section(page)  # the recipe's buy line links the full plan's own trade search


def test_the_full_plan_sits_whole_in_a_closed_element_below_the_recipe(planned, tmp_path: Path):
    plan, target = planned
    page = _written(planned, tmp_path)

    fold = page.index('<details id="full-plan">')
    assert page.index('<section id="recipe">') < fold < page.index('<section id="policy">')
    assert f"<summary>{FULL_PLAN_TITLE}</summary>" in page
    assert '<details id="full-plan" open' not in page  # closed until the reader opens it
    assert _policy_section(page) == _policy_section(_old_page(plan, target))  # the full plan as complete as before


def test_a_plan_with_no_short_recipe_shows_the_full_plan_open_with_one_sentence(planned, tmp_path: Path):
    plan, target = planned
    none = recipe_beside(plan, seconds=0)  # a search given no time finds none: the planner's honest answer
    assert isinstance(none, NoShortRecipe)

    page = _written(planned, tmp_path, "--recipe-seconds", "0")

    assert f"<h2>{NO_RECIPE_TITLE}</h2>" in page
    sentence = re.search(r"<div>(No short recipe for this plan: [^<]*)</div>", page).group(1)
    assert none.reason in sentence and f"The full plan below is the plan to follow ({none.plan_mean:,.2f} c a craft)." in sentence
    assert 'id="full-plan"' not in page  # nothing closed: the full plan is the page
    assert page.index(sentence) < page.index('<section id="policy">')
    assert _policy_section(page) == _policy_section(_old_page(plan, target))


def test_a_draft_that_breaks_a_rule_gives_the_sentence_not_an_error(planned, tmp_path: Path):
    draft = tmp_path / "bad.json"
    # a step the game may refuse whose file names no step for the refusal (rule 1 of the short recipe: a refused action is never hidden)
    draft.write_text('{"steps": [{"id": 1, "action": "Orb of Alteration", "catches": [], "else": {"do": "again"}, "refused": {"hidden": true}}]}',
                     encoding="utf-8")

    page = _written(planned, tmp_path, "--recipe", str(draft))

    assert f"<h2>{NO_RECIPE_TITLE}</h2>" in page
    assert "No short recipe for this plan: the file you gave (bad.json) breaks a rule of the short recipe" in page


def test_a_page_given_no_recipe_is_the_page_as_before(planned):
    plan, target = planned
    page = _old_page(plan, target)

    assert 'id="recipe"' not in page and 'id="full-plan"' not in page


@pytest.mark.parametrize("text", ["[]", "{}", '{"steps": []}'])
def test_a_file_that_is_no_draft_is_one_error_line(planned, tmp_path: Path, capsys, text):
    plan, target = planned
    path = save_plan(tmp_path / "two.plan", plan, target, DATA, "two.yaml")
    draft = tmp_path / "bad.json"
    draft.write_text(text, encoding="utf-8")

    assert main(["page", str(path), "--out", str(tmp_path / "p.html"), "--recipe", str(draft)], data=DATA) == 1
    assert "is not a recipe draft" in capsys.readouterr().err


# the routing the planner finds on the invented amulet, written as a person would hand it in (`RecipeDraft.to_dict`)
GIVEN = {"start_step": 1, "steps": [
    {"id": 1, "action": "The bought item's own mods", "catches": [{"when": [{"sign": "mod", "leaf": 0, "state": "pass"}], "next": 4}],
     "else": {"do": "go", "next": 2}, "refused": None},
    {"id": 2, "action": "Harvest Reforge Lightning", "catches": [{"when": [{"sign": "mod", "leaf": 0, "state": "pass"}], "next": 3}],
     "else": {"do": "again"}, "refused": None},
    {"id": 3, "action": "Harvest Swap Resistance Fire to Lightning", "catches": [], "else": {"do": "none"}, "refused": {"go": 2}},
    {"id": 4, "action": "Harvest Swap Resistance Cold to Lightning", "catches": [], "else": {"do": "none"}, "refused": {"go": 2}},
]}


def _text(page: str) -> str:
    """The page's text form: its markup taken out, one element to a line, as a reader of the text sees it."""
    return re.sub(r"\n+", "\n", re.sub(r"<[^>]+>", "\n", page))


def test_a_recipe_routed_by_a_given_file_says_so_on_the_page_and_in_its_text(planned, tmp_path: Path):
    import json

    plan, _ = planned
    draft = tmp_path / "my-routing.json"
    draft.write_text(json.dumps(GIVEN), encoding="utf-8")
    recipe = recipe_beside(plan, RecipeDraft.from_dict(GIVEN))
    assert isinstance(recipe, ShortRecipe)  # the planner prices the given routing and its rules pass

    page = _written(planned, tmp_path, "--recipe", str(draft))
    text = _text(page)

    said = drafted_words("my-routing.json")
    assert said == "Routed by the file you gave (my-routing.json): the planner priced this routing and checked its rules; it did not find it."
    assert said in page and said in text.split("\n")
    assert page.index("<h2>Short recipe:") < page.index(said) < page.index(f"Price: {recipe.mean:,.2f} c a craft")
    assert drafted_words("") not in _written(planned, tmp_path)  # a recipe the search found carries no such line


def test_a_given_file_dearer_than_the_cap_is_said_as_the_files_not_the_searchs(planned):
    plan, _ = planned
    too_dear = recipe_beside(plan, RecipeDraft.from_dict(GIVEN), max_over=0.0)  # the planner's answer: dearer than the cap
    assert isinstance(too_dear, NoShortRecipe) and "the shortest recipe found costs" in too_dear.reason

    view = recipe_view(too_dear, drafted_by="my-routing.json")

    assert not view.found
    assert "No short recipe for this plan: the routing of the file you gave (my-routing.json) costs" in view.lines[0]
    assert "the shortest recipe found" not in view.lines[0]


def test_a_page_given_no_recipe_is_the_stored_page_of_before(tmp_path, stats_cache):  # noqa: F811
    """The plain command still draws its page with no recipe (#2196): it equals the R12 page recorded before #2094, byte for byte."""
    code, out = run_command(tmp_path, cache=stats_cache)

    assert code == 0
    assert_golden("r12_fixture", (out.parent / "r12-lightning-amulet.route.html").read_text(encoding="utf-8"), without=FIXTURE_WORLD)


@pytest.mark.parametrize("seconds", ["nan", "inf", "-1"])
def test_a_search_time_that_is_no_number_of_seconds_is_refused(planned, tmp_path: Path, seconds):
    plan, target = planned
    path = save_plan(tmp_path / "two.plan", plan, target, DATA, "two.yaml")

    with pytest.raises(SystemExit):
        main(["page", str(path), "--out", str(tmp_path / "p.html"), "--recipe-seconds", seconds], data=DATA)


def test_a_draft_file_that_is_not_there_is_one_error_line(planned, tmp_path: Path, capsys):
    plan, target = planned
    path = save_plan(tmp_path / "two.plan", plan, target, DATA, "two.yaml")

    assert main(["page", str(path), "--out", str(tmp_path / "p.html"), "--recipe", str(tmp_path / "none.json")], data=DATA) == 1
    assert "Error:" in capsys.readouterr().err
