"""A long list said group by group (#1664): the items first parted by what a player sees first on them (which wanted mods they hold),
then a first-match list per group (`cli/_route_decide.staged_list`), on hand-made tables.

The groups part the items, so a group's rows must send each of its items where its own branch goes (checked item by item), and a group
folded on the page as a rarer one hides no row another group's items need.
"""

import itertools

import numpy as np

from crafting_system.cli._route_decide import decision_list, staged_check, staged_list


def _table():
    """Items of 4 groups (two wanted mods held or not) x 4 counts of an unwanted suffix (0-3): where each goes depends on both, by a rule
    that differs per group, so one flat list needs many rows. Conditions: 0-1 "with mod A/B", 2-5 "with exactly n unwanted suffixes"."""
    items = list(itertools.product((0, 1), (0, 1), range(4)))
    tests = np.zeros((6, len(items)), dtype=bool)
    labels = np.zeros(len(items), dtype=np.int64)
    mass = np.zeros(len(items))
    stage = np.zeros((len(items), 2), dtype=bool)
    weights = {(0, 0): 0.7, (1, 0): 0.22, (0, 1): 0.05, (1, 1): 0.03}
    for i, (a, b, junk) in enumerate(items):
        tests[0, i], tests[1, i], tests[2 + junk, i] = a, b, True
        stage[i] = (a, b)
        labels[i] = (a * 2 + b + junk) % 4  # four places, the rule shifted per group
        mass[i] = weights[(a, b)] / 4
    return tests, labels, mass, stage


def _first(rows, tests, i, at):
    return next(label for conditions, label, s in rows if s == at and (conditions is None or all(tests[c, i] for c in conditions)))


def test_every_item_meets_its_own_place_first_in_its_group():
    tests, labels, mass, stage = _table()
    flat = decision_list(tests, labels, mass)

    staged = staged_list(flat, tests, labels, mass, stage)

    assert staged is not None
    rows, stages = staged
    assert sum(mask.astype(int) for *_, mask in stages).tolist() == [1] * labels.size  # the groups part the items
    for i in range(labels.size):
        (at,) = [s for s, (*_, mask) in enumerate(stages) if mask[i]]
        assert _first(rows, tests, i, at) == labels[i]
    # a group's rows read only its own items: the group's facts never appear in its rows
    assert all(c >= 2 for conditions, _, _ in rows for c in conditions or ())


def test_the_heaviest_group_comes_first_and_the_rarer_ones_are_folded_past_ninety_percent():
    tests, labels, mass, stage = _table()

    rows, stages = staged_list(decision_list(tests, labels, mass), tests, labels, mass, stage)

    assert [key for key, *_ in stages] == [(False, False), (True, False), (False, True), (True, True)]
    assert [share for _, share, _, _ in stages] == sorted((share for _, share, _, _ in stages), reverse=True)
    assert [rare for _, _, rare, _ in stages] == [False, False, True, True]  # 70% + 22% hold 90%: the groups of 5% and 3% fold
    assert staged_check(stages, rows) == 2 + 1 + 4  # two group heads, the fold, the four rows of a group


def test_one_rarer_group_alone_is_not_folded():
    tests, labels, mass, stage = _table()
    share = {(0, 0): 0.7, (1, 0): 0.15, (0, 1): 0.1, (1, 1): 0.05}  # 70 + 15 + 10 hold 90%: only the group of 5% is past it
    mass = np.array([share[(bool(a), bool(b))] / 4 for a, b in stage])

    rows, stages = staged_list(decision_list(tests, labels, mass), tests, labels, mass, stage)

    assert [rare for _, _, rare, _ in stages] == [False, False, False, False]


def test_a_list_of_one_group_or_one_the_groups_do_not_shorten_is_kept():
    tests, labels, mass, stage = _table()
    one = np.zeros_like(stage)
    assert staged_list(decision_list(tests, labels, mass), tests, labels, mass, one) is None
    # the place read off the group alone: the flat list is two rows, the groups are no shorter
    labels = stage[:, 0].astype(np.int64)
    assert staged_list(decision_list(tests, labels, mass), tests, labels, mass, stage) is None


def test_a_heavier_row_moves_up_only_where_no_item_goes_elsewhere():
    from crafting_system.cli._route_decide import heavy_first

    # conditions: 0 "with A", 1 "with B"; items: A only -> 1, B only -> 2 (heavy), A and B -> 1, neither -> 3
    tests = np.array([[1, 0, 1, 0], [0, 1, 1, 0]], dtype=bool)
    labels = np.array([1, 2, 1, 3])
    mass = np.array([0.1, 0.6, 0.05, 0.25])
    rows = [((0,), 1), ((1,), 2), (None, 3)]
    assert heavy_first(rows, tests, labels, mass) == rows  # "with B" above "with A" would send the A-and-B item to 2
    tests = np.array([[1, 0, 1, 0], [0, 1, 0, 0]], dtype=bool)  # no item holds both: the swap is safe, and the heavy row comes first
    swapped = heavy_first(rows, tests, labels, mass)
    assert swapped == [((1,), 2), ((0,), 1), (None, 3)]
