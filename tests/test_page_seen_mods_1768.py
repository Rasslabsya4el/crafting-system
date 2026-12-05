"""The page never says "cannot say what tells these apart" of items the player can tell apart (#1768, OR-16, OR-18, OR-46).

A plan with a Harvest swap tells the mod the swap acts on apart by itself (the kind "$" + mod id, `abstraction._kinds`): an amulet with the
gem and a Fire Resistance goes to the Fire-to-Lightning swap, one with a Cold Resistance to the Cold one, one with neither to a reroll. The
page read only the family types ("~n") of the unwanted mods, so these items looked alike and the row said "the page cannot say what tells
these apart" (`tests/golden/given_route_differs.html`, steps 2 and 3, six times), though the item shows the Fire or Cold Resistance. The
look-alike split (`_split_by_mods`) and the result cards (`named_cards`) now read a mod told apart by itself too, by its own text.

Through the planner's entry on the small invented target of `test_cli_route_view` (Paua Amulet: the gem and any Lightning Resistance).
"""

import pytest
from test_cli_route_view import two_leaf_plan  # noqa: F401  (fixture)
from targets_support import DATA

from crafting_system.cli._route_view import ALIKE_WORDS, _View, route_input

FIRE, COLD = "+(6-11)% to Fire Resistance", "+(6-11)% to Cold Resistance"


@pytest.fixture(scope="module")
def view(two_leaf_plan):  # noqa: F811
    return _View(route_input(two_leaf_plan), DATA, None, "", True)


def _listed(view):
    return [step for step in view.flow.steps if step.action is not None and view.decisions(step)]


def test_no_row_says_it_cannot_tell_items_apart_that_hold_a_fire_or_a_cold_resistance(view):
    steps = _listed(view)
    assert steps
    for step in steps:
        said = view.decision_said(step)
        assert not any(ALIKE_WORDS in words for words in said), said
        assert not any(ALIKE_WORDS in " ".join(str(place) for place in places) for _, places, _, _ in view.decisions(step))
    said = [words for step in steps for words in view.decision_said(step)]
    assert any(words.endswith(f"and an unwanted suffix that is {FIRE}") for words in said)
    assert any(words.endswith(f"and an unwanted suffix that is {COLD}") for words in said)


def test_each_swaps_row_goes_one_way_and_its_items_hold_the_mod_it_names(view):
    for step in _listed(view):
        rows, said, items = view.decisions(step), view.decision_said(step), view.decision_items(step)
        for (_, places, _, _), words, states in zip(rows, said, items, strict=True):
            for name in (FIRE, COLD):
                if words.endswith(f"an unwanted suffix that is {name}"):
                    assert len(places) == 1  # one place, no "on ≈65%" shares
                    kind = "$" + ("FireResist1" if name == FIRE else "ColdResist1")
                    assert all(any(slot.kind == kind for slot in state.slots) for state in states)


def test_the_card_of_a_row_below_names_its_mod_although_an_item_above_held_it_too(view):
    """The Cold row's items are those with no Fire Resistance: an item with both goes by the Fire row above, so the Cold card still names
    Cold Resistance, the sign a player reads (the list is read from the top)."""
    for step in _listed(view):
        said = view.decision_said(step)
        items = view.decision_items(step)
        places = [tuple(place for place, _ in row[1]) for row in view.decisions(step)]
        cards = view.named_cards([(view.card(states) if states else None, place, states, words) for place, states, words in zip(places, items, said)])
        for words, card in zip(said, cards, strict=True):
            for name in (FIRE, COLD):
                if words.endswith(f"an unwanted suffix that is {name}"):
                    assert card is not None and name in [slot.text for slot in card.suffixes]


def test_at_most_one_unwanted_mod_holding_the_named_one_is_that_one():
    """#1768's checker point: "at most one unwanted prefix and an unwanted prefix that is A" read as two unwanted prefixes."""
    from crafting_system.cli._route_view import _joined_said

    assert _joined_said("at most one unwanted prefix", "an unwanted prefix that is A") == "at most one unwanted prefix, the unwanted prefix being A"


def _told(data, kinds, groups=None, spawning=None):
    from types import SimpleNamespace

    fake = SimpleNamespace(
        data=data,
        ab=SimpleNamespace(_kinds=SimpleNamespace(_influence_groups=lambda: groups or {})),
        reader=SimpleNamespace(tiers=spawning if spawning is not None else {f"FireResist{n}" for n in range(1, 9)}),
    )
    return _View._told_names(fake, kinds)


@pytest.fixture(scope="module")
def real():
    from abstraction_support import real_game_data

    return real_game_data()


def test_tiers_told_apart_next_to_each_other_are_one_line_and_tiers_apart_stay_apart(real):
    """Checker on #1768: each tier of a family the plan tells apart by mod is a "$" kind of its own; a row of eight tier texts read as
    noise, and a span over a missing tier would name a mod no item of the row holds."""
    assert _told(real, ["$FireResist1"]) == ["+(6-11)% to Fire Resistance"]
    assert _told(real, ["$FireResist2", "$FireResist1"]) == ["+(6-17)% to Fire Resistance"]
    assert _told(real, ["$FireResist1", "$FireResist3"]) == ["+(6-11)% to Fire Resistance", "+(18-23)% to Fire Resistance"]


def test_a_group_of_influence_mods_is_named_by_every_mod_it_stands_for(real):
    """Checker on #1768: the kind of a group of influence mods (`_influence_groups`) is "$" + its first mod's id; an item holding a higher
    tier of the group showed another range than the row said (OR-15)."""
    groups = {"FireResist1": "FireResist1", "FireResist2": "FireResist1", "FireResist3": "FireResist1"}
    assert _told(real, ["$FireResist1"], groups) == ["+(6-23)% to Fire Resistance"]
