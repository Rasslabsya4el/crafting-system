"""A bought start item whose exact item has no listing on the trade site (#1808, OR-44's option (b), OR-7, OR-43).

At live prices R12's exact amulet had 0 listings, and the plan stopped with "no price for the start item" while its first advice, the
`trade` command, recorded "no market (none)". Now `trade` searches the wider items in order (`trade_pricing.wider_specs`) and stores the
first one's price under the exact item's key, marked as a wider item's with the exact item's own 0 listings, and the planner's entry plans
with it; when no wider item has a market either, the planner's refusal says what was searched, that it found nothing, and the one step that
works. No network: the trade site is the recorded fake of `trade_support`, which answers 0 listings to a search that names the base.
"""

import dataclasses
import json
from datetime import date

import pytest
from cli_support import LIFEFORCE, R12, R12_KINDS, START
from targets_support import DATA
from trade_support import NOW, FakeTrade, price_file

from crafting_system.cli._trade import trade_main
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.planner._plan import PlanError
from crafting_system.prices import MarketRecord, PriceEntry, load_price_file, write_price_file
from crafting_system.prices.price_marks import price_marks
from crafting_system.prices.provenance import EXCHANGE, Provenance
from crafting_system.prices.trade_query import BuyMod, BuySpec
from crafting_system.prices.trade_pricing import wider_specs
from crafting_system.targets import load_target


class ExactHasNone(FakeTrade):
    """The recorded trade site, but a search that names a base type finds no listing (R12's Paua Amulet on 2026-11-30); with
    `wider_too`, every search finds none."""

    def __init__(self, wider_too: bool = False) -> None:
        super().__init__()
        self.wider_too = wider_too
        self.searched: list[dict] = []

    def __call__(self, request):
        if "/search/" in request.url:
            body = json.loads(request.body)
            self.searched.append(body)
            self.search = dict(self.search, total=0, result=[]) if self.wider_too or "type" in body["query"] else _recorded_search()
        return super().__call__(request)


def _recorded_search():
    return FakeTrade().search


@pytest.fixture
def prices_path(tmp_path):
    path = tmp_path / "data" / "prices.json"
    lifeforce = PriceEntry(0.01, "poe.ninja", None, None, Provenance(EXCHANGE, "Allflame", "2026-10-30", 1e9))
    file = price_file()
    write_price_file(path, dataclasses.replace(file, prices={**file.prices, LIFEFORCE: lifeforce}))
    return path


def trade(tmp_path, site, *argv: str) -> int:
    environment = {"CRAFTING_DATA_DIR": str(tmp_path / "data"), "CRAFTING_CACHE_DIR": str(tmp_path / "cache")}
    return trade_main(
        [str(R12), *argv], data=DATA, transport=site, sleep=lambda seconds: None, monotonic=lambda: 0.0, now=NOW, env=environment
    )


def plan(prices_path, **settings):
    """The planner's entry on R12 with the price file the command wrote (R12's own methods, no limit)."""
    return plan_target(DATA, load_target(R12, DATA), load_price_file(prices_path), PlanSettings(methods=R12_KINDS, **settings))


# -- the order of the wider items ------------------------------------------------------------------


def spec(**changes) -> BuySpec:
    fields = dict(name="Test item", base_type="Paua Amulet", category="accessory.amulet", rarity="rare", item_level_min=84, item_level_max=84)
    return BuySpec(**{**fields, **changes})


def test_a_rare_fractured_item_at_one_level_widens_to_higher_levels_then_any_base_and_keeps_its_name_and_mods():
    fractured = (BuyMod("+(12-17)% to Lightning Resistance", None, fractured=True),)
    steps = wider_specs(spec(mods=fractured))

    assert [(s.rarity, s.item_level_min, s.item_level_max, s.base_type) for s in steps] == [
        ("rare", 84, None, "Paua Amulet"),
        ("rare", 84, None, None),
    ]
    assert {s.name for s in steps} == {"Test item"} and {s.mods for s in steps} == {fractured}


def test_a_normal_item_widens_to_any_rarity_first_since_a_player_scours_it_and_the_plan_pays_the_orbs():
    steps = wider_specs(spec(rarity="normal", influences=("hunter",)))

    assert [s.rarity for s in steps] == ["nonunique"] * 3
    assert {s.influences for s in steps} == {("hunter",)}  # another influence is another item, never a wider one


def test_a_corrupted_item_keeps_its_rarity_and_an_item_whose_base_gives_a_bought_mod_keeps_its_base():
    corrupted = wider_specs(spec(rarity="magic", corrupted=True, item_level_max=None))
    own = wider_specs(spec(item_level_max=None, mods=(BuyMod("+(8-12)% to Cold and Lightning Resistances", None, implicit=True, own=True),)))

    assert [(s.rarity, s.base_type) for s in corrupted] == [("magic", None)]
    assert own == ()


# -- the trade command and the plan, end to end ----------------------------------------------------


def test_no_listing_of_the_exact_item_prices_a_wider_one_marked_as_such_and_the_plan_is_made_from_it(tmp_path, prices_path, capsys):
    site = ExactHasNone()

    assert trade(tmp_path, site) == 0
    said = capsys.readouterr().out
    assert [("type" in body["query"]) for body in site.searched] == [True, False]  # the exact item, then any amulet base (its level is open already)
    assert "no market (none)" in said and "wider search (any amulet base): a market, 910 listings" in said
    assert "the exact item has 0 listings" in said

    saved = load_price_file(prices_path)
    entry = saved.prices[START]
    assert entry.chaos == 1.0 and entry.provenance.item == "wider"
    assert (entry.provenance.for_item, entry.provenance.exact_listings) == ("any amulet base", 0)
    assert START not in saved.deep and START not in saved.markets  # a wider item's price is never the exact item's deep reading
    marks = [mark.reason for mark in price_marks(entry, saved, None)]
    assert "price of a wider item; the exact item has 0 listings" in marks

    answer = plan(prices_path)
    assert (answer.start_price.chaos, answer.start_price.name) == (1.0, START)
    assert answer.start_price.taken_for == "price taken for a wider item (any amulet base)"
    assert answer.start_price.searched == entry.detail["query"]  # the page names and links the wider search the price is of


def test_when_no_wider_item_has_a_market_either_the_command_and_the_plan_say_what_was_searched_and_the_one_step(tmp_path, prices_path, capsys):
    assert trade(tmp_path, ExactHasNone(wider_too=True)) == 1
    err = capsys.readouterr().err
    assert "no listings for this query (total 0)" in err
    assert "No wider item has a market either (any amulet base)" in err and "--start-price" in err

    with pytest.raises(PlanError) as refused:
        plan(prices_path)
    words = str(refused.value)
    assert words.startswith(f"no price for the start item {START!r}. A bought start item must have a price: the trade search of 2026-10-30 (league Allflame) found no listing of it")
    assert "no price of a wider item" in words and "--start-price" in words

    given = plan(prices_path, start_price=1.0)  # the step it names works
    assert (given.start_price.chaos, given.start_price.source) == (1.0, "given on the command line")


def test_a_start_item_never_searched_is_refused_with_the_trade_command_as_its_first_step(prices_path):
    with pytest.raises(PlanError) as refused:
        plan(prices_path)

    words = str(refused.value)
    assert words.startswith(f"no price for the start item {START!r}. A bought start item must have a price: the price file has no price for it and no trade search of it")
    assert "Run the `trade` command on this target" in words and "--start-price" in words


def test_a_thin_record_with_nothing_priced_counts_its_listings_in_the_refusal(prices_path):
    file = load_price_file(prices_path)
    record = MarketRecord("thin", "Allflame", date(2026, 11, 30), 2, 0, "hash", {"query": {}})
    write_price_file(prices_path, dataclasses.replace(file, markets={START: record}))

    with pytest.raises(PlanError, match=r"found 2 listings of it, 0 with a price it could read, and"):
        plan(prices_path)


def test_a_budget_that_runs_out_among_the_wider_searches_says_how_far_it_went_and_the_step(tmp_path, prices_path, capsys):
    assert trade(tmp_path, ExactHasNone(), "--max-requests", "3") == 1  # the stats list, the exact search, the wider search: no fetch left

    said = capsys.readouterr()
    assert "no market (none)" in said.out
    assert "request budget" in said.err and "The exact item has 0 listings" in said.err
    assert "--max-requests" in said.err and "--start-price" in said.err
    assert START in load_price_file(prices_path).markets  # the exact item's record is kept
