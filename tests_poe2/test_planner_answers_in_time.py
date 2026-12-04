"""The PoE2 planner's answer under a time net and when its solve fails (#1905, #1906; OR-13, OR-33, OR-39, OR-40), and where the
start base's price comes from (#1893).

#1905: a run under a time net answers by the net plus `AFTER_NET` (5%) of it, or is refused with the reason: the walk stops at
`limits.WALK_SHARE` (90%) of the net, one state's build asks the clock between two actions, every `search.KEY_ASK` outcomes and inside an
action's making (`budget.asking`), and the solve after the walk is stopped `AFTER_NET` past the net (`solve_packed(late=...)`).
The target whose one state takes seconds is `test_planner_entry.py`'s first proof with one more action offered (`Slow`): legal on any
item that is not normal, its making reports a piece of work every millisecond and never ends by itself.

#1906: a solve that cannot certify its values (`solver.ConvergenceError`) or did not end in time (`solver.Late`) is a `PlanRefused`
that says why, never the solver's exception.
"""

import dataclasses
import time

import pytest
from test_planner_entry import BASE, MOVEMENT_SPEED_AND_RUIN, STATED, data, ruin_priced, snapshot  # noqa: F401 (fixtures)

from crafting_system.budget import AFTER_NET, TIME, Budget, allowed
from crafting_system.solver import ConvergenceError, Late
from crafting_system_poe2.actions import ActionRefused
from crafting_system_poe2.items import Item, Rarity
from crafting_system_poe2.planner import NoStartPrice, Offer, Offers, PlanRefused, plan_target, start_price
from crafting_system_poe2.planner import entry, limits, search as search_module
from crafting_system_poe2.planner.search import Search
from crafting_system_poe2.targets import resolve_target

BOOTS_NAME = "Tasalian Greaves"


def seconds(net: float) -> Budget:
    return Budget(aim_seconds=None, seconds=net, memory_mb=None, gap=0.0)


# --- #1893: the start base's price ---------------------------------------------------------------------------------------------


def test_start_price_reads_the_price_files_base_of_the_item_level_first(data, ruin_priced):
    goal = resolve_target(MOVEMENT_SPEED_AND_RUIN, data)
    price, fact = start_price(data, goal.base_id, ruin_priced, STATED, 82)
    bought = ruin_priced.bases[(BOOTS_NAME, 82)]
    assert price == bought.exalted == float(BASE) and fact == bought.words(ruin_priced.league)
    stated, words = start_price(data, goal.base_id, ruin_priced, STATED, 83)  # no base of item level 83 in the file
    assert stated == STATED.exalted and "stated by the caller" in words
    with pytest.raises(NoStartPrice, match=rf'--base "{BOOTS_NAME}@83".*#1892'):
        start_price(data, goal.base_id, ruin_priced, None, 83)


def test_the_plan_takes_the_start_price_from_start_price_alone(data, ruin_priced, monkeypatch):
    """`plan_target` reads the base's price only through `offers.start_price`: one place says where it comes from."""
    asked = []

    def priced(data, base_id, prices, stated, item_level):
        asked.append((base_id, item_level))
        return 2.5, "a figure of the test"

    monkeypatch.setattr(entry, "start_price", priced)
    plan = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.unlimited(), desecration=False)
    assert asked == [(plan.goal.base_id, 82)] and (plan.start_price, plan.start_fact) == (2.5, "a figure of the test")


def test_a_refusal_for_want_of_a_base_says_the_fetch_reads_it(data, ruin_priced):
    target = dataclasses.replace(MOVEMENT_SPEED_AND_RUIN, item_level=83)
    with pytest.raises(PlanRefused) as refused:
        plan_target(target, ruin_priced, data, budget=Budget.unlimited(), desecration=False)
    reason = str(refused.value)
    assert f'python -m crafting_system_poe2.prices fetch --out FILE --base "{BOOTS_NAME}@83"' in reason
    assert "no fetch yet" not in reason


# --- #1905: one state's build and the solve after the walk read the clock ----------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Slow:
    """An action whose making on any item that is not normal takes as long as it is let run (a stand-in for a state that takes
    seconds: desecration, omens); it reports one piece of work a millisecond, as `actions.draw.draws` does once per draw."""

    name: str = "Slow Orb"
    guard: float = 30.0
    rare_only: bool = False  # legal only on a rare item

    def refusal(self, data, item: Item) -> str | None:
        if item.rarity is Rarity.NORMAL or (self.rare_only and item.rarity is not Rarity.RARE):
            return f"not on a {item.rarity} item"
        return None

    def outcomes(self, data, item: Item, lump=None):
        refused = self.refusal(data, item)
        if refused is not None:
            raise ActionRefused(refused)
        began = time.perf_counter()
        while time.perf_counter() - began < self.guard:
            allowance = allowed()
            if allowance is not None:
                allowance.tick()
            time.sleep(0.001)
        raise AssertionError("the making was never stopped")


def with_slow(monkeypatch, slow: Slow = Slow(), price: float = 1.0) -> None:
    offered = entry.offers_for

    def offers_for(data, base_id, prices, **options):
        found = offered(data, base_id, prices, **options)
        return Offers((*found.offered, Offer(slow, price)), found.unpriced, found.not_offered)

    monkeypatch.setattr(entry, "offers_for", offers_for)


def test_a_state_that_takes_seconds_is_cut_and_the_run_answers_within_five_percent_past_the_net(data, ruin_priced, monkeypatch):
    """Under a net of 4 s the walk stops at 3.6 s, in the middle of the first magic state's `Slow`; the answer (here a refusal that
    names the limit: past that state only "start again" is left) comes by 4.2 s, not after the 30 s the making would take."""
    with_slow(monkeypatch)
    net = 4.0
    began = time.perf_counter()
    with pytest.raises(PlanRefused, match=r"^the search stopped 0\.\d s before the time limit of 4 s, to leave room for what follows \(3\.\d s spent\): no plan found yet; ") as refused:
        plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=seconds(net), desecration=False)
    spent = time.perf_counter() - began
    assert limits.WALK_SHARE * net <= spent <= net * (1 + AFTER_NET)
    assert "Slow Orb" in str(refused.value)


def test_a_cut_inside_a_state_keeps_the_actions_built_before_it_and_drops_what_the_unfinished_one_met(data, ruin_priced, monkeypatch):
    """The clock read as past the net at the second outcome of the start's second action (the build asks after every outcome keyed,
    `KEY_ASK` 1, and before each action after the first): the action built before stays the start's, the one being built is dropped
    with the states only it had met."""
    monkeypatch.setattr(search_module, "KEY_ASK", 1)
    goal = resolve_target(MOVEMENT_SPEED_AND_RUIN, data)
    offers = entry.offers_for(data, goal.base_id, ruin_priced, desecration=False).offered
    start = Item.build(data, goal.base_id, 82, Rarity.NORMAL, raised=MOVEMENT_SPEED_AND_RUIN.raised)
    whole = Search(data, goal, offers, start, 1.0, None)
    every = [(move, set(grouped)) for move, _, grouped in whole.moves(whole.start)]
    first, second = (len(offer.action.outcomes(data, start, whole.lump)) for offer in offers[:2])
    assert second >= 2
    asked = []

    def clock_over(self):
        asked.append(len(self.item_of))
        return search_module.Binding(limits.STAGE, TIME, 60.0, 61.0) if len(asked) == first + 1 + 2 else None

    monkeypatch.setattr(Search, "_clock_over", clock_over)
    cut = Search(data, goal, offers, start, 1.0, seconds(60.0).start())
    kept = [(move, set(grouped)) for move, _, grouped in cut.moves(cut.start)]
    assert cut.stopped is not None and cut.stopped.limit == TIME
    assert kept == every[:1] and len(every) > 1
    assert set(cut.item_of) == {cut.start}.union(*(states for _, states in kept))
    assert list(cut._known) == list(cut.item_of)  # the states met, to their first object (#1914): cut from both
    assert list(cut.actions(cut.start)) == []  # stopped: a later build keeps nothing (the start has no "start again")


def test_the_walk_leaves_the_solve_its_share_of_the_net_and_says_so(data, ruin_priced, monkeypatch):
    """The clock read as 54.5 s spent of a 60 s net at the 20th state: the walk stops there, 5.5 s before the net, and says it left
    room for what follows; the solve is asked to stop 5% past the net."""
    from crafting_system.budget import Clock

    built = []
    real = Search.over

    def over(self):
        built.append(self.built)
        return real(self)

    monkeypatch.setattr(Search, "over", over)
    monkeypatch.setattr(Clock, "elapsed", lambda self: 54.5 if len(built) > 20 else 1.0)
    late = []
    solve = entry.solve_packed

    def solve_packed(graph, **kwargs):
        late.append(kwargs["late"])
        return solve(graph, **kwargs)

    monkeypatch.setattr(entry, "solve_packed", solve_packed)
    plan = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=seconds(60.0), price_bound=False, desecration=False)  # one walk (#2047)
    assert plan.stopped.limit == TIME and plan.stopped.reached == 54.5
    assert plan.lines()[1].startswith(
        "The search stopped 6 s before the time limit of 60 s, to leave room for what follows (54 s spent): the plan is the best found"
    )
    assert late[0]() is False  # 54.5 s is not 63 s
    unlimited = []
    monkeypatch.setattr(entry, "solve_packed", lambda graph, **kwargs: unlimited.append(kwargs["late"]) or solve(graph))
    plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.unlimited(), price_bound=False, desecration=False)
    assert unlimited and set(unlimited) == {None}  # no time net: no solve is stopped (with reveals, the reaction loop solves again)


def test_the_solve_deadline_is_five_percent_past_the_net():
    clock = seconds(60.0).start()
    late = limits.solve_deadline(clock)
    clock.began = time.perf_counter() - 62.9
    assert late() is False
    clock.began = time.perf_counter() - 63.0
    assert late() is True
    assert limits.solve_deadline(Budget.in_states(10).start()) is None and limits.solve_deadline(None) is None


def test_a_cut_inside_a_state_still_gives_the_plan_found_with_its_exact_mean(data, ruin_priced, monkeypatch):
    """`Slow` legal only on a rare item (one Greater Essence of Ruin away from a magic one): the walk is cut in the first rare state's
    build, and the plan found over the states built is given, its mean the exact mean of the plan the player follows."""
    from test_planner_limits import holds_its_mean

    with_slow(monkeypatch, Slow(rare_only=True))
    net = 4.0
    began = time.perf_counter()
    plan = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=seconds(net), price_bound=False, desecration=False)  # one walk (#2047)
    assert time.perf_counter() - began <= net * (1 + AFTER_NET)
    assert plan.stopped.limit == TIME and plan.lines()[1].startswith("The search stopped 0.")
    assert "Slow Orb" not in {step.move.action for step in plan.steps}
    holds_its_mean(plan)


# --- #1906: a solve that fails is a refusal ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "words"),
    [
        (
            ConvergenceError("the policy iteration on 135 states certifies only a relative bound of 0.002", 0.002),
            r"the solve over the \d+ states the search knew could not certify its values \(a certified relative error of 0\.002, "
            r"where a plan's mean is certified to one part in a million, OR-32\), so no plan is given with a mean that is not "
            r"certified: the policy iteration on 135 states certifies only a relative bound of 0\.002",
        ),
        (
            Late("the solve stopped at its caller's time limit after 4.0 s", 4.0, "a round of policy iteration"),
            r"the solve over the \d+ states the search knew stopped 5% of the time limit of 60 s past it \(\d+ s spent, 4\.0 s of it "
            r"solving; it stopped before a round of policy iteration\): no plan found yet",
        ),
    ],
)
def test_a_solve_that_fails_is_refused_with_the_reason(data, ruin_priced, monkeypatch, error, words):
    def solve_packed(graph, **kwargs):  # after the walk
        raise error

    monkeypatch.setattr(entry, "solve_packed", solve_packed)
    with pytest.raises(PlanRefused, match=f"^{words}; the search started from a normal {BOOTS_NAME} of item level 82, ") as refused:
        plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=seconds(60.0), desecration=False)
    assert refused.value.__cause__ is error and "Offered: Orb of Transmutation" in str(refused.value)
