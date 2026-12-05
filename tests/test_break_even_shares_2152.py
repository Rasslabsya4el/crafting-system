"""The break-evens of start options with no price, each on its own share of the time left (#2152; OR-13, OR-39, OR-40).

R17's night run of 5 Dec: the answer was final at minute 143; one unpriced fractured start was then planned as if it cost the answer's total,
its search's lower figure at the start (48,961,557 c) already far above that total (28,666 c), and it searched on for all 98 minutes left; its
plan at the lowest price then had "the time limit of 0 seconds", and the five other starts found the limit spent: no figure on any row.

On a small invented target (the toy boots of `vendor_starts_support` with three wanted mods, so three fractured starts with no price), through
the planner's entry (`plan_target`):

* each start option has a clock of its own, the time left over the options not yet done, and what one leaves passes to the next:
  `test_three_unpriced_starts_and_a_limit_of_about_two_searches_each_get_a_figure`;
* a start that does not finish in its share says that share on its row, and takes no time of the others:
  `test_a_start_that_needs_more_than_its_share_names_its_share_and_leaves_the_others_theirs`;
* a start whose search's lower figure at the start already reaches the answer's total searches no further at that price, and its plan at the
  lowest price has the time (the real search, `_envelope.Beaten`): `test_a_start_whose_first_bound_reaches_the_answer_is_not_searched_on`;
* the order: the start holding the rarest wanted mod first (`hope_order`): `test_the_start_holding_the_rarest_wanted_mod_goes_first`.
"""

import dataclasses
from types import SimpleNamespace

from vendor_starts_support import TOY, prices, toy_target

from crafting_system import budget as budget_module
from crafting_system.budget import MEMORY, NO_PLAN, Binding, Budget, active, running
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.planner import _entry, _starts
from crafting_system.planner._envelope import Beaten
from crafting_system.planner._fractured_starts import fractured_mod_starts
from crafting_system.planner._plan import PlanError
from crafting_system.planner._start_options import StartContext
from crafting_system.prices import PriceEntry
from crafting_system.prices.provenance import HAND_SET, Provenance
from crafting_system.targets import start_price_key

SPEED, LIFE, CHAOS = "MovementVelocity5", "IncreasedLife1", "ChaosResist1"
TARGET = f"""\
base: Toy Boots
item_level: 86
start_item:
  rarity: rare
  mods: []
start: bought
requirements:
  - family: MovementVelocity
    mod: {SPEED}
  - family: IncreasedLife
    mod: {LIFE}
  - family: ChaosResistance
    mod: {CHAOS}
"""
CHAOS_ONLY = PlanSettings(methods=("chaos-orb",), budget=Budget(aim_seconds=None, seconds=3600.0, memory_mb=None))
KEYS = {f"fractured:{mod}": mod for mod in (SPEED, LIFE, CHAOS)}


def target():
    return toy_target(TARGET, methods=None)


def price_file():
    base = prices()
    entries = dict(base.prices)
    entries[start_price_key(TOY, target())] = PriceEntry(2.0, "fixture", None, None, Provenance(HAND_SET, "Test", "2026-12-05"))
    return dataclasses.replace(base, prices=entries)


def held(start_item) -> str:
    (mod,) = start_item.fractured_mods
    return mod.mod_id


def with_fake_searches(monkeypatch, limit: float, seconds_of, plan_of, seen):
    """The break-evens of `plan_target` under `limit` seconds of a fake clock, each plan a fake search: `seconds_of(mod, price, beaten_at)`
    is how long the search from the start holding `mod` takes (it raises `Beaten` when that is what it shows), `plan_of(mod, price)` the
    crafting cost it gives. A search longer than its clock's time left stops there with no plan, as the real one does (OR-33). `seen` gets
    (mod, price, the seconds its clock had) for every search."""
    now = [0.0]
    monkeypatch.setattr(budget_module, "time", SimpleNamespace(perf_counter=lambda: now[0]))

    def fake_make_plan(data, target_, prices_, *, start_price_of, beaten_at=None, **settings):
        mod, price = held(target_.start_item), start_price_of.chaos
        clock = active()
        left = clock.left()
        seen.append((mod, price, left))
        took = seconds_of(mod, price, beaten_at)
        if isinstance(took, Beaten):
            now[0] += 1.0
            raise took
        if took > left:
            now[0] += left
            raise PlanError(f"the search stopped at the time limit: {NO_PLAN}")
        now[0] += took
        return SimpleNamespace(mean_remaining=plan_of(mod, price), finish_value=0.0, search=None)

    real = _entry.with_break_evens

    def under_limit(data, target_, prices_, plan, budget, **kw):
        monkeypatch.setattr(_starts, "make_plan", fake_make_plan)  # the answer is made; only the break-evens are faked
        return real(data, target_, prices_, plan, dataclasses.replace(budget, seconds=limit), **kw)

    monkeypatch.setattr(_entry, "with_break_evens", under_limit)


def rows_of(plan):
    return {each.candidate.key: each for each in plan.starts.considered if each.unpriced}


def test_three_unpriced_starts_and_a_limit_of_about_two_searches_each_get_a_figure(monkeypatch):
    """By hand, a limit of 60 s (two and a half searches of 20 s, three if each took the whole of it): the Life start's search shows at once that no plan from it bought at the answer's total costs less (1 s), and
    its plan at the lowest price takes 10 s; the Speed and the Chaos starts take 20 s each at the total. Shares: the first of three has
    60 / 3 = 20 s; each uses what it needs and leaves the rest. On the old single clock, a start searching on (the Life start without the stop
    at the total) took the whole limit and the others got none. Each row gets a figure."""
    seen = []

    def seconds_of(mod, price, beaten_at):
        if mod == LIFE and price > 1.0:
            return Beaten(10.0**9) if beaten_at is not None else 10.0**6  # without the stop it would search on, as R17's start did
        return 10.0 if mod == LIFE else 20.0

    with_fake_searches(monkeypatch, 60.0, seconds_of, lambda mod, price: 10.0**6 if mod == LIFE else 0.5, seen)
    plan = plan_target(TOY, target(), price_file(), CHAOS_ONLY)

    rows = rows_of(plan)
    assert set(rows) == set(KEYS)
    assert all(row.break_even is not None for row in rows.values()), [row.note for row in rows.values()]
    assert rows[f"fractured:{LIFE}"].break_even == 0.0  # dearer than the plan at any price
    total = plan.starts.total
    assert rows[f"fractured:{SPEED}"].break_even == total - 0.5 and rows[f"fractured:{CHAOS}"].break_even == total - 0.5
    first_mod, _, first_share = seen[0]
    assert first_mod == SPEED and first_share == 20.0  # the rarest wanted mod first, on a third of the limit
    assert [mod for mod, _, _ in seen] == [SPEED, CHAOS, LIFE, LIFE]  # (hope order: Speed weight 20, Chaos 1,500, Life 3,000)
    assert seen[1][2] == 20.0 and seen[2][2] == 20.0  # 40 s left over two, then 20 s over one


def test_a_start_that_needs_more_than_its_share_names_its_share_and_leaves_the_others_theirs(monkeypatch):
    """By hand, a limit of 60 s: the Speed start (first) needs 100 s, the others 5 s each. It stops at its 20 s and says so on its row; the Chaos
    start then has 40 / 2 = 20 s, the Life start 35 s: both get their figure."""
    seen = []
    with_fake_searches(monkeypatch, 60.0, lambda mod, price, beaten_at: 100.0 if mod == SPEED else 5.0, lambda mod, price: 0.5, seen)
    plan = plan_target(TOY, target(), price_file(), CHAOS_ONLY)

    rows = rows_of(plan)
    speed = rows[f"fractured:{SPEED}"]
    assert speed.break_even is None
    assert speed.note == "its break-even was not worked out: its share of the run's time left (20 s) ended before a plan from it was found"
    assert rows[f"fractured:{CHAOS}"].break_even is not None and rows[f"fractured:{LIFE}"].break_even is not None
    assert [(mod, left) for mod, _, left in seen] == [(SPEED, 20.0), (CHAOS, 20.0), (LIFE, 35.0)]


def test_a_start_whose_first_bound_reaches_the_answer_is_not_searched_on(monkeypatch):
    """The real search on the toy boots: bought at a total of 1 Chaos, the Speed start's crafting (Chaos Orbs until the Life and the Chaos
    resistance are there too) costs far more, and its search's bound at the start already shows it, so it ends there (`Beaten`, nothing
    expanded) and the plan at the lowest price is made: dearer than the plan at any price."""
    calls = []
    real = _starts.make_plan

    def spy(*args, **kwargs):
        try:
            plan = real(*args, **kwargs)
        except Beaten as stop:
            calls.append(("beaten", kwargs["start_price_of"].chaos, stop.states))
            raise
        calls.append(("plan", kwargs["start_price_of"].chaos, plan.mean_remaining))
        return plan

    monkeypatch.setattr(_starts, "make_plan", spy)
    (candidate,) = [each for each in fractured_mod_starts(StartContext(TOY, target(), price_file())).candidates if each.key == f"fractured:{SPEED}"]
    with running(Budget(aim_seconds=None, seconds=600.0, memory_mb=None).start()) as run:  # the real clock, the start's share of it
        (row,) = _starts.break_evens_in_shares(TOY, target(), price_file(), [candidate], 1.0, methods=("chaos-orb",))
    assert run.bindings == []  # nothing of the break-even is said on the run's own limits

    (first, second) = calls
    assert first[:2] == ("beaten", 1.0) and first[2] <= 1  # the start's own bound reached the total: no state past the start was known
    assert second[0] == "plan" and second[1] == _starts.LOWEST_PRICE and second[2] > 1.0
    assert row.break_even == 0.0 and row.note == ""


def test_the_start_holding_the_rarest_wanted_mod_goes_first():
    """The weights by hand (`vendor_starts_support`): Movement Speed 5 and 6 at 10 each (20), the six Chaos resistance tiers at 250 (1,500),
    the three Life tiers at 1,000 (3,000)."""
    candidates = list(fractured_mod_starts(StartContext(TOY, target(), price_file())).candidates)
    order = _starts.hope_order(TOY, target(), list(reversed(candidates)))
    assert [held(each.item) for each in order] == [SPEED, CHAOS, LIFE]


def test_a_run_counted_in_states_shares_its_states_left_and_is_charged_what_each_start_knew():
    """`_share` and `budget.apart` in a run counted in states (the goldens' setting, #886): 90 states left over three starts give 30; what the
    part knew is charged to the run; nothing left gives a share of 0, which `break_even` says as the limit ended."""
    from crafting_system.budget import apart

    with running(Budget.in_states(100).start()) as run:
        run.spend(10)
        share = _starts._share(run, 3)
        assert share.states == 30 and share.counted
        with apart(share.start()) as part:
            part.spend(25)
        assert run.states_left() == 65
        run.spend(65)
        assert _starts._share(run, 1).states == 0


def test_a_start_stopped_by_the_memory_net_says_the_memory_limit_not_its_share():
    """OR-13: the row says what stopped it."""
    stop = Binding("the search", MEMORY, 12288.0, 12300.0)
    words = _starts.unworked_words(PlanError(f"stopped: {NO_PLAN}"), (stop,))
    assert words == "the memory limit of 12,288 MB (12,300 MB held) was reached before a plan from it was found"
