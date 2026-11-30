"""Two stops of the second whole read (read13/tally2.md, 527bef2a): R20's readers.

* Step 2 "Check the mods the Awakener's Orb gave … whatever mods it came with, go on with Essence of Horror" named no action: when every
  item of the first draw goes on to one step, whatever it came with, the step says there is nothing to check and that nothing is used.
* Steps 6 and 11 named no line for an item holding a lower tier of a wanted mod (neither "unwanted" nor "no … mod of any roll"): a list
  whose items may hold one says how such an item reads its lines (`LOWER_TIER_RULE`).
"""

from types import SimpleNamespace

from crafting_system.actions import DRAW_LABEL
from crafting_system.cli._route_view import LOWER_TIER_RULE, _View, below_words, lower_tier_head


def step(label, *edges):
    return SimpleNamespace(action=SimpleNamespace(label=label), edges=edges)


def edge(kind, to):
    return SimpleNamespace(kind=kind, to=to)


def test_a_first_draw_that_goes_one_way_has_nothing_to_check():
    one = edge("forward", 2)
    assert _View.draw_one_way(step(DRAW_LABEL, one, edge("forward", 2))) is one  # every item to step 3, whatever it holds
    assert _View.draw_one_way(step(DRAW_LABEL, one, edge("forward", 4))) is None  # two places: the player reads which
    assert _View.draw_one_way(step(DRAW_LABEL, one, edge("failure", 0))) is None  # a listing that is lost: something to check
    assert _View.draw_one_way(step(DRAW_LABEL, edge("goal", None))) is None  # a listing that is already the target
    assert _View.draw_one_way(step("Exalted Orb", one)) is None  # any other step


def test_a_list_says_how_an_item_with_a_lower_tier_reads_it_where_a_line_asks_what_it_does_not_fit():
    head = "After each use look at the item."
    r20 = ["no Mine Damage mod of any roll and two free prefixes", "exactly one unwanted suffix", None]  # step 11's kinds of line
    life = below_words(["Life"], [])
    assert life == "a lower tier of Life (or one under the roll asked)"
    assert lower_tier_head(head, r20, life) == head + LOWER_TIER_RULE.format(names=life)  # it names the mods it speaks of (audit 103)
    # R06: Attributes' lower tiers are unwanted there, its "below" is the roll only: said as such, never "a lower tier of Attributes" too
    assert below_words(["Life", "Armour"], ["Attributes"]) == "a lower tier of Life or Armour (or one under the roll asked) or an Attributes mod under the roll asked"
    assert lower_tier_head(head, r20, "") == head  # no item there holds a lower tier
    assert lower_tier_head(head, ["it has +(100-114) to maximum Life · T1", None], life) == head  # R05's list: no line it does not fit
    assert '"of some roll"' in LOWER_TIER_RULE and '"unwanted"' in LOWER_TIER_RULE and "anything else" in LOWER_TIER_RULE


def test_the_draw_step_words_when_nothing_is_checked():
    from crafting_system.cli._route_view import MADE_NO_CHECK_TITLE, NO_CHECK_TITLE

    assert MADE_NO_CHECK_TITLE.startswith("Nothing to check") and NO_CHECK_TITLE.startswith("Nothing to check")


def test_a_junk_slot_of_a_wanted_family_type_is_said_a_lower_tier_counted_unwanted():
    # audit 102 / read13/trace/r20_lower.out: R20's leaves take only T1; a T3 Mine Damage is held by its family type "~24" with no contribution,
    # i.e. as a mod the target does not need, and the steps send it by their "unwanted" lines
    from crafting_system.abstraction import Status
    from crafting_system.cli._route_player import HOW_TO_READ, LOWER_NEVER, LOWER_SEE_BELOW
    from crafting_system.cli._route_view import LOWER_AS_UNWANTED, LOWER_AS_UNWANTED_LEGEND
    from crafting_system.items import Side

    mine = SimpleNamespace(id="MineT1", families=("MineSupported",), generation_type="suffix", domain="item", is_essence_only=False)
    families = {"~24": ["MineSupported"], "~20": ["MineSupported"]}  # ~20: the same family name on the other side's type (R20's Socketed Gems)

    def view(lower=True):
        return SimpleNamespace(
            ab=SimpleNamespace(goal=SimpleNamespace(leaves=(SimpleNamespace(mod_ids=frozenset({"MineT1"})),))),
            data=SimpleNamespace(mods={"MineT1": mine}), _veiled=lambda kind: False,
            _type_families=lambda side, kind: families.get(kind, ["Other"]), _lower_tiers=lambda index, mod: lower,
        )  # fmt: skip

    def state(kind, contribution, side=Side.SUFFIX):
        return SimpleNamespace(slots=(SimpleNamespace(side=side, kind=kind, crafted=False, contribution=(contribution,)),))

    assert _View.lower_as_junk(view(), [state("~24", Status.ABSENT)]) == [0]  # a T3 Mine: the plan's junk of Mine's family type
    assert _View.lower_as_junk(view(), [state("~24", Status.PASSING)]) == []  # the T1 itself
    assert _View.lower_as_junk(view(), [state("~11", Status.ABSENT)]) == []  # junk of another family
    assert _View.lower_as_junk(view(), [state("~20", Status.ABSENT, Side.PREFIX)]) == []  # a prefix of the family's name: another mod
    assert _View.lower_as_junk(view(lower=False), [state("~24", Status.ABSENT)]) == []  # the leaf takes every tier its family has
    for crafted in ({"domain": "crafted"}, {"is_essence_only": True}):  # a bench craft's or an essence's own mod: a rolled one is no lower tier
        mine.__dict__.update(crafted)
        assert _View.lower_as_junk(view(), [state("~24", Status.ABSENT)]) == []
        mine.__dict__.update(domain="item", is_essence_only=False)
    assert "counts as an unwanted mod" in LOWER_AS_UNWANTED and "{names}" in LOWER_AS_UNWANTED_LEGEND
    assert LOWER_NEVER in HOW_TO_READ and "lower tier of a wanted mod are never" not in HOW_TO_READ.replace(LOWER_NEVER, LOWER_SEE_BELOW)
