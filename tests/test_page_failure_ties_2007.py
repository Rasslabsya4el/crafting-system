"""#2007: a step's failure lines are tied to its list ("line N of the list above takes it") wherever a share the failure line prints is the
share of a list line that takes none of its items: a row's share (#1806), and also the target's line 1 and the "in all" total a loss line
prints (`_View.loss_share`), which a player could match to the wrong line as well. Worked on hand-made items, as #1806's and #1978's tests.

Rules: OR-15, OR-18, OR-46.
"""

from types import SimpleNamespace

from crafting_system.cli._route_view import _View


class item:  # noqa: N801  (an item state, hashable by identity)
    pass


GOAL, KEPT, LOST, ELSE = item(), item(), item(), item()


def edge(kind, states, chance, to):
    return SimpleNamespace(kind=kind, states=tuple(states), lost=(1,), chance=chance, to=to)


def view(step, rows):
    """A step's view with the list `rows` (share, items) and nothing said group by group."""
    fake = SimpleNamespace(
        decisions=lambda _: [(f"line {n}", [], (), share) for n, (share, _) in enumerate(rows)],
        decision_items=lambda _: [taken for _, taken in rows],
        decision_stages=lambda _: ((), [None for _ in rows]),
        restarts=lambda _: False,
    )  # fmt: skip
    fake.failure_tied = lambda step, failing: _View.failure_tied(fake, step, failing)
    fake.loss_share = lambda step, edge: _View.loss_share(fake, step, edge)
    return fake


def test_a_failure_line_whose_share_is_the_target_lines_is_tied_to_the_list_line_that_takes_its_items():
    # step 3: 16% make the target (line 1), 16% lose the wanted mod and go to step 5 by line 3; line 2 keeps it
    goal = edge("goal", [GOAL], 0.16, None)
    lost = edge("failure", [LOST], 0.16, 4)
    kept = edge("again", [KEPT], 0.68, 3)
    step = SimpleNamespace(number=3, edges=(goal, kept, lost))
    fake = view(step, [(0.68, [KEPT]), (0.16, [LOST])])
    assert _View.failure_tied(fake, step, [lost])
    assert _View.failure_rows(fake, step, [lost]) == {id(lost): (3,)}  # the target is line 1, the rows 2 and 3


def test_a_failure_line_whose_in_all_total_is_a_list_lines_share_is_tied():
    # step 3: 10% lose the mod and go to step 5, another 20% go there losing nothing wanted, 30% in all; line 1 of the list (30%) keeps the
    # mod and goes elsewhere, and line 2 takes the failure line's items
    lost = edge("failure", [LOST], 0.10, 4)
    other = edge("other", [ELSE], 0.20, 4)
    kept = edge("again", [KEPT], 0.30, 3)
    rest = edge("again", [item()], 0.40, 3)
    step = SimpleNamespace(number=3, edges=(lost, other, kept, rest))
    fake = view(step, [(0.30, [KEPT]), (0.40, [LOST, ELSE])])
    assert "30% of uses to step 5 in all" in _View.loss_share(fake, step, lost)
    assert _View.failure_tied(fake, step, [lost])
    assert _View.failure_rows(fake, step, [lost]) == {id(lost): (2,)}


def test_no_share_in_common_leaves_the_failure_line_untied():
    goal = edge("goal", [GOAL], 0.25, None)
    lost = edge("failure", [LOST], 0.10, 4)
    kept = edge("again", [KEPT], 0.65, 3)
    step = SimpleNamespace(number=3, edges=(goal, kept, lost))
    fake = view(step, [(0.65, [KEPT]), (0.10, [LOST])])  # the line of the same share takes the failure line's own items
    assert not _View.failure_tied(fake, step, [lost])
    assert _View.failure_rows(fake, step, [lost]) == {}
