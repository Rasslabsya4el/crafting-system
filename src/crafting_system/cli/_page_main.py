"""`page`: write the route view of a plan saved with `--save-plan` again, with the page code of this tree, without planning (#1442).

A change to the route page is then checked on a heavy craft's plan in minutes instead of the hour the plan takes. The plan is
read against the game data of the settings (`_plan_file`); the page is the one the plain command writes, the given route left out. With no `--route`, a target that is a reference craft's still has its
guide's route priced on the plan's model, or its recorded figure, said in the proof sentence and the block against the guide
(`_reference_guide`, #1596, #1584).

The page opens with the plan's short recipe and the full plan closed below it, or with the sentence that the plan has none above the open
plan (#2094, the owner's «Короткий + полный», OR-62). The recipe is the one the plan holds: the planner searched it once, in the run that made
the plan, and the plan file keeps it with its reason when none is offered (#2261); the page searches nothing. A plan saved before that holds
none and its page says so in one sentence. `--search-recipe` asks the planner to search again, within the recipe finder's time budget
(`--recipe-seconds`, default the planner's) and the memory limit of the settings; `--recipe DRAFT.json` has the planner route the recipe
as the draft says (`_route_recipe`).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from crafting_system.config import load_config
from crafting_system.data import DataError, GameData, load_game_data
from crafting_system.planner import PlanError, RecipeDraft, RecipeRefused
from crafting_system.targets import StartKind, buy_spec_of

from ._plan_file import PlanFileError, load_plan
from ._reference_guide import reference_beside, reference_guide
from ._report import build_report
from ._route import RouteError, evaluate_route, load_route, route_actions
from ._recipe_text import RECKON
from ._route_recipe import page_recipe
from ._route_view import judged_on, write_route_page

COMMAND = "python -m crafting_system.cli page"


def page_main(argv: Sequence[str], *, env: Mapping[str, str] | None = None, data: GameData | None = None) -> int:
    """Run `page` and return the exit code; `env` and `data` are for tests."""
    parser = argparse.ArgumentParser(prog=COMMAND, description="Write the route view of a plan saved with --save-plan, without planning again.")
    parser.add_argument("plan", help="the file --save-plan wrote")
    parser.add_argument("--route", metavar="ROUTE.yaml", help="also draw this given route (the guide's) below the plan, as the plain command's --route does; the proof sentence then gives the plan's cost against it, and the goal card where the two costs differ. A route that names actions the saved plan was not offered is priced on the guide's own plan of them, made on the target as its file states it, as the benchmark judges it. Without it, a reference craft's target is compared with the figure its guide's route file records")
    parser.add_argument("--out", metavar="PAGE.html", help="where to write the page (default: beside the plan, named after the target)")
    parser.add_argument("--recipe", metavar="DRAFT.json", help="route the short recipe at the top of the page as this draft says (a recipe file, as the recipe command reads it): the planner prices it and checks its rules, and the page says the routing is this file's; without it the recipe is searched for")
    parser.add_argument("--search-recipe", action="store_true", help="search the short recipe again instead of printing the one the plan holds (searched in the run that made the plan; a plan saved before that holds none): the search can add its time budget to the page's time")
    parser.add_argument("--recipe-seconds", type=float, default=None, metavar="S", help="search the short recipe again (as --search-recipe) within this time budget in seconds (default: the planner's, 900 s, a setting of the machine); ignored with --recipe, which searches nothing")
    args = parser.parse_args(list(argv))
    if args.recipe_seconds is not None and not (math.isfinite(args.recipe_seconds) and args.recipe_seconds >= 0):
        parser.error("--recipe-seconds must be a number of seconds, 0 or more")
    try:
        draft = _draft(args.recipe)
    except OSError as error:  # a --recipe file that cannot be read
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except (ValueError, KeyError, TypeError, IndexError) as error:  # a --recipe file that is not JSON, or JSON that is no draft
        print(f"Error: {args.recipe} is not a recipe draft (steps with id, action, catches, else, refused): {error}", file=sys.stderr)
        return 1
    try:
        config = load_config(env)
        game = data if data is not None else load_game_data(cache_dir=config.cache_dir)
        saved = load_plan(Path(args.plan), game)
        if saved.plan.approximation is not None:
            print("Route view not written: it is not built for an approximate answer yet.")
            return 0
        stem = Path(saved.target_name).stem or Path(args.plan).stem
        out = Path(args.out) if args.out else Path(args.plan).with_name(f"{stem}.route.html")
        spec = buy_spec_of(game, saved.target) if saved.target.start is StartKind.BOUGHT else None
        report = build_report(saved.plan, game)
        judged = None if not args.route else judged_on(saved.plan, route_actions(Path(args.route)), game, saved.target)
        route = load_route(Path(args.route), judged, game) if judged is not None else None
        given = evaluate_route(judged, route, game) if route is not None else None
        # no guide's route given: a reference craft's guide priced on the plan's model (#1584), else its recorded figure (#1596)
        beside = reference_beside(game, saved.plan, saved.target) if route is None else None
        recorded = reference_guide(game, saved.target) if route is None and beside is None else None
        search = args.search_recipe or args.recipe_seconds is not None  # a time budget named asks for the search
        recipe = page_recipe(saved, game, draft, search=search, seconds=args.recipe_seconds, memory_mb=_memory_mb(config) if search or draft is not None else None,
                             draft_name=Path(args.recipe).name if args.recipe else "", beside=beside if route is None else RECKON)
        page = write_route_page(
            out, report, game, route=route, given=given, given_on=judged, buy_spec=spec, cache_dir=config.cache_dir,
            guide=recorded, guide_recorded=recorded is not None, beside=beside, recipe=recipe,
        )  # fmt: skip
    except (DataError, PlanFileError, RouteError, PlanError, OSError) as error:  # RouteError: a --route file that cannot be read; PlanError: the guide's own plan
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f"Route view written to {page}")
    return 0


def _memory_mb(config) -> float:
    """The memory limit of the settings in MB, as the recipe command takes it (a share of the machine said as one)."""
    from crafting_system.budget import default_memory_mb
    from crafting_system.config import MEMORY_SHARE_SETTING

    return default_memory_mb() if config.memory_limit_mb == MEMORY_SHARE_SETTING else config.memory_limit_mb


def _draft(path: str | None) -> RecipeDraft | RecipeRefused | None:
    """The draft file of `--recipe` as the recipe command reads it, None with no file; a draft that says a thing no sign says is its
    refusal, which the page says as "no short recipe" (`page_recipe`)."""
    if not path:
        return None
    try:
        return RecipeDraft.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
    except RecipeRefused as refused:
        return refused
