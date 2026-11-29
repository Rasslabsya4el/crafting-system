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
    assert sum(mask.astype(int) for _, _, _, mask, _ in stages).tolist() == [1] * labels.size  # the groups part the items
    for i in range(labels.size):
        (at,) = [s for s, (_, _, _, mask, _) in enumerate(stages) if mask[i]]
        assert _first(rows, tests, i, at) == labels[i]
    # a group's rows read only its own items: the group's facts never appear in its rows
    assert all(c >= 2 for conditions, _, _ in rows for c in conditions or ())


def test_the_heaviest_group_comes_first_and_the_rarer_ones_are_folded_past_ninety_percent():
    tests, labels, mass, stage = _table()

    rows, stages = staged_list(decision_list(tests, labels, mass), tests, labels, mass, stage)

    assert [key for key, *_ in stages] == [(False, False), (True, False), (False, True), (True, True)]
    assert [share for _, share, _, _, _ in stages] == sorted((share for _, share, _, _, _ in stages), reverse=True)
    assert [rare for _, _, rare, _, _ in stages] == [False, False, True, True]  # 70% + 22% hold 90%: the groups of 5% and 3% fold
    assert staged_check(stages, rows) == 2 + 1 + 4  # two group heads, the fold, the four rows of a group


def test_one_rarer_group_alone_is_not_folded():
    tests, labels, mass, stage = _table()
    share = {(0, 0): 0.7, (1, 0): 0.15, (0, 1): 0.1, (1, 1): 0.05}  # 70 + 15 + 10 hold 90%: only the group of 5% is past it
    mass = np.array([share[(bool(a), bool(b))] / 4 for a, b in stage])

    rows, stages = staged_list(decision_list(tests, labels, mass), tests, labels, mass, stage)

    assert [rare for _, _, rare, _, _ in stages] == [False, False, False, False]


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


def test_a_stage_whose_list_is_too_long_is_parted_again_by_one_more_fact():
    """A stage of 12 kinds of item: where each goes depends on a fact F (say, a fractured Life) and on the count of unwanted suffixes
    together, so its own list runs past `SHOWN_ROWS`; parted by F, each part's list is 6 rows. Conditions: 0 "with A" (the stage), 1 "with
    F", 2 "without F", 3-8 "with exactly j unwanted suffixes"."""
    from crafting_system.cli._route_decide import SHOWN_ROWS

    items = [(0, f, j) for f in (0, 1) for j in range(6)] + [(1, 0, 0), (1, 1, 0)]
    tests = np.zeros((9, len(items)), dtype=bool)
    labels = np.zeros(len(items), dtype=np.int64)
    for i, (a, f, j) in enumerate(items):
        tests[0, i], tests[1, i], tests[2, i], tests[3 + j, i] = a, f, not f, True
        labels[i] = 9 if a else (j if not f else (j + 3) % 6)
    mass = np.full(len(items), 1.0 / len(items))
    stage = tests[[0]].T
    flat = decision_list(tests, labels, mass)
    assert len(flat) > SHOWN_ROWS

    rows, stages = staged_list(flat, tests, labels, mass, stage, pairs=[(1, 2)])

    splits = [split for *_, split in stages]
    assert ((1, True),) in splits and ((2, True),) in splits  # the stage without A, parted by F and by "without F"
    for s, (_, _, _, mask, split) in enumerate(stages):
        assert sum(1 for *_, at in rows if at == s) <= SHOWN_ROWS
        for i in np.flatnonzero(mask):
            assert all(tests[c, i] for c, _ in split)  # a part's words hold on its items
            assert _first(rows, tests, i, s) == labels[i]
    assert sum(mask.astype(int) for _, _, _, mask, _ in stages).tolist() == [1] * labels.size


# -- on the page: the hand-made belt of `test_cli_page_branch_conditions`, its Chaos Orb list said by groups -------------------------------


def test_a_list_said_by_groups_on_the_page_routes_every_item_as_the_plan_and_heads_each_group(monkeypatch):
    """The belt's Chaos Orb list is short; with `SHOWN_ROWS` at 0 and the shortening test passed it is said by groups, as a heavy craft's
    list is: the groups part the step's items, each row's items go where the plan sends them, and the step's fields head each group."""
    from items_support import DATA
    from route_view_support import COLD_REQ, belt, hand_input
    from test_cli_page_branch_conditions import DAMAGE_REQ, JUNK_ES, JUNK_PREFIX, _unwanted_prefixes

    from crafting_system.abstraction import Status
    from crafting_system.cli import _route_decide, _route_view

    def chaos_until_cold(state, ab):  # a Chaos Orb until the belt holds the Cold and at most one unwanted prefix, then the bench craft
        if state.crafted:
            return None
        cold = state.status[0] is Status.PASSING
        return "Benchcraft: All Damage" if cold and _unwanted_prefixes(state) <= 1 else "Chaos Orb"

    monkeypatch.setattr(_route_view, "SHOWN_ROWS", 0)
    monkeypatch.setattr(_route_decide, "SHOWN_ROWS", 0)  # every group is parted again where a fact the player sees parts it (`_parts`)
    monkeypatch.setattr(_route_decide, "staged_check", lambda stages, rows: -1)
    view = _route_view._View(hand_input(belt(JUNK_PREFIX, JUNK_ES), (COLD_REQ, DAMAGE_REQ), chaos_until_cold), DATA, None, "", True)
    (chaos,) = [step for step in view.flow.steps if step.action is not None and step.action.label == "Chaos Orb"]

    stages, stage_of = view.decision_stages(chaos)
    cold = view._stage_name(0)
    assert {stage.words.split("; ")[0] for stage in stages} == {f"with {cold}", f"without {cold}"}  # with the Cold and without it
    table = view._table(chaos)
    for stage in stages:  # the words of a second parting ("; a fractured ...") hold on every item of its part
        for said in stage.words.split("; ")[1:]:
            columns = [c for c, column in enumerate(table.columns) if view._player_noun(column, []) == said or column.noun == said]
            assert columns, said
    rows, items = view.decisions(chaos), view.decision_items(chaos)
    place = {state: edge.to for edge in chaos.edges if edge.kind != "goal" for state in edge.states}
    said = [state for states in items for state in states]
    assert sorted(map(id, said)) == sorted(map(id, set(said)))  # no item in two rows
    assert set(said) == set(place)
    for (_, went, _, _), states in zip(rows, items):
        if len(went) == 1:
            assert all(place[state] == went[0][0].to for state in states)
    assert all(at is not None for at in stage_of)
    assert all(sum(stage.mask.astype(int)) for stage in stages)

    row = view.step_row(chaos)
    (after,) = [field for field in row.player if field.label == "After each use"]
    texts = [line.text for line in after.lines]
    assert texts[0] == _route_view.STAGED_MATCH
    heads = [text for text in texts if text.startswith("Group ")]
    assert heads and heads[0].startswith("Group A: ") and all(" of uses)" in head for head in heads)
    assert "follow its group of the list under step" in row.short


def test_a_group_of_the_target_is_said_by_its_count_with_its_members_named_alike():
    from test_page_decide_1526 import _chaos_view

    view, _ = _chaos_view()
    names = " / ".join(dict.fromkeys(_short(view, i) for i in (0, 1)))
    pair = ("group", (2, (0, 1)))
    one = ("group", (1, (0, 1)))

    assert view._stage_words([(pair, 0)]) == f"without any of {names}"
    assert view._stage_words([(pair, 1)]) == f"with exactly one of {names} (not two)"
    assert view._stage_words([(pair, 2)]) == f"with all of {names}"
    assert view._stage_words([(one, 1)]) == f"with at least one of {names}"


def _short(view, index):
    from crafting_system.cli._route_card import short_mod

    return short_mod(view._leaf_mod_text(index))
