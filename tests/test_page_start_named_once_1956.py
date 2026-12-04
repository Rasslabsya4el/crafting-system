"""A start bought as a wider item is named once, as the item its search finds, and its step says what the wider item changes (#1956, OR-7).

The crafter read R14 and R12 (checkpoint 2026-12-03): step 1 and the shopping list named the start as the trade search finds it ("Thicket
Bow, any rarity but unique, item level 78 or more"), while the Prices list and the approximate inputs named the price key of the item the
chances are of ("Thicket Bow, magic, item level 78-79") for the same 9.8 c; R12 bought "any amulet, item level 75 or more" while every
chance is of a Paua Amulet of item level 84. Now every line of the page names the start as its search finds it (#937), and step 1's price
says in one line what that item changes against the plan's, read from the game data.

Hand-worked on the fixture data: R12's start is a Rare Paua Amulet of item level 84. Its pool holds four mods an item of level 75 lacks:
AddedLightningDamage9 (level 76), ChaosResist6 (81), ItemFoundRarityIncreasePrefix4_ and LightningResist8 (84); nothing joins above 84;
the fixture holds no other amulet base.
"""

from __future__ import annotations

import dataclasses
import json
import re
from html import unescape
from pathlib import Path

from cli_support import R12, price_file
from items_support import DATA

from crafting_system.budget import Budget
from crafting_system.cli import make_plan
from crafting_system.cli._report import build_report
from crafting_system.cli._route_view import write_route_page
from crafting_system.cli._route_wider import wider_changes
from crafting_system.items.model import Rarity
from crafting_system.prices import PriceEntry
from crafting_system.prices.trade_query import build_query
from crafting_system.prices.trade_stats import parse_trade_stats, resolve_buy_mod
from crafting_system.targets import buy_spec_of, load_target, start_price_key

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "trade"
STATS_FILE = FIXTURES / "stats_excerpt.json"
STATS = parse_trade_stats(json.loads(STATS_FILE.read_text(encoding="utf-8")))
TARGET = load_target(R12, DATA)
SPEC = buy_spec_of(DATA, TARGET)
WIDER = dataclasses.replace(SPEC, base_type=None, item_level_min=75, item_level_max=None)  # any amulet, item level 75 or more


def test_a_lower_item_level_and_any_base_are_said_with_what_they_change():
    words = wider_changes(DATA, TARGET.start_item, WIDER, wanted=frozenset({"LightningResist8", "LightningResist1"}))
    assert words == (  # LightningResist8 (item level 84) is a tier of the wanted Lightning Resistance; LightningResist1 is in both pools
        "what the wider item changes: an item of level 75 to 83 lacks up to 4 mods of the plan's pool (they need item levels 76 to 84; "
        "1 of them a tier of a wanted mod); any base: the game data holds no other base of the kind"
    )
    planned = wider_changes(DATA, TARGET.start_item, dataclasses.replace(SPEC, item_level_min=84, item_level_max=84), "Paua Amulet, item level 84")
    assert planned == "what the wider item changes against the item the plan is worked out on, Paua Amulet, item level 84: nothing the plan's chances depend on"


def test_the_items_own_search_changes_nothing():
    assert wider_changes(DATA, TARGET.start_item, dataclasses.replace(SPEC, item_level_min=84, item_level_max=84)) == (
        "what the wider item changes: nothing the plan's chances depend on"
    )


def test_any_rarity_is_said_as_the_orbs_that_make_it_the_starts():
    magic = TARGET.start_item.changed(DATA, rarity=Rarity.MAGIC, mods=())
    words = wider_changes(DATA, magic, dataclasses.replace(SPEC, rarity="nonunique", item_level_min=84, item_level_max=84))
    assert words == "what the wider item changes: any rarity: the plan's first orbs make it Magic whatever it is, and their cost is counted"


def test_an_open_lower_end_is_any_item_level():
    words = wider_changes(DATA, TARGET.start_item, dataclasses.replace(SPEC, item_level_min=None, item_level_max=None))
    assert words.startswith("what the wider item changes: an item of level 1 to 83 lacks up to ")


def _page(tmp_path) -> str:
    body = build_query(WIDER, [resolve_buy_mod(mod, list(DATA.mods.values()), STATS) for mod in WIDER.mods]).body()
    prices = price_file(start=None)
    prices.prices[start_price_key(DATA, TARGET)] = PriceEntry(4.0, "trade-api", "a note", {"query": body})
    plan = make_plan(DATA, TARGET, prices, budget=Budget.in_states(100_000))
    (tmp_path / "trade").mkdir()
    (tmp_path / "trade" / "stats.json").write_text(json.dumps({"stats": json.loads(STATS_FILE.read_text(encoding="utf-8"))}), encoding="utf-8")
    path = write_route_page(tmp_path / "x.route.html", build_report(plan, DATA), DATA, buy_spec=SPEC, cache_dir=tmp_path)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", path.read_text(encoding="utf-8"))))


def test_the_page_names_the_start_once_and_says_what_the_wider_item_changes(tmp_path):
    text = _page(tmp_path)
    key = start_price_key(DATA, TARGET)  # "Paua Amulet, item level 84-100, fractured ...": the price key, the item the chances are of
    bought = "any amulet, item level 75 or more, fractured +#% to Lightning Resistance"
    assert f"Buy {bought}" in text
    assert f"The price of {key}" not in text and f"{key}: 4 Chaos" not in text  # no second name in the approximate inputs or the Prices
    assert f"{bought}: 4 Chaos" in text and "taken for a wider item (" not in text.split("Prices league", 1)[1].split("Divine Orb")[0]
    assert text.count("what the wider item changes: ") == 1  # one line, under step 1's price
    assert "what the wider item changes: an item of level 75 to 83 lacks up to 4 mods of the plan's pool (they need item levels 76 to 84; 1 of them a tier of a wanted mod)" in text


def test_the_card_of_a_start_bought_wider_says_it_is_the_plans_item(tmp_path):
    """#2102 (R12: the card read "item level 84" under a buy of "item level 75 or more"): the card is the plan's item, and its caption says so."""
    text = _page(tmp_path)
    assert "The item the plan is worked out on (the link finds a wider one: what that changes is under Price)" in text
    assert "The item you buy" not in text
