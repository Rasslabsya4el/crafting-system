"""Page rules from two crafters' read of R06 (page chain 5): every card under a step is one item under its own caption, a loss line says which
items lose, the target's "at least 1 of" group is on a card whose every item holds it, an open slot of the finished item is named, a wall of
names is a count, the planner's own counts are player words, an implicit asked at its top roll is the game's text.

Rules: OR-15, OR-16, OR-18, OR-46. Issues: #1683, #1032, #1562 point 2 (one item to a card), #1590 point 3 (loss lines), #1657 (the group on
the finished item), #1298 point 3 (the guide's bench finish: the target asks none), #1528 and #1696 point 1 (planner words, the fossil wall),
#1696 point 5 (the implicit).

The plans are toy plans made through the planner's entry (`make_plan`) on the toy boots of `listing_support`: a target with one mod asked by
itself and a group of one prefix and one suffix (R06's shape: its group spans both sides).
"""

import dataclasses

import pytest
from items_support import DATA  # noqa: F401  (the fixture's data loads the rules the toy plans read)
from listing_support import prices, rare_toy

from crafting_system.abstraction import Status
from crafting_system.cli import make_plan
from crafting_system.cli._route_card import card_of_states
from crafting_system.cli._route_flow import Edge
from crafting_system.cli._route_html import render_page
from crafting_system.cli._route_view import MAX_FOLDED, OPEN_NOTE, Page, _View, build_section, limit_line, route_input
from crafting_system.planner import Limit
from crafting_system.prices import PriceEntry
from crafting_system.targets import parse_target

TARGET = """\
base: Toy Listing Boots
item_level: 86
start_item:
  rarity: rare
start: given
requirements:
  - family: ToyS1
    min_tier: any
  - at_least: 1
    of:
      - family: ToyP1
        min_tier: any
      - family: ToyS2
        min_tier: any
"""


@pytest.fixture(scope="module")
def toy_plan():
    data = rare_toy()
    aim = dataclasses.replace(parse_target(TARGET, data, source="toy-one-item.yaml"), actions=("chaos-orb", "exalted-orb", "annulment-orb"))
    priced = prices(None)
    extra = {name: PriceEntry(1.0, "fixture") for name in ("Exalted Orb", "Orb of Annulment", "Chaos Orb")}
    return data, make_plan(data, aim, dataclasses.replace(priced, prices={**priced.prices, **extra}))


@pytest.fixture(scope="module")
def toy_view(toy_plan):
    data, plan = toy_plan
    return _View(route_input(plan), data, None, "", True)


def listed_step(view):
    (step,) = [step for step in view.flow.steps if step.action is not None and view.decisions(step)]
    return step


def test_a_step_with_a_list_draws_the_target_and_a_card_to_each_row_of_its_list_and_no_uncaptioned_card(toy_plan, toy_view):
    data, plan = toy_plan
    step = listed_step(toy_view)
    rows = toy_view.decisions(step)
    items = toy_view.decision_items(step)

    section = build_section(route_input(plan), data, None)
    row = section.rows[step.number]  # the page's rows: the start first, then the steps in order

    assert not row.after_drawn
    goal, *listed = row.branches
    assert goal.caption.startswith("the target (")
    assert len(listed) == len(rows)
    seen = set()
    for (words, went, _, share), states, branch in zip(rows, items, listed, strict=True):
        assert branch.caption == toy_view.row_words(step, words, went, share)  # the row's own words, its place and its share
        assert branch.card.prefixes == card_of_states(toy_view.ab, states, toy_view.reader).prefixes  # the items of that row alone
        assert branch.card.suffixes == card_of_states(toy_view.ab, states, toy_view.reader).suffixes
        assert not seen & set(states)  # no item is on two rows' cards
        seen |= set(states)
    landing = {state for edge in step.edges if edge.kind != "goal" and edge.to is not None for state in edge.states}
    assert seen == landing  # every item the step sends on is on one card

    html = render_page(Page("toy", (section,)))
    column = html.split(f'id="{row.anchor}"', 1)[1].split('<div class="ar">', 1)[0]
    cards = column.count('<div class="cd')
    captions = column.count('<div class="sd">') - column.count(">Implicit<") - column.count(">Prefixes<") - column.count(">Suffixes<")
    assert cards == captions == len(row.branches)  # a caption above every item card: none uncaptioned (the step's own card is cut off above)


def test_a_card_whose_every_item_holds_the_group_draws_it_and_a_card_that_names_its_members_does_not(toy_view):
    step = listed_step(toy_view)
    target = toy_view.card(toy_view.goal_states())
    assert [group.heading for group in target.groups] == ["at least 1 of 2 of these:"]  # Life / Armour / resistances on R06's finished belt

    ((k, members),) = toy_view._groups()
    for states in toy_view.decision_items(step):
        card = toy_view.card(states)
        meets = all(sum(state.status[i] is Status.PASSING for i in members) >= k for state in states)
        named = {slot.text for slot in (*card.prefixes, *card.suffixes) if slot.tone == "wanted"}
        assert bool(card.groups) == (meets and not named & {"+# to ToyP1", "+# to ToyS2"}), (named, meets)


def test_the_last_step_says_the_finished_item_may_keep_an_open_slot_for_a_bench_craft_the_target_does_not_ask(toy_plan):
    data, plan = toy_plan
    rows = build_section(route_input(plan), data, None).rows
    finals = [row for row in rows if any(branch.caption.startswith("the target") for branch in row.branches) or row.final]
    notes = [line.text for row in finals for field in row.fields if field.label == "Note" for line in field.lines]
    assert OPEN_NOTE in notes


def test_a_loss_line_names_the_steps_whose_items_come_holding_the_mod_when_other_items_come_without_it(toy_view):
    step = listed_step(toy_view)
    leaf = next(i for i, label in enumerate(toy_view.plan.leaf_labels) if "ToyS1" in label)
    later = [other for other in toy_view.flow.steps if other is not step and other.action is not None and any(e.to == other.number for e in step.edges)]
    assert later, "the toy plan sends items on from its listed step"
    after = later[0]
    sent = [edge for edge in step.edges if edge.to == after.number]
    holding = any(state.status[leaf] is Status.PASSING for edge in sent for state in edge.states)
    bare = any(state.status[leaf] is not Status.PASSING for edge in sent for state in edge.states)
    assert holding and bare  # the toy's step sends on items with the mod and items without it

    assert toy_view.holders(after, (leaf,)) == [step.number + 1]
    lost = Edge("failure", after.number, 0.1, tuple(state for edge in sent for state in edge.states), (leaf,))
    said, _ = toy_view.edge_phrase(after, lost)
    assert said.startswith(f"an item that comes from step {step.number + 1} holding +# to ToyS1 loses it")


def test_a_loss_line_stays_plain_when_every_item_comes_holding_the_mod(toy_view):
    step = listed_step(toy_view)
    nothing = next(i for i, label in enumerate(toy_view.plan.leaf_labels) if "ToyS1" in label)
    # the start item is given with no mod: an item that comes in holding none is the start itself, so its own step names no sender
    assert toy_view.holders(step, (nothing,)) == []


def test_a_limit_with_more_names_than_the_page_folds_is_a_count_and_its_reason():
    many = Limit("model", "Not offered", "each corrupts the item", "The plan is unaffected.", labels=tuple(f"Set {n}" for n in range(MAX_FOLDED + 4)))
    line = limit_line(many)
    assert line.more == ()
    assert f"{MAX_FOLDED + 4:,} in all" in line.text or f"and {MAX_FOLDED + 1:,} more" in line.text
    few = Limit("model", "Not offered", "each changes only the sockets", "The plan is unaffected.", labels=tuple(f"Orb {n}" for n in range(6)))
    assert len(limit_line(few).more) == 3  # a short list keeps its names, the rest folded


def test_the_planners_counts_are_said_in_player_words():
    from crafting_system.cli._limit_words import player_words

    reach = player_words("The chance of reaching each state is not shown (the plan has 714 states that can be left and come back to, and the calculation takes at most 400)")
    figures = player_words("the run's time limit was reached before the cost figures were worked out, and the work on them was stopped 2,000,000 steps of the calculation past it")
    for text in (reach, figures):
        assert "states" not in text.split("reaching each state")[-1] and "steps of the calculation" not in text and "the calculation" not in text
    assert "714 kinds of item" in reach and "at most 400" in reach
    assert figures.endswith("was stopped soon after")


def test_an_implicit_asked_at_its_top_roll_is_the_games_text_of_that_roll():
    from items_support import DATA as GAME

    from crafting_system.cli._route_card import _wanted_implicit, mod_text
    from crafting_system.targets import ImplicitRequirement

    belt = GAME.mods.get("StrengthImplicitBelt1") or next(
        mod for mod in GAME.mods.values() if len(mod.stats) == 1 and mod.stats[0].min < mod.stats[0].max and mod.text.startswith("+(")
    )
    top = belt.stats[0].max
    slot = _wanted_implicit(GAME, ImplicitRequirement("Strength", None, frozenset({belt.id}), None, (top,)))
    assert slot.text == mod_text(belt, [top]) and "(" not in slot.text and "roll" not in slot.note  # "+35 to Strength"
    lower = _wanted_implicit(GAME, ImplicitRequirement("Strength", None, frozenset({belt.id}), None, (top - 1,)))
    assert "#" in lower.text and lower.note == f"roll {top - 1} or more"
