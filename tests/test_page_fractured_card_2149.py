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
DIFFER = "fractured mod"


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
    assert fractured_line([(life,), (cold,)]) == (f"one fractured mod on each item, which one differs: {life} or {cold}; a fractured mod stays on the item",)
    assert fractured_line([(life,), (cold,), ()]) == (f"one fractured mod on some items, none on the others: {life} or {cold}; a fractured mod stays on the item",)
    # two fractured mods on one item (the model allows it; the Fracturing Orb never leaves two): never "one fractured mod"
    junk = "an unwanted mod"
    assert fractured_line([(junk, junk), (cold,)]) == (f"fractured mods on the items, which differ: {cold} or {junk}; a fractured mod stays on the item",)
    assert fractured_line([(life,), (life,), ()]) == ()  # one mod: its row says "fractured on some of these items"
    assert fractured_line([(), ()]) == ()


def test_a_side_where_each_item_holds_one_of_several_fractured_mods_names_them_in_one_fractured_slot(cards):
    """Every item one fractured wanted mod on one side, not the same: one slot "one of A / B" marked fractured, and no line (the slot says
    it). The invented belt's cards always join some items with no fractured mod, so they carry the line; R13's page has such slots."""
    for card in cards:
        fractured = [slot for slot in (*card.prefixes, *card.suffixes) if "fractured" in slot.marks and slot.text.startswith("one of")]
        if fractured and not any("fractured" in slot.marks for slot in (*card.prefixes, *card.suffixes) if slot not in fractured):
            assert not _lines(card), card


def test_the_one_of_slot_takes_the_fractured_row_of_each_item_from_its_own_rows():
    from crafting_system.cli._route_card import Slot, _fractured_one_of

    fire = Slot("+(46-48)% to Fire Resistance", "wanted", ("fractured",), "T1")
    cold = Slot("+(46-48)% to Cold Resistance", "wanted", ("fractured",), "T1")
    junk = Slot("any mod", "any")
    rows, rest, said = _fractured_one_of([], [[fire, junk], [cold]])
    assert said and rows == [Slot("one of +(46-48)% to Cold Resistance / +(46-48)% to Fire Resistance", "wanted", ("fractured",), "T1")]
    assert rest == [[junk], []]
    assert _fractured_one_of([], [[fire], []])[2] is False  # an item with none on this side: the card's line says it

