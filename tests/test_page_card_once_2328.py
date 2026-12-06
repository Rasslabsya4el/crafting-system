"""A card of the same items in the same step is drawn once per page; the look-alike split reads each mod's holders once (#2328;
OR-39, OR-40).

A page asks the card of one list of items many times: the result of a step, the row of the step it goes to, a look-alike row of its list.
Each ask drew the card anew, reading every item again: on a plan of 183,499 states, 18 cards read 962,201 items and only 11 of the cards
were distinct. The reader of the page (`_StateReader`) now keeps each card it drew by its items and the step its lines are drawn in
(`within`), and the page's own card (`_View.card`, the card with the target's groups under it) is kept the same way.

The look-alike split of a step's list (`_View._split_by_mods`), at its level of a mod beside another unwanted mod, read the holders of one
mod and checked the other on each, for every pair of mods; the holders of each mod are now one row of flags, one per item left, and a
pair is the AND of two rows.

Counted here by the items a drawn card reads and the checks the split makes, so the test is the same on any machine. The page's words
are unchanged: the goldens and page tests stand as recorded, and the card given again is the card drawn.
"""

from collections import Counter

from test_page_one_item_tpage9 import toy_plan, toy_view  # noqa: F401  (fixtures)

from crafting_system.cli import _route_card, _route_view
from crafting_system.cli._route_card import _StateReader, card_of_states
from crafting_system.cli._route_view import _View, build_section, route_input


class _Drawn:
    """Counts the cards `card_of_states` draws and the items they read, the cards asked of it by (items, step scope), and the page's own
    card (`_View.card`) asked."""

    def __init__(self, monkeypatch):
        self.drawn = 0
        self.read = 0
        self.asked: Counter = Counter()
        self.page_asked: Counter = Counter()
        draw, ask, page_card = _route_card._card_of_states, _route_card.card_of_states, _View.card

        def drawing(ab, states, reader):
            self.drawn += 1
            self.read += len(states)
            return draw(ab, states, reader)

        def asking(ab, states, reader=None):
            self.asked[(tuple(states), reader._scope if reader is not None else None)] += 1
            return ask(ab, states, reader)

        def page_asking(view, states):
            self.page_asked[(tuple(states), view.reader._scope)] += 1
            return page_card(view, states)

        monkeypatch.setattr(_route_card, "_card_of_states", drawing)
        monkeypatch.setattr(_route_card, "card_of_states", asking)
        monkeypatch.setattr(_route_view, "card_of_states", asking)
        monkeypatch.setattr(_View, "card", page_asking)


def test_the_card_of_the_same_items_in_the_same_step_is_drawn_once_and_given_again(toy_view):
    ab = toy_view.ab
    reader = _StateReader(ab, toy_view.start_item, toy_view.forced, toy_view.plan.target.influences)
    reader.scopes = toy_view.reader.scopes
    states = list(toy_view.goal_states()) or [toy_view.plan.start]
    read = Counter()
    real = reader.read

    def counted(state):
        read[state] += 1
        return real(state)

    reader.read = counted
    first = card_of_states(ab, states, reader)
    assert sum(read.values()) == len(states)
    again = card_of_states(ab, list(states), reader)  # another list of the same items
    assert again is first and sum(read.values()) == len(states)  # before: every ask read every item again
    # within a step the lines may be drawn otherwise (an essence's mod says its tier, #1778): the card of that step is its own
    reader.within({"no such mod": True}, card_of_states, ab, states, reader)
    assert sum(read.values()) == 2 * len(states)
    reader.within({"no such mod": True}, card_of_states, ab, states, reader)
    assert sum(read.values()) == 2 * len(states)
    fresh = _StateReader(ab, toy_view.start_item, toy_view.forced, toy_view.plan.target.influences)
    assert card_of_states(ab, states[::-1], reader) == card_of_states(ab, states[::-1], fresh)  # the card kept is the card drawn


def test_a_page_draws_each_card_of_the_same_items_in_the_same_step_once(toy_plan, monkeypatch):
    data, plan = toy_plan
    counted = _Drawn(monkeypatch)
    section = build_section(route_input(plan), data, None)
    assert section.rows
    asked = sum(counted.page_asked.values())
    assert asked > len(counted.page_asked), "the toy page asks some card twice"  # the case of the ticket: else the test shows nothing
    # one card per distinct (items, step scope), each reading its items once: before, every ask drew its card and read its items again
    assert counted.drawn == len(counted.asked)
    assert counted.read == sum(len(states) for states, _ in counted.asked)


def test_a_row_parted_only_by_pairs_of_unwanted_mods_is_split_without_reading_the_holders_of_each_pair():
    """The look-alike split (`_View._split_by_mods`) at its last level, a mod beside another unwanted mod: each pair read the items of one
    mod and checked the other on each, for every pair. The holders of each mod are now one row of flags, and a pair is the AND of two."""
    from test_page_time_2226 import Slot, Splitter, State

    from crafting_system.items import Side

    kinds, each = 8, 20  # every item holds two unwanted suffixes; no mod alone, no count and no wanted mod parts the places
    states, state_to = [], {}
    for x in range(1, kinds + 1):
        for y in range(x + 1, kinds + 1):
            for _ in range(each):
                state = State((Slot(Side.SUFFIX, f"~{x}"), Slot(Side.SUFFIX, f"~{y}")), len(states))
                states.append(state)
                state_to[state] = 0 if (x, y) in ((1, 2), (3, 4)) else 1 if x < 5 else 2
    splitter = Splitter()
    rows = splitter._split_by_mods(states, state_to)
    # the rows main drew before this change, unchanged
    assert [(words, to, len(taken), min(state.tag for state in taken)) for words, to, taken in rows] == [
        ("an unwanted suffix that is mod ~1 and another that is mod ~3, mod ~4, mod ~5, mod ~6, mod ~7 or mod ~8", 1, 120, 20),
        ("an unwanted suffix that is mod ~1", 0, 20, 0),
        ("an unwanted suffix that is mod ~2", 1, 120, 140),
        ("an unwanted suffix that is mod ~3 and another that is mod ~5, mod ~6, mod ~7 or mod ~8", 1, 80, 280),
        ("an unwanted suffix that is mod ~3", 0, 20, 260),
        ("an unwanted suffix that is mod ~4", 1, 80, 360),
        ("", 2, 120, 440),
    ]
    # before: 15,120 checks of an item for a pair's other mod; a pair is now the AND of the two mods' rows of flags
    assert splitter.checks <= len(states)
