"""#2260: the short recipe's Buy line names the item its price and its trade link are of, from the full plan's start row.

The crafter on R12 and R05: the recipe at the top of the page said "Buy: Paua Amulet, Rare, item level 84 or more, +(6-11)% to Lightning
Resistance · T8 · fractured, no other mods. Price 1.00 c." while the 1 c and the trade link were those of any amulet base, item level 75 or
more, any fractured Lightning Resistance; what the wider item is, what the exact item costs and which bases to avoid sat only in the closed
full plan. Now the recipe's Buy line is the start row's (row 1 of the full plan: the link's filters, its price and its price lines), its
price list names the same item, the item the recipe works on says a held fractured mod once, and the recipe carries in one line each the
goods to stock, the 9-in-10 cost and the stale-price warning, read from the plan's own figures.

End to end on R12 through the trade command (the exact Paua Amulet has no listing, the price is read from any amulet base, as
`test_no_start_price_1808` does), the planner's entry, `--save-plan` and the `page` command. Rules: OR-62, OR-46, the owner's reading rules
(exact tiers, one mod format, no hidden steps, instant-buyout prices).
"""

import dataclasses
import re
from html import unescape

import pytest
from targets_support import DATA
from test_no_start_price_1808 import ExactHasNone, plan, prices_path, trade  # noqa: F401  (fixture)

from crafting_system.cli import main
from crafting_system.cli._plan_file import save_plan
from crafting_system.cli._recipe_text import STOCK_HEAD, stock_line, units_words
from crafting_system.cli._route_player import PlayerTop
from crafting_system.cli._route_recipe import RecipeView, with_start_row
from crafting_system.cli._route_view import Field, Line
from crafting_system.planner import ShortRecipe, recipe_beside
from crafting_system.planner import recipe_beside
from crafting_system.targets import load_target
from cli_support import LIFEFORCE, R12
from crafting_system.prices import load_price_file, write_price_file


@pytest.fixture
def page(tmp_path, prices_path, capsys):  # noqa: F811
    """R12's page written by the `page` command from its saved plan, the start priced as a wider item: (page, plan)."""
    assert trade(tmp_path, ExactHasNone()) == 0
    capsys.readouterr()
    saved = load_price_file(prices_path)  # the Lifeforce price a season older than the start's: the page warns of it
    old = saved.prices[LIFEFORCE]
    write_price_file(prices_path, dataclasses.replace(saved, prices={**saved.prices, LIFEFORCE: dataclasses.replace(
        old, provenance=dataclasses.replace(old.provenance, date="2026-07-31"))}))
    answer = plan(prices_path)
    assert answer.start_price.searched is not None  # the price is a wider item's
    answer = dataclasses.replace(answer, recipe=recipe_beside(answer))  # the recipe kept with the plan, as a run given a share keeps it (#2261)
    path = save_plan(tmp_path / "r12.plan", answer, load_target(R12, DATA), DATA, "r12.yaml")
    out = tmp_path / "r12.html"
    assert main(["page", str(path), "--out", str(out)], data=DATA) == 0  # the page prints the recipe the plan holds: the start row on it
    return out.read_text(encoding="utf-8"), answer


def _recipe(page: str) -> str:
    return re.search(r'<section id="recipe">.*?</section>', page, re.S).group(0)


def _policy(page: str) -> str:
    return re.search(r'<section id="policy">.*?</section>(?=\n|<|$)', page, re.S).group(0)


def _lines(html: str) -> list[str]:
    return [x for x in (unescape(re.sub(r"<[^>]+>", "", part)).strip() for part in re.split(r"</div>|<div[^>]*>", html)) if x]


def test_the_buy_line_its_price_and_its_link_name_the_item_the_start_row_buys(page):
    text, answer = page
    recipe, policy = _recipe(text), _policy(text)
    lines = _lines(recipe)
    buy = next(x for x in lines if x.startswith("Buy: "))

    assert "Paua Amulet" not in buy  # not the exact item, whose price is not the one said
    assert "any amulet base" in buy  # the link's own filters
    assert "fractured: +#% to Lightning Resistance" in buy  # the fractured mod as the link asks it: any tier, no tier picked
    assert "no other mods" not in buy  # a bought Rare holds other mods: step 1 rolls them anew
    assert f"Price {answer.start_price.chaos:g} c." in buy
    link = re.search(r'<div><a href="([^"]+)"', recipe).group(1)
    assert link in policy  # the recipe links the full plan's own trade search, right under its Buy line
    assert lines[lines.index(buy) + 1] == "Search the trade site for it"


def test_a_wider_items_price_brings_its_lines_into_the_recipe(page):
    text, _ = page
    lines = _lines(_recipe(text))
    buy = next(i for i, x in enumerate(lines) if x.startswith("Buy: "))
    under = [x for x in lines[buy + 2 :] if x.startswith("- ")][:5]

    said = " ".join(under)
    assert "price taken for a wider item (any amulet base" in said
    assert "the exact item had" in said and "so a player buys the wider item" in said  # what the exact item costs, beside the wider price
    assert "what the wider item changes" in said  # its item-level note (and the bases to avoid where there are any)
    assert "where this price comes from" in said
    start = next(x for x in lines if x.startswith("- the start item ("))
    assert "Paua Amulet" not in start.split("):")[0]  # the price list names the item the price is of


def test_a_held_fractured_wanted_mod_is_one_line_of_the_item_here(page):
    text, _ = page
    here = [x for x in _lines(_recipe(text)) if x.startswith("The item here:")]

    assert here
    for line in here:
        assert line.count("Lightning Resistance") == 1, line
    assert any(re.search(r"Lightning Resistance[^;]*· fractured[.;]", x) for x in here)  # the held mod says it is fractured


def test_the_three_figures_are_in_the_recipe_and_equal_the_full_plans(page):
    text, answer = page
    recipe, policy = _recipe(text), _policy(text)
    lines = _lines(recipe)
    short = recipe_beside(answer)
    assert isinstance(short, ShortRecipe) and short.over_plan <= 0.0005  # on R12 the recipe is the full plan: its figures are the plan's

    nine = re.search(r"9 runs in 10 cost [^<]* or less\.", policy).group(0)
    assert nine in lines
    stock = next(x for x in lines if x.startswith(STOCK_HEAD))
    used = re.search(r"Primal Crystallised Lifeforce: [^<]* you use about ([\d,.]+)", policy).group(1)
    assert stock.startswith(f"{STOCK_HEAD} about {used} Primal Crystallised Lifeforce.")  # the full plan's shopping count
    assert "These are means" in stock  # a player who stocks the mean runs short in many crafts
    stale = re.findall(r"Prices of [^<]*check today's prices\.", unescape(policy))
    assert stale and all(x in lines for x in stale)  # the page's warning that a price is older than the newest one


def test_the_stock_counts_each_goods_a_craft_takes():
    class Step:
        def __init__(self, action, uses):
            self.action, self.uses = action, uses

    from crafting_system.planner._recipe import _stock

    class World:
        finish = ()

        @staticmethod
        def parts_of(action):
            return {"A": (("Orb", 1.0),), "B": (("Lifeforce", 50.0), ("Orb", 2.0))}[action]

    assert _stock(World, [Step("A", 3.0), Step("B", 1.5)], None) == (("Lifeforce", 75.0), ("Orb", 6.0))
    assert units_words(1576.5) == "1,580" and units_words(18.79) == "18.8" and units_words(9.534) == "9.53"


def _row(price: tuple[str, ...], caption: str = "") -> object:
    from crafting_system.cli._route_view import StepRow

    fields = (Field("Buy", (Line("Rare, any ring base"), Line("item level 75 or more"))), Field("Price", tuple(Line(x) for x in price)))
    return StepRow(1, "Buy any ring, item level 75 or more", fields, None, "s1", player=fields, caption=caption)


class _Section:
    def __init__(self, rows, top=None):
        self.rows, self.top = rows, top


def _view(**start) -> RecipeView:
    from crafting_system.planner._recipe import StartItem

    item = StartItem(**{"base": "Amethyst Ring", "rarity": "rare", "item_level": 75, "influences": (), "fractured": (), "other_mods": "none",
                        "price": 2.2, **start})
    from crafting_system.planner._recipe import PriceNote

    recipe = ShortRecipe(item, (), (), (), 2.2, 2.2, "2026-07-31", (PriceNote("Orb", 1.0),))  # the recipe buys Orbs
    lines = ("Short recipe: 0 steps.", "Price: 2.20 c a craft.", "", "Prices of 2026-07-31:", "- the start item (Amethyst Ring): 2.200 c (approximate: price taken for another item)", "",
             "Buy: Amethyst Ring, Rare, item level 75 or more, no other mods. Price 2.20 c.")
    return RecipeView(True, lines, recipe=recipe)


def test_the_bases_to_avoid_and_the_exact_price_come_with_the_wider_price():
    price = ("2.2 c", "price taken for a wider item (any ring base)", "what to do: buy the cheapest item the trade link shows; the exact item "
             "had 1 listing, at 12,900 c", "what the wider item changes: any base: these have another mod pool, so buy none of them: Bone Ring")
    top = PlayerTop(("9 runs in 10 cost 5 c or less.",), (("Prices are estimates", ("Prices of 2026-07-31 (Orb): 9 days older; check today's prices.",)),), ())
    view = with_start_row(_view(), _Section((_row(price),), top))

    assert "Buy: Rare, any ring base, item level 75 or more, no other mods. Price 2.2 c." in view.lines
    assert [x for x in view.lines if x.startswith("- ") and "start item" not in x] == [f"- {x}" for x in price[1:]]
    start = "- the start item (any ring, item level 75 or more): 2.200 c (approximate; the price's source and what it is of: under the Buy line)"
    assert start in view.lines  # the same item as the Buy line, its price's lines said once
    assert view.lines[view.lines.index("Price: 2.20 c a craft.") + 1] == "9 runs in 10 cost 5 c or less."
    assert view.lines.index("Prices of 2026-07-31 (Orb): 9 days older; check today's prices.") == view.lines.index(start) + 1


def test_a_start_row_that_buys_nothing_leaves_the_recipes_own_buy_line():
    from crafting_system.cli._route_view import StepRow

    given = StepRow(1, "Start item (given)", (Field("Start item", (Line("Rare Amethyst Ring"),)),), None, "s1")
    view = _view()

    assert with_start_row(view, _Section((given,))).lines == view.lines
    assert stock_line(view.recipe) == ""  # a recipe the planner gave no stock for says none



def test_a_refusal_line_says_why_the_game_refuses_in_the_actions_own_words():
    from crafting_system.planner._recipe import _refusal_reasons

    class World:
        @staticmethod
        def refusal(state, action):
            return {1: "the item has no open prefix or suffix slot", 2: "the item has no open prefix or suffix slot", 3: "the item is corrupted"}[state]

    assert _refusal_reasons(World, "Exalted Orb", {1: 2.0, 3: 5.0, 2: 4.0}) == ("the item has no open prefix or suffix slot", "the item is corrupted")
    assert _refusal_reasons(object(), "Exalted Orb", {1: 1.0}) == ()  # a world that cannot say gives no reason, never a made-up one


def test_the_buy_lines_say_how_to_buy_from_the_link():
    price = ("17 c", "where this price comes from: set by hand from the listings of a wider search, item level 84 or more")
    row = _row(price)
    from dataclasses import replace as _replace

    trade = Field("Trade", (Line("Search on the trade site"), Line("The link asks for all of the above; buy the cheapest listing.")))
    row = _replace(row, player=(*row.player, trade))
    view = with_start_row(_view(), _Section((row,)))

    buy = next(i for i, x in enumerate(view.lines) if x.startswith("Buy: "))
    assert view.lines[buy + 1 : buy + 3] == ("- The link asks for all of the above; buy the cheapest listing.", f"- {price[1]}")


def test_the_stale_price_line_names_only_goods_the_recipe_buys_and_a_missing_figure_says_why():
    from crafting_system.cli._route_recipe import _only_goods

    line = "Prices of 2026-07-31 (Shrieking Essence of Spite and Farric Wolf Alpha): 102 days older; check today's prices."
    assert _only_goods(line, {"Shrieking Essence of Spite"}) == "Prices of 2026-07-31 (Shrieking Essence of Spite): 102 days older; check today's prices."
    assert _only_goods(line, {"Chaos Orb"}) == ""
    top = PlayerTop((), (), ("Not computed: the cost 9 runs in 10 stay under (the run's time ran out before they were worked out).",))
    view = with_start_row(_view(), _Section((_row(("2.2 c",)),), top))
    assert view.lines[view.lines.index("Price: 2.20 c a craft.") + 1] == (
        "The full plan: Not computed: the cost 9 runs in 10 stay under (the run's time ran out before they were worked out).")


def test_the_stock_line_says_a_stand_ins_caveat_and_that_its_counts_are_means():
    from dataclasses import replace as _replace

    from crafting_system.planner._recipe import PriceNote

    recipe = _replace(_view().recipe, stock=(("Screaming Essence", 381.2), ("Exalted Orb", 39.0)),
                      prices=(PriceNote("Screaming Essence", 0.2, ("priced from the vendor recipe", "price of 2026-07-31, 9 days older")),))
    assert stock_line(recipe) == (f"{STOCK_HEAD} about 381 Screaming Essence (its price is approximate: priced from the vendor recipe) and "
                                  "39 Exalted Orb. These are means: many crafts take more, so keep more at hand.")
