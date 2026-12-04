"""#1978: a failure line that lands on several list lines pairs each lost mod with its line (R20 step 8: "one of these lost: Burning Damage
T1; Area Damage T1, this step again; lines 2 and 5 of the list above take it" did not say Area lost goes by line 2 and Burning by line 5),
and two failure lines that lose the same mod and go on by different list lines say each line's words (R20 step 8: Mine lost goes by line 3
or line 4, which differ by what else the item holds). Worked on hand-made items, as #1806's tests.

Rules: OR-15, OR-18, OR-46.
"""

from types import SimpleNamespace

from crafting_system.abstraction import Status
from crafting_system.cli._route_view import _View

P, A = Status.PASSING, Status.ABSENT
NAMES = ["Essence mod", "Mine Damage T1", "Burning Damage T1", "Area Damage T1"]


class item:  # noqa: N801  (an item state, hashable by identity)
    def __init__(self, status):
        self.status = status


def edge(states, lost, to=8, chance=0.0024):
    return SimpleNamespace(kind="failure", states=tuple(states), lost=tuple(lost), chance=chance, to=to)


def view(items, said):
    fake = SimpleNamespace(
        decisions=lambda step: [(words, [], (), 0.1) for words in said], decision_said=lambda step: said,
        decision_items=lambda step: items, restarts=lambda edge: False, tier_named=lambda index: NAMES[index],
    )  # fmt: skip
    fake._first_row = lambda step: _View._first_row(fake, step)
    fake._loss_pairs = lambda step, edge, taken: _View._loss_pairs(fake, step, edge, taken)
    fake._loss_shared = lambda edge, rows, failing: _View._loss_shared(fake, edge, rows, failing)
    return fake


NO_AREA = item((P, P, P, A))
NO_BURNING = item((P, P, A, P))
STEP = SimpleNamespace(edges=())


def test_a_loss_of_one_of_two_mods_on_two_list_lines_pairs_each_mod_with_its_line():
    lost = edge([NO_AREA, NO_BURNING], lost=(2, 3))
    fake = view([[], [NO_AREA], [], [], [NO_BURNING]], ["a", "b", "c", "d", "e"])
    said = _View.rows_said(fake, STEP, lost, {id(lost): (2, 5)}, [lost])
    assert said == "; lines 2 and 5 of the list above take it: an item left without Area Damage T1, line 2; one left without Burning Damage T1, line 5"


def test_an_item_left_without_both_is_said_so_and_not_paired_with_one_lost_mod():
    # R20 step 8 as drawn: line 2 takes items left without Area alone and items left without both; line 5 only items without both
    both, both_too = item((P, P, A, A)), item((P, P, A, A))
    lost = edge([NO_AREA, both, both_too], lost=(2, 3))
    fake = view([[NO_AREA, both], [both_too]], ["a", "b"])
    assert _View.rows_said(fake, STEP, lost, {id(lost): (1, 2)}, [lost]) == (
        "; lines 1 and 2 of the list above take it: an item left without Area Damage T1, line 1; "
        "one left without Burning Damage T1 and Area Damage T1, lines 1 and 2"
    )
    same = edge([both, both_too], lost=(2, 3))  # every item left without the same mods: the plain words
    assert _View.rows_said(fake, STEP, same, {id(same): (1, 2)}, [same]) == "; lines 1 and 2 of the list above take it"


def test_two_failure_lines_of_one_lost_mod_say_the_words_of_their_list_lines():
    no_mine = item((P, A, P, P))
    no_either = item((P, A, A, P))
    mine = edge([no_mine], lost=(1,), to=5)
    either = edge([no_either], lost=(1, 2), to=7)
    rows = {id(mine): (4,), id(either): (3,)}
    fake = view([[], [], [no_either], [no_mine]], ["a", "b", "no Mine Damage T1, no Burning Damage T1 and all three prefixes full",
                                                    "no Mine Damage mod of any roll and all three prefixes full"])
    assert _View.rows_said(fake, STEP, mine, rows, [mine, either]) == (
        "; line 4 of the list above takes it (its items: no Mine Damage mod of any roll and all three prefixes full)"
    )
    assert _View.rows_said(fake, STEP, either, rows, [mine, either]).endswith("(its items: no Mine Damage T1, no Burning Damage T1 and all three prefixes full)")
    alone = {id(mine): (4,)}
    assert _View.rows_said(fake, STEP, mine, alone, [mine]) == "; line 4 of the list above takes it"


def test_the_pairs_count_the_target_as_line_1_where_the_step_can_make_it():
    lost = edge([NO_AREA, NO_BURNING], lost=(2, 3))
    fake = view([[NO_AREA], [], [NO_BURNING]], ["a", "b", "c"])
    goal = SimpleNamespace(edges=(SimpleNamespace(kind="goal"),))
    said = _View.rows_said(fake, goal, lost, {id(lost): (2, 4)}, [lost])
    assert said == "; lines 2 and 4 of the list above take it: an item left without Area Damage T1, line 2; one left without Burning Damage T1, line 4"
