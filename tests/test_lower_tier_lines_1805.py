"""#1805: R20's lists said "no Mine Damage mod of any roll" of items that hold a lower tier of it (T2, T3), which the plan counts as the
one unwanted suffix (part B of the ticket, the failure lines, is left for after the launch). Worked on hand-made items: a leaf that takes Mine Damage T1 only, whose lower tiers the plan holds by the
family type "~24" as a mod the target does not need (read13/trace/r20_lower.out).
"""

from types import SimpleNamespace

from crafting_system.abstraction import Status
from crafting_system.cli._route_view import LOWER_IN_ROW, _View
from crafting_system.items import Side

P, A = Status.PASSING, Status.ABSENT
MINE = SimpleNamespace(id="MineT1", families=("MineSupported",), generation_type="suffix", domain="item", is_essence_only=False)


def slot(kind, contribution, side=Side.SUFFIX):
    return SimpleNamespace(side=side, kind=kind, crafted=False, contribution=contribution)


class item:  # noqa: N801  (an item state: hashable by identity, as the plan's states are kept in sets)
    def __init__(self, status, *slots):
        self.status, self.slots = status, slots


def view(**more):
    """A view of one leaf (Mine Damage T1, a suffix) whose lower tiers the plan holds as junk of the family type "~24"."""
    fake = SimpleNamespace(
        ab=SimpleNamespace(goal=SimpleNamespace(leaves=(SimpleNamespace(mod_ids=frozenset({"MineT1"})),))),
        data=SimpleNamespace(mods={"MineT1": MINE}), forced=(), leaf_group=lambda index: None, _leaf_family_forced=lambda index: False,
        _veiled=lambda kind: False, _type_families=lambda side, kind: ["MineSupported"] if kind == "~24" else ["Other"],
        _lower_tiers=lambda index, mod: True, _slot_families=lambda slot: frozenset(),
        leaf_text=lambda index: "(31-35)% increased Mine Damage / Socketed Gems are Supported by Level 20 Trap And Mine Damage · T1",
        leaf_name=lambda index: "Mine Damage",
    )  # fmt: skip
    fake.lower_as_junk = lambda states: _View.lower_as_junk(fake, states)
    fake._row_lower = lambda states: _View._row_lower(fake, states)
    fake._lower_held = lambda index, states: _View._lower_held(fake, index, states)
    fake.tier_named = lambda index: _View.tier_named(fake, index)
    fake.__dict__.update(more)
    return fake


ESSENCE = slot("~20", (A,))
T3_MINE = slot("~24", (A,))  # a lower tier of Mine Damage: the plan's unwanted suffix
OTHER = slot("~11", (A,))  # an unwanted suffix of another family


def test_no_mine_mod_of_any_roll_only_where_no_item_holds_a_lower_tier_of_it():
    clean = [item((A,), ESSENCE, OTHER)]
    lower = [item((A,), ESSENCE, OTHER), item((A,), ESSENCE, T3_MINE)]  # step 4 row 3: one unwanted suffix, here a T3 Mine
    assert _View._absent_said(view(), 0, clean) is True  # "no Mine Damage mod of any roll" holds
    assert _View._absent_said(view(), 0, lower) is False  # a T3 Mine Damage is a Mine Damage mod of some roll
    assert _View._lower_held(view(), 0, lower) is True and _View._lower_held(view(), 0, clean) is False
    assert _View._lower_held(view(), 0, [item((P,), slot("~24", (P,)))]) is False  # the T1 itself: the row asks it, not its absence
    assert _View._lower_held(view(leaf_group=lambda index: (1, (0, 1))), 0, lower) is False  # a group's member is said by its group
    assert _View.tier_named(view(), 0) == "Mine Damage T1"


def test_the_row_says_the_asked_tier_absent_and_that_its_count_holds_the_lower_tier():
    fake = view()
    lower = [item((A,), ESSENCE, T3_MINE)]
    parts = _View._lower_in_row(fake, ["no Mine Damage T1", "exactly one unwanted suffix"], lower)
    assert parts == ["no Mine Damage T1", "exactly one unwanted suffix" + LOWER_IN_ROW.format(names="Mine Damage", side="suffix")]
    assert parts[1] == "exactly one unwanted suffix (a lower tier of Mine Damage counts as an unwanted suffix)"
    # a row that says "no Mine Damage mod of any roll" (no item holds a lower tier) gets no such words
    assert _View._lower_in_row(fake, ["no Mine Damage mod of any roll", "exactly one unwanted suffix"], [item((A,), ESSENCE, OTHER)]) == [
        "no Mine Damage mod of any roll", "exactly one unwanted suffix"]
