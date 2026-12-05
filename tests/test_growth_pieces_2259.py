"""The growth takes a step's roles in pieces, one piece a round (#2259; `planner/_growth.py`, module text "the pieces").

Hand-made tables of offers and a hand-made search (`_rounds.widen` with a `run` whose plans are worked by hand), as in `test_growth.py`.
The wanted mods are A (a prefix with the attack tag) and B (a suffix). On main a step's roles came in one round: two adders, their
cleaner, a narrower and what it brings together, a model its share could not build, and the growth ended there with the dear plan.
"""

from fractions import Fraction
from types import SimpleNamespace

from test_growth import MAGIC, RARE, A, B, _entry, _names, _Plan, _State, _table, _widen

from crafting_system.abstraction import Status
from crafting_system.items import Side
from crafting_system.planner import _rounds
from crafting_system.planner._growth import Grower
from crafting_system.solver import Action, Outcome

ABSENT, PASSING = Status.ABSENT, Status.PASSING


def _plan(view, start, cost, stopped=None):
    return _Plan(mean_remaining=cost, start=start, packed=SimpleNamespace(view=view, risk_policy=None, risk_start=None),
                 search=SimpleNamespace(lower=cost if stopped is None else 1.0, bound_stopped=stopped))  # fmt: skip


def _ended(plan):
    return (_rounds.STOPPED, "the round's share of the time ended") if plan.search.bound_stopped else (_rounds.CLOSED, "")


def _adders_world():
    """A rare item whose plan spams (a reroll, 1 in 100 for A at 1 Chaos: 100) and waits for A at one state, losing nothing. Two adders of
    A that keep the mods: "exalt" (1 Chaos, 1 in 4: 4 per A, the cheapest) and "regal" (4 Chaos, 1 in 2: 8 per A); the cleaner "annul";
    the narrower "no caster" (A carries no caster tag, so it may be kept out), a crafted mod, which brings "remove crafted"."""
    table = _table(
        _entry("spam", 1.0, kind="reroll", at=RARE, chance={A: Fraction(1, 100)}),
        _entry("exalt", 1.0, at=RARE, chance={A: Fraction(1, 4)}),
        _entry("regal", 4.0, at=RARE, chance={A: Fraction(1, 2)}),
        _entry("annul", 2.0, kind="craft", removes=True, draws=False),
        _entry("no caster", 5.0, kind="craft", keeps_out=frozenset({"caster"}), crafted=True, draws=False),
        _entry("remove crafted", 1.0, kind="craft", removes=True, needs_crafted=True, draws=False),
    )
    table.open = (A,)
    start, goal = _State("start", (ABSENT, PASSING), RARE), _State("goal", (PASSING, PASSING), RARE)
    spam = _plan({start: Action("spam", 1.0, (Outcome(goal, 1), Outcome(start, 99)))}, start, 100.0)
    exalted = _plan({start: Action("exalt", 1.0, (Outcome(goal, 1), Outcome(start, 3)))}, start, 20.0)
    offers = tuple(SimpleNamespace(label=entry.label) for entry in table.entries)
    return table, offers, spam, exalted


def test_a_step_with_two_adders_and_a_narrower_is_grown_in_rounds_the_first_holding_its_cheapest_adder_and_the_cleaner():
    table, offers, spam, exalted = _adders_world()
    grower = Grower(table, ())
    grower.ran((0,), spam, True)
    rounds = []
    while (step := grower.next()) is not None:
        rounds.append((_names(table, step[0]), step[1]))
        grower.ran(step[0], spam, False)
    assert [labels for labels, _why in rounds] == [
        {"spam", "exalt", "annul"},  # the cheapest adder of A with the cleaner
        {"spam", "regal", "annul"},  # the further adder, in a round of its own
        {"spam", "exalt", "annul", "no caster", "remove crafted"},  # the narrower and what it brings, with the first adder
    ]
    assert [why.rsplit(": ", 1)[1] for _labels, why in rounds] == [
        "the first adders with the cleaner", "the further adders with the cleaner", "the narrowers and the crafted roles they bring, with the first adders",
    ]
    # the union of the pieces is what main named in one round
    assert set().union(*(labels for labels, _why in rounds)) == _names(table, {0} | table.roles({A}, set(), frozenset({RARE}), False, frozenset({0}), frozenset({0})))


def test_the_round_main_held_whole_stops_and_its_first_piece_alone_gives_the_cheap_plan():
    # the hand search: a round holding both adders and the narrower is past its share (its build stops: the dear plan walked); the spam alone
    # 100; the exalt with its cleaner 20. Main named the five offers in one round, which stopped and ended the growth at 100
    table, offers, spam, exalted = _adders_world()
    seen = []

    def run(chosen, call):
        labels = {offer.label for offer in chosen}
        seen.append(frozenset(labels))
        if {"regal", "no caster"} <= labels or {"exalt", "regal"} <= labels and len(labels) > 4:
            return _Plan(**{**vars(spam), "mean_remaining": 300.0, "search": SimpleNamespace(lower=1.0, bound_stopped="the share ended")})
        found = exalted if {"exalt", "annul"} <= labels else spam
        if call.upper is not None and found.mean_remaining >= call.upper:
            raise _rounds.Beaten(call.upper)
        return found

    grower = Grower(table, ())
    grower.seed = lambda: ((0,), "the seed")
    widened = _widen((_rounds.Group(tuple(range(len(offers))), ("all",), frozenset({"junk"})),), offers, run, grower, _ended)
    assert seen[1] == {"spam", "exalt", "annul"} and widened.records[1].upper == 20.0
    assert widened.plan.mean_remaining == 20.0


def _protectors_world():
    """The spam acts at an item that holds B and can lose it, waiting for A (a prefix): two protectors of B, "fracture" (4 Chaos, the
    cheapest) and "lock suffixes" (6 Chaos). The plan in hand spams: 500."""
    table = _table(
        _entry("spam", 25.0, kind="reroll", at=RARE, chance={A: Fraction(1, 10)}),
        _entry("fracture", 4.0, kind="terminal", fractures=True, draws=False),
        _entry("lock suffixes", 6.0, kind="craft", locks=frozenset({Side.SUFFIX}), draws=False),
    )
    held, goal, lost = _State("held", (ABSENT, PASSING), RARE), _State("goal", (PASSING, PASSING), RARE), _State("lost", (ABSENT, ABSENT), RARE)
    view = {held: Action("spam", 25.0, (Outcome(goal, 1), Outcome(lost, 1), Outcome(held, 8))), lost: Action("spam", 25.0, (Outcome(held, 1), Outcome(lost, 9)))}
    plan = _plan(view, held, 500.0)
    locked = _plan({held: Action("lock suffixes", 6.0, (Outcome(goal, 1),))}, held, 50.0)
    offers = tuple(SimpleNamespace(label=entry.label) for entry in table.entries)
    return table, offers, plan, locked


def test_a_piece_that_does_not_finish_in_its_share_does_not_end_the_growth_before_the_other_pieces_of_its_step_were_tried():
    # every round that holds the fracture is past its share; the lock alone gives 50. Main held both protectors in one round, which stopped
    # and ended the growth at 500
    table, offers, plan, locked = _protectors_world()
    seen = []

    def run(chosen, call):
        labels = {offer.label for offer in chosen}
        seen.append(frozenset(labels))
        if "fracture" in labels:
            return _Plan(**{**vars(plan), "mean_remaining": 900.0, "search": SimpleNamespace(lower=1.0, bound_stopped="the share ended")})
        found = locked if "lock suffixes" in labels else plan
        if call.upper is not None and found.mean_remaining >= call.upper:
            raise _rounds.Beaten(call.upper)
        return found

    grower = Grower(table, ())
    grower.seed = lambda: ((0,), "the seed")
    widened = _widen((_rounds.Group((0, 1, 2), ("all",), frozenset({"junk"})),), offers, run, grower, _ended)
    assert seen[1:3] == [{"spam", "fracture"}, {"spam", "lock suffixes"}]  # the cheapest protector first, alone; then the other, alone
    stopped = widened.records[1]
    assert stopped.status == _rounds.STOPPED and "the growth of the methods ended here" in stopped.reason
    assert widened.records[2].growth is not None and widened.plan.mean_remaining == 50.0


def test_after_a_stopped_piece_the_step_s_other_pieces_come_then_the_growth_ends():
    table, _offers, plan, _locked = _protectors_world()
    grower = Grower(table, ())
    grower.ran((0,), plan, True)
    positions, _why = grower.next()
    assert _names(table, positions) == {"spam", "fracture"}
    grower.ran(positions, plan, False)
    positions, why = grower.stop()  # the fracture's round did not finish: the lock's piece of the same step still comes
    assert _names(table, positions) == {"spam", "lock suffixes"} and why.endswith("the protector lock suffixes") and not grower.ended
    grower.ran(positions, plan, False)
    assert grower.next() is None and grower.ended  # no piece of the step is left: the growth ends as the stopped round said


def test_a_piece_that_names_nothing_new_costs_no_round():
    # the plan already uses the regal at a second state: the further adder's piece holds nothing a tried round did not (the regal is in the
    # support, the annul came with the first piece), so no round is spent on it
    table, _offers, _spam, _exalted = _adders_world()
    start, half, goal = _State("start", (ABSENT, PASSING), RARE), _State("half", (ABSENT, ABSENT), RARE), _State("goal", (PASSING, PASSING), RARE)
    view = {start: Action("spam", 1.0, (Outcome(goal, 1), Outcome(half, 1), Outcome(start, 98))), half: Action("regal", 4.0, (Outcome(start, 1),))}
    plan = _plan(view, start, 100.0)
    grower = Grower(table, ())
    grower.ran((0,), plan, True)  # the seed held the spam alone; the plan found uses the regal too
    rounds = []
    while (step := grower.next()) is not None:
        rounds.append(_names(table, step[0]))
        grower.ran(step[0], plan, False)
    assert rounds[0] == {"spam", "regal", "exalt", "annul"} and len(rounds) == 2  # the first adders, then the narrowers: two rounds, not three
    assert grower.table.role_pieces({A}, set(), frozenset({RARE}), False, frozenset({0}), frozenset({0, 2}))[1][0] == "the further adders with the cleaner"
    assert not any(labels == {"spam", "regal", "annul"} for labels in rounds)
    assert len(rounds) == len({frozenset(labels) for labels in rounds})  # no set searched twice


def test_a_narrower_read_with_a_mod_another_piece_gives_by_a_bench_craft_is_held_with_that_craft():
    # "craft A" gives A by a bench craft (6 per A: the second adder of A): A is then not drawn, so the attack tag A carries may be kept out
    # and "no attack" is named; the round of the narrowers holds the craft too, or keeping the tag out would keep A from coming there
    table = _table(
        _entry("spam", 1.0, kind="reroll", at=RARE, chance={A: Fraction(1, 100)}),
        _entry("exalt", 1.0, at=RARE, chance={A: Fraction(1, 4)}),
        _entry("craft A", 6.0, kind="craft", at=RARE, chance={A: 1}, crafted=True),
        _entry("annul", 2.0, kind="craft", removes=True, draws=False),
        _entry("no attack", 5.0, kind="craft", keeps_out=frozenset({"attack"}), crafted=True, draws=False),
    )
    table.open = (A,)
    pieces = dict((role, _names(table, piece)) for role, piece in table.role_pieces({A}, set(), frozenset({RARE}), False, frozenset({0}), frozenset({0})))
    assert pieces["the first adders with the cleaner"] == {"exalt", "annul"}
    assert pieces["the further adders with the cleaner"] == {"craft A", "annul"}
    assert pieces["the narrowers and the crafted roles they bring, with the first adders"] == {"exalt", "annul", "no attack", "craft A"}


def test_a_later_piece_that_finishes_and_lowers_the_plan_lifts_the_end_and_the_new_plan_is_read():
    table, _offers, plan, locked = _protectors_world()
    grower = Grower(table, ())
    grower.ran((0,), plan, True)
    positions, _why = grower.next()
    grower.ran(positions, plan, False)
    positions, _why = grower.stop()  # the fracture's round stopped: the lock's piece comes
    grower.ran(positions, locked, True)  # it finished and lowered the plan
    assert not grower.stopping and not grower.ended
    step = grower.next()  # the new plan is read from its dearest step: its lock step can lose nothing and waits for nothing: no roles
    assert step is None or not step[1].startswith("the plan's dearest step not yet read, spam")


def test_the_first_adder_is_one_that_acts_where_the_step_acts_before_a_cheaper_one_that_needs_moves():
    # the step acts at the rare item; "aug" adds A on a magic item for less (2 per A) than "exalt" on the rare (4 per A), but reaching the
    # magic item takes a move: the exalt is the first adder, the aug with its move the further one; both are named, as on main
    table = _table(
        _entry("spam", 1.0, kind="reroll", at=RARE, chance={A: Fraction(1, 100)}),
        _entry("exalt", 1.0, at=RARE, chance={A: Fraction(1, 4)}),
        _entry("aug", 1.0, chance={A: Fraction(1, 2)}),
        _entry("scour to magic", 1.0, kind="reroll", leads={RARE: frozenset({MAGIC})}),
    )
    table.open = (A,)
    pieces = table.role_pieces({A}, set(), frozenset({RARE}), False, frozenset({0}), frozenset({0}))
    assert [_names(table, piece) for _role, piece in pieces] == [{"exalt"}, {"aug", "scour to magic"}]
