"""#1806 (part B of #1805, now on the critical path): a route page's "On failure" line names the line of the step's list that takes its item,
where a player could match it by its share to another line (R20 step 4: "Mine Damage T1 or Burning Damage T1 lost, this step again
(≈0.6% of uses) → step 4" beside line 4, "anything else: go to step 6 (≈0.6%)", the same use's other result: the item read as going two
ways); and the list's last line, "anything else", then says what its items hold. Worked on hand-made items, as the draft of #1805 did.

Rules: OR-15, OR-18, OR-46.
"""

from types import SimpleNamespace

from crafting_system.abstraction import Status
from crafting_system.cli._route_view import FAILURE_ROW, KEPT_IN_ROW, _rows_said, _View
from crafting_system.items import Side

P, A = Status.PASSING, Status.ABSENT


def slot(kind, contribution, side=Side.SUFFIX):
    return SimpleNamespace(side=side, kind=kind, crafted=False, contribution=contribution)


class item:  # noqa: N801  (an item state: hashable by identity, as the plan's states are kept in sets)
    def __init__(self, status, *slots):
        self.status, self.slots = status, slots


ESSENCE = slot("~20", (A,))
OTHER = slot("~11", (A,))  # an unwanted suffix of another family


def edge(kind, states, lost=(), chance=0.16, to=3):
    return SimpleNamespace(kind=kind, states=tuple(states), lost=tuple(lost), chance=chance, to=to)


# R20 step 8 by hand: the Annulment takes the Mine T1 (the item holds the essence mod and one unwanted suffix) or the unwanted suffix (the
# Mine T1 stays), each on about 16% of uses; the list: 1 the target, 2 "no unwanted suffix and exactly one free suffix" (Mine T1 kept),
# 3 "anything else"
LOST = item((P, A, A), ESSENCE, OTHER)
KEPT = item((P, P, A), ESSENCE, slot("~24", (A, P, A)))
KEPT_OTHER = item((P, P, A), ESSENCE, slot("~24", (A, P, A)), OTHER)
OTHER_LAST = item((P, A, A), ESSENCE, OTHER, OTHER)


def listing(items, said, shares):
    fake = SimpleNamespace(
        decisions=lambda step: [(words, [], (), share) for words, share in zip(said, shares, strict=True)],
        decision_items=lambda step: items, decision_said=lambda step: said,
        decision_stages=lambda step: ([], [None] * len(items)), restarts=lambda edge: False,
        tier_named=lambda index: ["Essence mod", "Mine Damage T1", "Burning Damage T1"][index],
    )  # fmt: skip
    fake.failure_tied = lambda step, failing: _View.failure_tied(fake, step, failing)
    fake.kept_words = lambda step, failing: _View.kept_words(fake, step, failing)
    return wire(fake)


def wire(fake):
    """The methods that say the tie (#1978), bound to the fake."""
    for name in ("rows_said", "_first_row", "_loss_pairs", "_loss_shared"):
        setattr(fake, name, (lambda method: lambda *args, **kwargs: method(fake, *args, **kwargs))(getattr(_View, name)))
    return fake


def test_a_failure_line_names_the_line_of_the_list_that_takes_its_item_where_their_shares_could_be_matched():
    lost = edge("failure", [LOST], lost=(1,), chance=0.16)
    step = SimpleNamespace(edges=(edge("goal", [], chance=0.05, to=None), lost), number=7)
    fake = listing([[KEPT], [LOST, OTHER_LAST]], ["no unwanted suffix and exactly one free suffix", ""], [0.159, 0.45])
    assert _View.failure_rows(fake, step, [lost]) == {id(lost): (3,)}  # line 1 is the target, so "anything else" is line 3
    assert _View.kept_words(fake, step, [lost]) == ""  # the last line takes the failure item: that line names it
    assert _rows_said((3,)) == FAILURE_ROW.format(rows=3) == "; line 3 of the list above takes it"
    assert _rows_said((2, 3)) == "; lines 2 and 3 of the list above take it" and _rows_said(()) == ""
    # no target on the step: the list starts with the rows
    assert _View.failure_rows(fake, SimpleNamespace(edges=(lost,), number=7), [lost]) == {id(lost): (2,)}
    # no line of another share alike: the player has nothing to match wrongly, the failure line is left as it was
    fake = listing([[KEPT], [LOST, OTHER_LAST]], ["no unwanted suffix and exactly one free suffix", ""], [0.30, 0.45])
    assert _View.failure_rows(fake, step, [lost]) == {}
    # a list said group by group: the player finds the item's group first, and the line numbers would be many
    grouped = listing([[KEPT], [LOST, OTHER_LAST]], ["no unwanted suffix and exactly one free suffix", ""], [0.159, 0.45])
    grouped.decision_stages = lambda step: (["group A"], [0, 0])
    assert _View.failure_rows(grouped, step, [lost]) == {}
    # the share alike is the line's that takes the item: nothing to mistake either
    fake = listing([[KEPT], [LOST]], ["no unwanted suffix and exactly one free suffix", ""], [0.30, 0.16])
    assert _View.failure_rows(fake, step, [lost]) == {}


def test_the_last_line_says_what_its_items_kept_where_it_is_the_same_items_other_result():
    # R20 step 4 by hand: the failure ("Mine lost, this step again", 0.6%) lands on line 1; "anything else" (0.6%) takes the same item's
    # other result, the unwanted suffix gone and the Mine T1 kept
    lost = edge("failure", [LOST], lost=(1,), chance=0.006)
    step = SimpleNamespace(edges=(lost,), number=3)  # "this step again"
    fake = listing([[LOST], [KEPT]], ["exactly one unwanted suffix", ""], [0.21, 0.006])
    assert _View.kept_words(fake, step, [lost]) == KEPT_IN_ROW.format(names="Mine Damage T1") == " (such an item still holds Mine Damage T1)"
    assert _View.failure_rows(fake, step, [lost]) == {id(lost): (1,)}
    # the line's items hold Mine T1 or Burning T1, never both: said with "or"
    two = edge("failure", [LOST], lost=(1, 2), chance=0.006)
    fake = listing([[LOST], [item((P, P, A), ESSENCE), item((P, A, P), ESSENCE, OTHER)]], ["exactly one unwanted suffix", ""], [0.21, 0.006])
    assert _View.kept_words(fake, step, [two]) == " (such an item still holds Mine Damage T1 or Burning Damage T1)"
    # a mod every item of the line holds beside one some hold (the essence mod, lost by another failure line) is not said with "or"
    essence = edge("failure", [item((A, A, A), OTHER)], lost=(0,), chance=0.45)
    fake = listing([[LOST], [KEPT, item((P, A, P), ESSENCE)]], ["exactly one unwanted suffix", ""], [0.21, 0.006])
    fake.tier_named = lambda index: ["Essence mod", "Mine Damage T1", "Burning Damage T1"][index]
    assert _View.kept_words(fake, step, [essence, two]) == " (such an item still holds Mine Damage T1 or Burning Damage T1)"
    # an item of the line without any of them: the words would not hold on it
    fake = listing([[LOST], [KEPT, item((P, A, A), ESSENCE)]], ["exactly one unwanted suffix", ""], [0.21, 0.006])
    assert _View.kept_words(fake, step, [lost]) == ""
    # failure lines not tied (no share alike): the last line stays "anything else"
    fake = listing([[LOST], [KEPT]], ["exactly one unwanted suffix", ""], [0.21, 0.05])
    assert _View.kept_words(fake, step, [lost]) == ""


def test_the_failure_line_as_printed_ends_with_the_line_that_takes_its_item():
    """The wiring (checker): `failure_lines` prints the tie after the share, and the link keeps its place."""
    from crafting_system.cli._route_view import Line

    lost = edge("failure", [LOST], lost=(1,), chance=0.006, to=3)
    step = SimpleNamespace(edges=(lost,), number=3)
    fake = SimpleNamespace(
        phrases=lambda step, edges: [("Mine Damage T1 lost, this step again", None) for _ in edges], restarts=lambda edge: False,
        edge_phrase=lambda step, edge: ("Mine Damage T1 lost", None), loss_share=lambda step, edge: "≈0.6% of uses",
        failure_rows=lambda step, failing: {id(lost): (3,)}, link=lambda text, to: Line(text, f"#s{to}", f"→ step {to}"),
    )  # fmt: skip
    wire(fake)
    (line,) = _View.failure_lines(fake, step, [lost])
    assert line.text == "Mine Damage T1 lost, this step again (≈0.6% of uses); line 3 of the list above takes it" and line.href == "#s4"


def test_a_loss_with_several_ways_on_names_each_way_s_list_line_in_its_place():
    """Crafter on R04 step 9: "...; then Essence (≈50%); then Benchcraft (≈0.18%); then Matron (≈0.0021%); lines 4, 5 and 6 take it" read
    as line 4 for the Essence, which line 6 takes."""
    from crafting_system.cli._route_view import Line

    ways = [edge("failure", [LOST], lost=(1,), chance=share, to=to) for share, to in ((0.5, 5), (0.0018, 7), (0.000021, 11))]
    step = SimpleNamespace(edges=tuple(ways), number=8)
    tails = {id(ways[0]): "then Essence", id(ways[1]): "then Benchcraft", id(ways[2]): "then Matron"}
    fake = SimpleNamespace(
        phrases=lambda step, edges: [(f"Life T1 lost, {tails[id(each)]}", None) for each in edges], restarts=lambda edge: False,
        edge_phrase=lambda step, edge: ("Life T1 lost", None), loss_share=lambda step, edge: f"{edge.chance:.2%} of uses",
        failure_rows=lambda step, failing: {id(ways[0]): (6,), id(ways[1]): (4,), id(ways[2]): (5,)},
        link=lambda text, to: Line(text, f"#s{to}", f"→ step {to}"),
    )  # fmt: skip
    wire(fake)
    (line,) = _View.failure_lines(fake, step, ways)
    assert line.text == (
        "Life T1 lost; the item then goes on: then Essence (50.00% of uses; line 6 of the list above takes it); then Benchcraft (0.18% of uses; "
        "line 4 of the list above takes it); then Matron (0.00% of uses; line 5 of the list above takes it)"
    )
