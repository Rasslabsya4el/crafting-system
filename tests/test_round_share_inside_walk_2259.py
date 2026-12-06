"""A round that begins with no plan gives way at its share inside a search round's walk too (#2259; `_rounds.Share.inside`, asked at the
walk's poll in `_envelope.Search`, beside the nets).

`Share` was asked only at a standing, between two search rounds. A search round's walk of millions of tips then kept a round that began with
no plan going for all the time left once its first plan was in hand: with every method on, such a round walked from its share (898 s) to
1,747 s of an 1,800 s run, and the rounds after it had no time, so the run of 1,800 s gave a dearer plan than the run of 600 s.

The world: a random graph of 400 states (`envelope_support.random_graph`, seed 1) under a weak bound, searched by the envelope search with the
round's own rule (`Share`, a share of 60 seconds) on a hand clock that moves 0.3 s each time the search reads it, so the walks are long on
the clock and the search's poll (every 0.5 s) asks inside them.
"""

import pytest
from envelope_support import ExplicitProblem, dense_optimum, random_graph

from crafting_system.planner import _envelope, _rounds
from crafting_system.planner._envelope import POLL_SECONDS, Net, Search

SHARE, STEP = 60.0, 0.3


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def perf_counter(self) -> float:
        self.now += STEP
        return self.now

    monotonic = time = perf_counter


def _run(monkeypatch, inside: bool):
    clock = _Clock()
    monkeypatch.setattr(_envelope, "time", clock)
    if not inside:  # main's rule: the share asked at the standings alone
        monkeypatch.setattr(_rounds.Share, "inside", None, raising=False)
    graph = random_graph(1, 400)
    value, _policy = dense_optimum(graph)
    share = _rounds.Share(SHARE, 1, 0.0, lambda: clock.now, gap=0.0)
    said: list[str] = []
    result = Search(ExplicitProblem(graph, value, 0.3), net=Net(give_way=share), progress=said.append).run()
    return result, said, clock.now


def test_a_round_that_began_with_no_plan_gives_way_at_its_share_inside_a_walk_and_hands_over_its_plan(monkeypatch):
    result, said, ended = _run(monkeypatch, inside=True)
    share = _rounds.Share(SHARE, 1, 0.0, lambda: 0.0)
    walked = [line for line in said if "its walk stopped after" in line]
    assert walked and walked[-1].endswith(share.said)  # it gave way inside a walk, with the rule's own words (the rounds mark it "gave way")
    assert result.stopped == share.said and not result.exact
    assert result.stats.first_upper is not None and result.upper is not None and result.upper < float("inf")  # its plan in hand is handed over


def test_the_share_is_not_cut_inside_a_walk_while_its_plan_still_falls_and_without_the_ask_the_walk_runs_on(monkeypatch):
    # main: asked at the standings alone, the same search walks on past its share and ends later on the clock
    result, said, ended_main = _run(monkeypatch, inside=False)
    assert not any("its walk stopped after" in line for line in said)
    monkeypatch.undo()
    _result, said, ended = _run(monkeypatch, inside=True)
    assert ended < ended_main
    assert ended >= SHARE  # never before its share
    # a share asked at a standing whose plan had just fallen is not quiet: the walk after it is not cut
    share = _rounds.Share(SHARE, 1, 0.0, lambda: SHARE + 1.0)
    assert share(type("Standing", (), {"upper": 10.0})()) is None and share.inside() is None  # the first plan: still falling
    assert share(type("Standing", (), {"upper": 10.0})()) == share.said and share.inside() == share.said  # no fall: it gives way, inside too
    assert POLL_SECONDS < SHARE


def test_counted_in_states_the_share_is_not_asked_inside_the_walk():
    # a run counted in states reads its share at the standings only (`_seen_by`): a count asked inside a walk would depend on the machine
    meter = _rounds.StatesMeter(1000)
    asked = _rounds._seen_by(meter, _rounds.Share(10.0, 1, 0.0, meter.now, "states"))
    assert getattr(asked, "inside", None) is None
