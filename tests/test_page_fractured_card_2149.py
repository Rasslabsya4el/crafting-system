"""#2149: a card of items whose fractured mod is not one mod says so in one line, and marks no row "fractured on some of these items".

The rule, with no craft named: a Fracturing Orb leaves one fractured mod on an item (it refuses an item that has one). Where the items a
card stands for hold different fractured mods (Life on some, a resistance on others), a row note "fractured on some of these items" on two
or three rows drew an item no player holds (R13's finished card read Life as the fractured mod on some, while the others' was a
resistance, said nowhere). Such a card has one line of its own: which mods are fractured, that what an item holds fractured stays, and
whether every item holds one (or more, which the model allows). Where every item that holds a fractured mod holds the same one, its row keeps the note (#1955).

An invented plan, through the planner's entry: a given rare Leather Belt that wants Life, Fire and Cold Resistance, made with Exalted Orbs,
Orbs of Annulment and a Fracturing Orb at 1 c (the fixture data). Rules: OR-46, OR-47.
"""

import pytest
from cli_support import price_file
from targets_support import DATA

from crafting_system.cli._route_card import SOME_FRACTURED, fractured_line
from crafting_system.cli._route_view import build_section, route_input
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.prices import PriceEntry
from crafting_system.targets import parse_target

TARGET = """base: Leather Belt
item_level: 86
requirements:
  - family: IncreasedLife
    min_roll: 30
  - family: FireResistance
    min_roll: 6
  - family: ColdResistance
    min_roll: 6
start_item:
  rarity: rare
start: given
"""
PRICES = (("Fracturing Orb", 1.0), ("Exalted Orb", 1.0), ("Orb of Annulment", 2.0))
METHODS = ("fracturing-orb", "exalted-orb", "annulment-orb")
DIFFER = "not the same"


@pytest.fixture(scope="module")
def cards():
    prices = price_file()
    for name, chaos in PRICES:
        prices.prices[name] = PriceEntry(chaos, "poe.ninja")
    plan = plan_target(DATA, parse_target(TARGET, DATA, source="belt.yaml"), prices, PlanSettings(recipe_starts=False, solver="envelope", methods=METHODS))
    section = build_section(route_input(plan), DATA)
    found = []
    for row in section.rows:
        found.append(row.after)
        found += [branch.card for branch in (*row.branches, *row.kinds)]
        for outcome in row.outcomes:
            found += [outcome.card] if outcome.card is not None else []
            found += [look.card for look in outcome.looks]
    return [card for card in found if card is not None]


def _lines(card) -> list[str]:
    return [text for text in card.properties if DIFFER in text]


def _some(card) -> list[str]:
    return [slot.text for slot in (*card.prefixes, *card.suffixes) if SOME_FRACTURED in slot.note]


def test_the_plan_fractures_and_its_cards_join_items_whose_fractured_mods_differ(cards):
    assert any(_lines(card) for card in cards)


def test_a_card_whose_items_fracture_different_mods_says_it_once_and_marks_no_row(cards):
    for card in cards:
        if _lines(card):
            assert len(_lines(card)) == 1 and not _some(card), (card.properties, _some(card))
        assert len(_some(card)) <= 1, _some(card)  # two rows "fractured on some" are two fractured mods: the card's line says them


def test_the_line_names_each_fractured_mod_and_whether_every_item_holds_one():
    life, cold = "+(130-144) to maximum Life", "+(46-48)% to Cold Resistance"
    assert fractured_line([(life,), (cold,)]) == (f"each item holds one fractured mod, not the same one on every item: {life} or {cold}; what an item holds fractured stays on it",)
    assert fractured_line([(life,), (cold,), ()])[0].startswith("some items hold a fractured mod, and not the same one: ")
    # two fractured mods on one item (the model allows it; the Fracturing Orb never leaves two): never "each item holds one"
    junk = "an unwanted mod"
    assert fractured_line([(junk, junk), (cold,)]) == (f"the items hold fractured mods, not the same ones on every item: {cold} or {junk}; what an item holds fractured stays on it",)
    assert fractured_line([(life,), (life,), ()]) == ()  # one mod: its row says "fractured on some of these items"
    assert fractured_line([(), ()]) == ()
