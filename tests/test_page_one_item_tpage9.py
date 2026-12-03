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
from crafting_system.cli._route_card import ANY_MOD, card_of_states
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
        # the items of that row alone; a slot that names the sign the row turns on is one of its "any mod" slots (#1910)
        unnamed = lambda slots: tuple(ANY_MOD if slot.note.endswith(" this result turns on") else slot for slot in slots)
        assert unnamed(branch.card.prefixes) == card_of_states(toy_view.ab, states, toy_view.reader).prefixes
        assert unnamed(branch.card.suffixes) == card_of_states(toy_view.ab, states, toy_view.reader).suffixes
        assert not seen & set(states)  # no item is on two rows' cards
        seen |= set(states)
    landing = {state for edge in step.edges if edge.kind != "goal" and edge.to is not None for state in edge.states}
    assert seen == landing  # every item the step sends on is on one card

    # the page draws a result card to each outcome of the step's numbered list, its caption inside it, and no uncaptioned card (#1709 rule 7)
    assert len(row.outcomes) == len(row.branches)
    assert row.outcomes[0].final and row.outcomes[0].card in (toy_view.finished_card(), row.branches[0].card)  # the target's card where the joined one hides a mod (H6)
    for outcome, branch in zip(row.outcomes[1:], row.branches[1:], strict=True):
        assert outcome.card is not None and outcome.card.prefixes == branch.card.prefixes and outcome.card.suffixes == branch.card.suffixes
    html = render_page(Page("toy", (section,)))
    column = html.split(f'id="{row.anchor}"', 1)[1].split('<div class="ar">', 1)[0].split("</h3>", 1)[1].split('<div class="cards">', 1)[1]
    cards = column.count('<div class="cd')
    captions = column.count('<div class="cap">Result ')
    # a caption inside every item card: none uncaptioned; a result of several kinds of item has a heading box and a card per kind (#1725)
    assert cards == captions == sum(len(outcome.looks) + 1 if outcome.looks else 1 for outcome in row.outcomes)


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
    assert "714" not in reach and "too many ways" in reach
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


def test_no_open_slot_note_on_a_target_that_asks_a_bench_craft():
    """The plan pays a bench craft there: "the target asks for none" would be untrue (checker on the bench-craft golden)."""
    from items_support import DATA as GAME
    from items_support import roll
    from route_view_support import COLD_REQ, belt, hand_input
    from test_cli_route_view import DAMAGE_REQ, FRACTURED_COLD, bench_damage

    section = build_section(hand_input(belt(FRACTURED_COLD, roll("LifeRegeneration1")), (COLD_REQ, DAMAGE_REQ), bench_damage), GAME)
    notes = [line.text for row in section.rows for field in row.fields if field.label == "Note" for line in field.lines]
    assert OPEN_NOTE not in notes


def test_the_open_slot_note_is_on_one_row_only(toy_plan):
    data, plan = toy_plan
    rows = build_section(route_input(plan), data, None).rows
    said = [row.number for row in rows for field in row.fields if field.label == "Note" for line in field.lines if line.text == OPEN_NOTE]
    assert len(said) == 1


def test_a_loss_line_counts_the_steps_own_kept_items_holding_a_mod_it_cannot_give(toy_plan):
    data, plan = toy_plan
    view = _View(route_input(plan), data, None, "", True)
    step = listed_step(view)
    leaf = next(i for i, label in enumerate(view.plan.leaf_labels) if "ToyS1" in label)
    later = next(other for other in view.flow.steps if other is not step and other.action is not None and any(e.to == other.number for e in step.edges))
    kept = [state for edge in step.edges if edge.to == later.number for state in edge.states if state.status[leaf] is Status.PASSING]
    probe = dataclasses.replace(later, edges=(*later.edges, Edge("again", later.number, 0.1, tuple(kept))))  # its own uses keep items holding it
    steps = list(view.flow.steps)
    steps[later.number - 1] = probe
    view.flow = dataclasses.replace(view.flow, steps=tuple(steps))

    senders = view.holders(probe, (leaf,))
    gives = leaf not in view.foreign(probe, [leaf])
    assert senders == ([step.number + 1] if gives else [step.number + 1, later.number + 1])
    if not gives:
        assert "this step itself" in view.edge_phrase(probe, Edge("failure", later.number, 0.1, tuple(kept), (leaf,)))[0]


def test_groups_on_a_card_are_paired_with_the_targets_by_their_leaves_not_by_their_size():
    """Two groups with the larger k first: the card's heading must be its own group's (checker: `_groups` was sorted by k)."""
    data = rare_toy()
    extra = "  - at_least: 2\n    of:\n      - family: ToyP2\n        min_tier: any\n      - family: ToyP3\n        min_tier: any\n      - family: ToyS3\n        min_tier: any\n"
    two = TARGET.replace("requirements:\n", "requirements:\n" + extra)
    aim = dataclasses.replace(parse_target(two, data, source="toy-two-groups.yaml"), actions=("chaos-orb",))
    priced = prices(None)
    plan = make_plan(data, aim, dataclasses.replace(priced, prices={**priced.prices, "Chaos Orb": PriceEntry(1.0, "fixture")}))
    view = _View(route_input(plan), data, None, "", True)
    card = view.card(view.goal_states())
    for group in card.groups:
        k = int(group.heading.split()[2])
        ((_, leaves),) = [g for g in view._groups() if len(g[1]) == len(group.members)]
        assert all(sum(state.status[i] is Status.PASSING for i in leaves) >= k for state in view.goal_states())
    assert card.groups, "the finished item holds both groups and no slot names them"


def test_a_roll_asked_under_a_catalyst_quality_says_what_the_game_shows():
    from items_support import DATA as GAME

    from crafting_system.actions.catalyst import MATCH_BY_TAGS, boosts
    from crafting_system.cli._route_card import ItemCard, Slot, _wanted_implicit, mod_text, with_shown
    from crafting_system.data import StatRange
    from crafting_system.items.quality import CatalystType
    from crafting_system.targets import ImplicitRequirement, QualityRequirement

    intrinsic = CatalystType("intrinsic")
    like = next(mod for mod in GAME.mods.values() if boosts(mod, intrinsic))
    belt = dataclasses.replace(
        like, id="ToyStrengthImplicit", text="+(25-35) to Strength", stats=(StatRange("additional_strength", 25, 35),),
        implicit_tags=(MATCH_BY_TAGS.value["intrinsic"][0],),
    )  # fmt: skip
    data = dataclasses.replace(GAME, mods={**GAME.mods, belt.id: belt})
    wish = ImplicitRequirement("Strength", None, frozenset({belt.id}), None, (35,))
    target = type("T", (), {"quality": QualityRequirement(intrinsic, 20), "implicits": (wish,), "requirements": ()})()
    card = ItemCard("Heavy Belt", ("Rare", "Intrinsic catalyst quality 20% or more"), (_wanted_implicit(data, wish),), (), (), ())
    (slot,) = with_shown(card, data, target).implicits
    assert slot.text == mod_text(belt, [35]) and slot.note == f"shows {mod_text(belt, [42])} at 20% quality"  # +35 shows +42
    bare = ItemCard("Heavy Belt", ("Rare",), (Slot(slot.text, "wanted"),), (), (), ())
    assert with_shown(bare, data, target) == bare  # no quality on the item yet: nothing is said under it


def test_a_line_of_a_leaf_of_several_tiers_says_what_its_quality_shows_too():
    # R05 (read13, both readers): the fractured "+(13-16) to all Attributes", a leaf of any tier, said nothing of the 20% quality while the
    # Strength beside it said "+(61-69)": a catalyst scales both, so a line naming one tier of such a leaf says it as well
    from items_support import DATA as GAME

    from crafting_system.actions.catalyst import MATCH_BY_TAGS, boosts
    from crafting_system.cli._route_card import ItemCard, Slot, with_shown
    from crafting_system.data import StatRange
    from crafting_system.items.quality import CatalystType
    from crafting_system.targets import QualityRequirement, Requirement

    intrinsic = CatalystType("intrinsic")
    like = next(mod for mod in GAME.mods.values() if boosts(mod, intrinsic))
    tiers = [
        dataclasses.replace(like, id=f"ToyAllAttributes{n}", text=text, stats=(StatRange("additional_all_attributes", low, high),))
        for n, (text, low, high) in enumerate((("+(13-16) to all Attributes", 13, 16), ("+(9-12) to all Attributes", 9, 12)))
    ]
    data = dataclasses.replace(GAME, mods={**GAME.mods, **{mod.id: mod for mod in tiers}})
    assert all(boosts(mod, intrinsic) for mod in tiers)
    leaf = Requirement(None, tiers[0].id, frozenset(mod.id for mod in tiers))  # any tier: no roll asked
    target = type("T", (), {"quality": QualityRequirement(intrinsic, 20), "implicits": (), "requirements": (leaf,)})()
    held = Slot("+(13-16) to all Attributes", "wanted", ("fractured",), "T1")
    card = ItemCard("Ring", ("Rare", "Intrinsic catalyst quality 20% or more"), (), (), (), (held,))
    (slot,) = with_shown(card, data, target).suffixes
    assert slot.note == "T1, shows +(15-19) to all Attributes at 20% quality"  # 13 and 16 at 20% quality: 15.6 and 19.2, rounded down
