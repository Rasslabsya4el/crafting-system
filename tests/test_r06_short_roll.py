"""R06's Divine line (`.claude/scratch/handoff-r06-divine.md`): the plan is right, the page's words were not.

R06 asks (10-12)% increased Attributes (the T1 Hunter mod) at roll 12. In the plan the other tier of its ladder, (6-9)% (T2), is an unwanted
mod, and a BELOW of the leaf is the asked tier rolled 10 or 11: the only items the Divine Orb is used on. The page named that one state three
ways ("Attributes under roll 12", "a lower tier of Attributes", "below roll 12") and never named the real lower tier. The words now:
the asked tier rolled short is "(10-12)% increased Attributes · T1, rolled 10 or 11" everywhere; the other tier is "(6-9)% increased
Attributes · T2"; "a lower tier of" is said only of a real lower tier.
"""

from types import SimpleNamespace

from crafting_system.abstraction import Status
from crafting_system.cli._route_card import _StateReader
from crafting_system.cli._route_view import SHORT_NOT_UNWANTED, _View, below_words


def stat(low, high):
    return SimpleNamespace(min=low, max=high)


def reader(min_roll, stats, tier_ok=None, ids=("Asked",), note="T1, roll 12 or more"):
    leaf = SimpleNamespace(tier_ok=tier_ok, min_roll=min_roll, mod_ids=frozenset(ids))
    fake = SimpleNamespace(
        ab=SimpleNamespace(goal=SimpleNamespace(leaves=(leaf,))),
        data=SimpleNamespace(mods={"Asked": SimpleNamespace(stats=stats)}),
        leaf=lambda index: (None, "(10-12)% increased Attributes", note),
    )
    return fake


def test_the_asked_tier_rolled_short_is_named_by_its_values():
    assert _StateReader.short_roll(reader((12,), (stat(10, 12),)), 0) == ("(10-12)% increased Attributes", "T1, rolled 10 or 11")
    assert _StateReader.short_roll(reader((11,), (stat(10, 12),)), 0)[1] == "T1, rolled 10"
    assert _StateReader.short_roll(reader((9,), (stat(6, 9),)), 0)[1] == "T1, rolled 6 to 8"
    assert _StateReader.short_roll(reader((12,), (stat(10, 12),), note="roll 12 or more"), 0)[1] == "rolled 10 or 11"  # no tier to name


def test_a_leaf_that_judges_a_tier_or_asks_several_mods_has_no_short_roll():
    # there a BELOW may be a lower tier: the words stay "a lower tier than asked or below roll 12"
    assert _StateReader.short_roll(reader((12,), (stat(10, 12),), tier_ok=frozenset({"Asked"})), 0) is None
    assert _StateReader.short_roll(reader((12,), (stat(10, 12),), ids=("Asked", "Other")), 0) is None
    assert _StateReader.short_roll(reader(None, (stat(10, 12),)), 0) is None
    assert _StateReader.short_roll(reader((10,), (stat(10, 12),)), 0) is None  # a floor at the tier's minimum: nothing is short
    crafted = reader((12,), (stat(10, 12),))
    crafted.ab.goal.leaves[0].not_crafted = True  # a crafted copy of the mod is a BELOW too: no short roll to name (checker)
    assert _StateReader.short_roll(crafted, 0) is None
    two = reader((12, 30), (stat(10, 12), stat(20, 30)))
    two.data.mods["Asked"] = SimpleNamespace(stats=(stat(10, 12), stat(20, 30)))
    assert _StateReader.short_roll(two, 0)[1] == "T1, rolled 10 or 11 or 20 to 29"  # any one stat short (checker)


class View:
    """The view's words around a leaf whose BELOW is a short roll (leaf 0) and one whose BELOW is a lower tier (leaf 1)."""

    short_words = _View.short_words
    _short_held = _View._short_held
    _other_tier = _View._other_tier
    lower_named = _View.lower_named

    def __init__(self):
        self.reader = SimpleNamespace(short_roll=lambda i: ("(10-12)% increased Attributes", "T1, rolled 10 or 11") if i == 0 else None)
        self.ab = SimpleNamespace(goal=SimpleNamespace(leaves=(None, None)))

    def _other_tiers(self, index):
        return [("Lower", "(6-9)% increased Attributes · T2")] if index == 0 else [(f"L{n}", f"tier {n}") for n in range(2, 6)]

    def leaf_name(self, index):
        return ("Attributes", "maximum Life")[index]


def state(*status):
    return SimpleNamespace(status=status)


def test_the_view_says_the_short_roll_and_the_other_tier_by_their_text():
    view = View()
    assert view.short_words(0) == "(10-12)% increased Attributes · T1, rolled 10 or 11"
    assert view.short_words(1) is None
    # R06 step 5's catch-all: every item there holds the asked tier rolled short
    assert view._short_held([state(Status.BELOW, Status.ABSENT), state(Status.BELOW, Status.PASSING)]) == view.short_words(0)
    assert view._short_held([state(Status.BELOW, Status.ABSENT), state(Status.PASSING, Status.ABSENT)]) == ""
    assert view._other_tier(0, "$Lower") == "(6-9)% increased Attributes · T2"
    assert view._other_tier(0, "~3") is None and view._other_tier(0, "$Asked") is None
    assert view.lower_named(0) == "Attributes ((6-9)% increased Attributes · T2)"
    assert view.lower_named(1) == "maximum Life"  # many lower tiers: the leaf's name alone


def test_the_list_head_names_the_short_roll_beside_the_lower_tiers():
    words = below_words(["Life"], [], ["(10-12)% increased Attributes · T1, rolled 10 or 11"])
    assert words == "a lower tier of Life (or one under the roll asked) or (10-12)% increased Attributes · T1, rolled 10 or 11"
    assert "lower tier" not in below_words([], [], ["(10-12)% increased Attributes · T1, rolled 10 or 11"])
    assert SHORT_NOT_UNWANTED.format(names="X").startswith("X is no lower tier and not unwanted")
