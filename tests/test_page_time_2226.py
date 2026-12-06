"""The route page is drawn in work that grows with the plan's item states, not with their square (#2226, #2282; OR-39, OR-40).

Two stages of the page took longer than the plan itself on large plans, both counted here on hand-made large cases, by the work they do
(comparisons of items, kernels read), so that the test is the same on any machine:

- #2226: the look-alike split of a step's list (`_View._split_by_mods`) took the items a row names off the rest by a scan of the row's
  list for each item: on a plan of 183,499 states the page was still being drawn at 719 s, after a plan made in 125 s. The items are now
  taken off by hash, and the split stops as soon as it is past the `most` rows it may say (it then says nothing, as it did at its end).
- #2282: the "Why" line of each step that crafts a mod the target does not ask (`_route_purpose.effects`) read, for every such step, the
  kernels of up to `MOST_STATES` items of every step that holds the mod, with the mod and without it: 87% of R20's 1,044 s of sections. The
  figures of a step and mod (`_effect_sums`) and the chances of an item and offer (`_chances_of`) are now made once for the page.

The page's words are unchanged: the goldens and page tests stand as recorded.
"""

from dataclasses import dataclass, field
from fractions import Fraction
from types import SimpleNamespace

from items_support import DATA

from crafting_system.abstraction import Status
from crafting_system.cli import _route_purpose
from crafting_system.cli._route_view import _View
from crafting_system.items import Side

DAMAGE = "JunMaster2AllDamage2_"  # a prefix bench craft the fixture belt's targets do not ask (route_view_support)


@dataclass(frozen=True)
class Slot:
    side: Side
    kind: str
    crafted: bool = False
    contribution: tuple = (Status.ABSENT,)


COMPARED = [0]  # items compared by equality, counted


@dataclass(frozen=True, eq=False)
class State:
    slots: tuple
    tag: int = 0
    status: tuple = (Status.ABSENT,)

    def __eq__(self, other):
        COMPARED[0] += 1
        return isinstance(other, State) and (self.slots, self.tag, self.status) == (other.slots, other.tag, other.status)

    def __hash__(self):
        return hash((self.slots, self.tag, self.status))


class Splitter:
    """The look-alike split of `_View` on its own (as `test_page_lookalike_1661`), with its companion checks counted."""

    _split_by_mods = _View._split_by_mods
    _junk_types = _View._junk_types
    _junk_counts = _View._junk_counts

    def __init__(self):
        self.checks = 0

    def _companion_holds(self, leaf, state, held, wanted, counts):
        self.checks += 1
        return _View._companion_holds(leaf, state, held, wanted, counts)

    def _veiled(self, kind):
        return False

    def leaf_text(self, index):
        return "+(100-114) to maximum Life · T1"

    def _type_names(self, side, kinds):
        return sorted(f"mod {kind}" for kind in kinds)


def test_a_row_of_thousands_of_look_alike_items_is_split_with_a_handful_of_comparisons_per_item():
    n = 3000  # three places, so that the split reads its list from the top (two places take a shorter way)
    a, b, c = ([State((Slot(Side.SUFFIX, kind),), tag) for tag in range(i * n // 3, (i + 1) * n // 3)] for i, kind in enumerate(("~3", "~4", "~5")))
    state_to = {**dict.fromkeys(a, 7), **dict.fromkeys(b, 6), **dict.fromkeys(c, 5)}
    COMPARED[0] = 0
    rows = Splitter()._split_by_mods(a + b + c, state_to)
    assert rows == [("an unwanted suffix that is mod ~3", 7, a), ("an unwanted suffix that is mod ~4", 6, b), ("", 5, c)]
    # a scan of the taken items for each item compared about n * n / 3 + n * n / 9 = 4,000,000 pairs; by hash, only on a hash match
    assert COMPARED[0] <= n


def test_a_row_past_the_rows_it_may_say_stops_once_it_is_past_them():
    places, each = 60, 5  # every place its own unwanted mod: 60 rows, past the 8 a split may say, so the split says nothing
    states = [State((Slot(Side.SUFFIX, f"~{place}"),), place * each + i) for place in range(places) for i in range(each)]
    state_to = {state: state.tag // each for state in states}
    splitter = Splitter()
    assert splitter._split_by_mods(states, state_to) is None
    # each pick checks each item left once (by the one mod it holds); the split stops at its ninth row instead of reading all sixty:
    # 9,150 checks before, at most 9 * 300 now
    assert splitter.checks <= (8 + 1) * len(states)


@dataclass(frozen=True)
class Item:
    slots: tuple
    tag: int = 0
    status: tuple = (Status.ABSENT,)
    flags: object = field(default=None, compare=False)


class Kernels:
    """An abstraction whose kernel is counted: one use makes the wanted mod on half the items holding the craft, on a quarter without."""

    def __init__(self):
        self.read = 0

    def kernel(self, state, action):
        self.read += 1
        made = Fraction(1, 2) if any(slot.crafted for slot in state.slots) else Fraction(1, 4)
        return {Item(state.slots, state.tag, (Status.PASSING,)): made, state: 1 - made}


def _view(steps: int, items: int):
    craft = Slot(Side.PREFIX, DAMAGE, crafted=True)
    offer = SimpleNamespace(label="Chaos Orb", offer=SimpleNamespace(action="the action"))
    flow = SimpleNamespace(steps=[
        SimpleNamespace(
            number=n, action=SimpleNamespace(label="Chaos Orb"), weights=(1.0,) * items,
            states=tuple(Item((craft,), n * items + i) for i in range(items)),
        )
        for n in range(steps)
    ])  # fmt: skip
    plan = SimpleNamespace(offers=[offer], leaf_labels=("Life",), offer_of=lambda action: offer)
    return SimpleNamespace(
        flow=flow, plan=plan, ab=Kernels(), data=DATA, start_item=SimpleNamespace(enchantment=None),
        title_of=lambda number: f"Chaos Orb {number}", leaf_text=lambda index: "+(100-114) to maximum Life · T1",
    )


def test_the_effect_of_a_craft_is_read_once_per_item_for_the_whole_page():
    steps, items = 30, 40
    view = _view(steps, items)
    first = _route_purpose.effects(view, DAMAGE)
    assert len(first[0]) == steps and first[0][0].startswith("step 1 (Chaos Orb 1): with this craft on, 50% of uses add")
    for _ in range(steps - 1):  # the page asks it once for each step row that crafts the mod
        assert _route_purpose.effects(view, DAMAGE) == first
    # every item once with the craft and once without it: before, each of the 30 rows read them all again (72,000 kernels)
    assert view.ab.read == 2 * steps * items
