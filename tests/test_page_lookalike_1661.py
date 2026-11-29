"""Rows of a step's list whose items a player was told he sees alike and the plan sends on differently (#1661): where the unwanted mods
the plan tells apart (by the weights of their family, or a family it names) part them, the row becomes rows that name those mods; else
its place says the page cannot tell the items apart. Counted on the plans of 8 unseen targets and R05, R11, R24 (`.claude/scratch/tunseen/la/`):
15 such rows, 9 parted (R11 7 of 8, w0151 2 of 5, w0352 0 of 2). No number of the plan changes. Rules: OR-16, OR-18, OR-46.
"""

from dataclasses import dataclass

from crafting_system.abstraction import Status
from crafting_system.cli._route_view import ALIKE_WORDS, _View
from crafting_system.items import Side


@dataclass(frozen=True)
class Slot:
    side: Side
    kind: str
    crafted: bool = False
    contribution: tuple = (Status.ABSENT,)


@dataclass(frozen=True)
class State:
    slots: tuple
    tag: int = 0  # two states of the same slots are two items


def state(*kinds, tag=0):
    return State(tuple(Slot(Side(side), kind) for side, kind in kinds), tag)


class Fake:
    _split_by_mods = _View._split_by_mods
    _junk_types = _View._junk_types

    def _veiled(self, kind):
        return False

    def _type_names(self, side, kinds):
        return sorted({"~3": "+# to Accuracy Rating", "~4": "#% increased Light Radius", "~5": "#% increased Rarity of Items found", "IncreasedAccuracy": "+# to Accuracy Rating"}[kind] for kind in kinds)


def test_items_parted_by_an_unwanted_mod_are_said_by_that_mod():
    a, b, c = state(("suffix", "IncreasedAccuracy")), state(("suffix", "~4")), state(("suffix", "~5"))
    rows = Fake()._split_by_mods([a, b, c], {a: 7, b: 6, c: 6})
    assert rows == [("an unwanted suffix that is +# to Accuracy Rating", 7, [a]), ("", 6, [b, c])]


def test_items_no_unwanted_mod_parts_stay_one_row():
    a, b = state(("suffix", "~4")), state(("suffix", "~4"), tag=1)
    assert Fake()._split_by_mods([a, b], {a: 7, b: 6}) is None
    assert ALIKE_WORDS.startswith("the page cannot tell these items apart")
