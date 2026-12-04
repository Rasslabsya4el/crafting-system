"""The lower bound per method (#2075, `planner/method_bound.py`): a rare state from which every action costs, by a lower bound, at
least an upper figure of the plan's mean only starts again, unsearched; the plan's mean is the one of the whole search.

The argument (`method_bound.py`'s docstring): starting again is worth exactly the plan's mean `M`; in the game where it is replaced by
a stop at `U >= M`, an abstract problem whose laws never promise more than the actions give bounds every state's value from below;
a state whose least action is bounded at `U` or more is one where starting again is a cheapest action. These tests check the mean
through the entry against the search without the bound (`price_bound=False`) and against a hand equation, the bound against the exact
values of a whole search, state by state, and the laws on hand figures.

Data and prices: as `test_planner_rare.py` (the planner's excerpt, Tasalian Greaves; the dated snapshot without its `bases`).
"""

import dataclasses
import math
from fractions import Fraction

import pytest
from test_planner_entry import BOOTS, data  # noqa: F401 (data: the fixture)
from test_planner_price_bound import SMALL_RARE, both
from test_planner_rare import BASE, SPEED_1, only, snapshot  # noqa: F401 (snapshot: the fixture)
from test_planner_rare_omens import ALCHEMY, alchemy_classes

from crafting_system.solver import pack_model, solve_packed
from crafting_system_poe2.items import Item, Rarity
from crafting_system_poe2.planner import StatedPrice, offers_for, plan_target
from crafting_system_poe2.planner.method_bound import Abstract, MethodBound, _least
from crafting_system_poe2.planner.offers import action_name
from crafting_system_poe2.planner.search import Search
from crafting_system_poe2.targets import Requirement, Target, resolve_target

SPEED_82 = Target(BOOTS, 82, Rarity.RARE, (Requirement(("MovementVelocity",)),))
ORB = Fraction(1010)
STATED = StatedPrice(1000.0, "stated by #2047's test")


def dear_orb(snapshot):
    """Only the Orb of Alchemy and a Perfect Exalted Orb priced 1,010 (`test_planner_price_bound`'s second-ceiling case)."""
    priced = only(snapshot, "Orb of Alchemy", "Perfect Exalted Orb")
    line = dataclasses.replace(priced.prices["Perfect Exalted Orb"], exalted=float(ORB))
    return dataclasses.replace(priced, prices={**priced.prices, "Perfect Exalted Orb": line})


def test_the_least_expectation_gives_each_outcome_its_most_chance_in_order():
    """Outcomes (most chance, figure): (0.25, 0), (0.5, 10), (1, 40): 0.25 x 0 + 0.5 x 10 + 0.25 x 40 = 15; the order of the list
    does not matter, and a chance above what is left is cut to it."""
    assert _least([(1.0, 40.0), (0.5, 10.0), (0.25, 0.0)]) == pytest.approx(15.0)
    assert _least([(0.9, 1.0), (0.9, 2.0)]) == pytest.approx(0.9 * 1.0 + 0.1 * 2.0)


def test_a_dear_orb_plan_restarts_where_the_bound_says_and_keeps_the_hand_mean(data, snapshot):
    """The base stated at 1,000, the Orb of Alchemy (2.28833) and a Perfect Exalted Orb at 1,010 on rare Greaves of item level 1
    (`SPEED_1`, eleven ladders of one tier, 1,000 each but Stun Threshold 800; four prefixes). The hand plan
    (`test_planner_price_bound`): after an Alchemy with one prefix (k = 1) the orb draws a prefix of three, movement speed 1/3,
    else of two, 1/2, else start again; k = 2 and k = 3 start again. Mean 1,000 + S with
    S = 2.28833 + p1 (1010 x 5/3 + (1000 + S)/3) + (p2 + p3)(1000 + S).

    The bound, by hand, at k = 3 (three prefixes, one suffix, no movement speed): every prefix is taken, so the orb adds only suffixes
    and no state after it can meet the target: each is worth the stop, U, and the orb's figure is 1,010 + U >= U: pruned. At k = 2
    (two prefixes, two suffixes): the orb meets it with chance at most 1,000 / (2,000 + 4,800) (the free prefixes' pool, 4,000 less the
    two held groups' 2,000, and the suffixes', 6,800 less 2,000), and a junk add leaves at best two prefixes and three suffixes,
    where the orb meets it with chance at most 1,000 / 2,000 = 1/2 and else leaves k = 3's worth U: 1,010 + (1 - 0.147) (1,010 + U/2)
    is about 2,954 with U the mean, 2,537.56, so it is pruned too. The plan's mean is the hand one, as without the bound."""
    classes = alchemy_classes()
    p1, p2, p3 = classes[1], classes[2], classes[3]
    base = Fraction(1000)
    constant = ALCHEMY + p1 * ORB * Fraction(5, 3)
    multiple = p1 / 3 + p2 + p3
    hand = base + (constant + multiple * base) / (1 - multiple)
    plan, every = both(SPEED_1, dear_orb(snapshot), data, base_price=STATED)
    assert plan.mean_cost == pytest.approx(float(hand), rel=1e-9) and every.mean_cost == pytest.approx(float(hand), rel=1e-9)
    assert plan.pruned > 0 and every.pruned == 0
    assert plan.stopped is None and plan.pruned_above >= plan.mean_cost
    pruned = [step for step in plan.steps if step.move.restart and step.item.rarity is Rarity.RARE]
    prefixes = {sum(1 for mod in step.item.mods if data.mods[mod.mod_id].generation_type == "prefix") for step in pruned}
    assert prefixes == {2, 3}
    assert any(line.startswith(f"Not searched, starting again is as cheap: {plan.pruned:,} states") for line in plan.lines())
    assert every.left_out == 0


@pytest.mark.parametrize(
    "target, names, desecration",
    [
        (SPEED_1, None, True),
        (SMALL_RARE, None, True),
        (SMALL_RARE, None, False),
        (SPEED_1, ("Orb of Alchemy", "Chaos Orb", "Orb of Annulment", "Exalted Orb"), False),
    ],
)
def test_the_same_mean_with_and_without_the_bound(data, snapshot, target, names, desecration):
    prices = snapshot if names is None else only(snapshot, *names)
    plan, every = both(target, prices, data, base_price=BASE, desecration=desecration)
    assert plan.mean_cost == pytest.approx(every.mean_cost, rel=1e-9)
    assert plan.states <= every.states and plan.stopped is None
    assert {step.move for step in plan.steps if not step.move.restart} == {step.move for step in every.steps if not step.move.restart}


def whole_search(data, target, prices, desecration=True):
    """Every state of the whole search over every offer with each action's exact figure (its price and the exact mean after it,
    the reveal's player keeping an option at random), and the plan's mean."""
    goal = resolve_target(target, data)
    offers = offers_for(data, goal.base_id, prices, desecration=desecration).offered
    start = Item.build(data, goal.base_id, target.item_level, Rarity.NORMAL)
    search = Search(data, goal, offers, start, BASE.exalted)
    packed = pack_model(search, [search.start])
    solved = solve_packed(packed.graph)
    graph, value = packed.graph, solved.value
    least = {}
    for i, state in enumerate(packed.states):
        figures = {}
        for a in range(int(graph.act_ptr[i]), int(graph.act_ptr[i + 1])):
            label = packed.actions[a].label
            if label.restart:
                continue
            k = int(graph.act_kernel[a])
            edges = slice(int(graph.k_ptr[k]), int(graph.k_ptr[k + 1]))
            figures[label.action] = float(graph.act_cost[a]) + float((graph.k_prob[edges] * value[graph.k_succ[edges]]).sum())
        least[state] = figures
    mean = BASE.exalted + float(value[packed.index[search.start]])
    return goal, offers, start, search, least, mean


@pytest.mark.parametrize("target", [SMALL_RARE, SPEED_1])
def test_the_bound_is_never_above_a_states_exact_figure(data, snapshot, target):
    """Over every state of the whole search with desecration (the reveal's options kept at random: a plan the player can follow,
    whose figures the bound must not pass either), the bound at U = the exact mean is at most the state's least figure over the
    actions other than starting again, each action's lower figure at most its exact one, and it prunes some state and leaves out
    some action."""
    goal, offers, start, search, exact, mean = whole_search(data, target, snapshot)
    bound = MethodBound(data, goal, start, offers, mean)
    assert bound.off is None
    judged = pruned = dear = 0
    for state, figures in exact.items():
        if state == search.start or search.is_goal(state) or bound.of(state) is None:
            continue
        judged += 1
        assert bound.lower(state) <= min(figures.values(), default=math.inf) * (1 + 1e-9) + 1e-12, state
        lower = {action_name(data, action): figure for action, figure in bound._actions[bound.of(state)].items()}
        for name, figure in figures.items():
            assert lower[name] <= figure * (1 + 1e-9) + 1e-12, (state, name)
        pruned += bound.lower(state) >= mean
        dear += len(bound.dear(state)) if bound.lower(state) < mean else 0
    assert judged and pruned and dear


def test_a_rare_with_no_room_for_the_wanted_side_and_only_exalted_orbs_is_pruned(data, snapshot):
    """Speed boots of item level 82 (movement speed, a prefix), only the Exalted Orb offered: a rare with three junk prefixes can
    never meet the target (no removal is offered), so every state after it is worth the stop and the orb's figure is its price plus U.
    A rare with no mod: the orb meets it with chance at most 1,000 / (44,000 + 69,550) a use (movement speed's weight over the whole
    pool at item level 82), so its figure is at most U and at least the orb's price."""
    goal = resolve_target(SPEED_82, data)
    offers = offers_for(data, goal.base_id, only(snapshot, "Exalted Orb"), desecration=False).offered
    start = Item.build(data, goal.base_id, 82, Rarity.NORMAL)
    bound = MethodBound(data, goal, start, offers, 500.0)
    price = next(offer.price for offer in offers if offer.action.name == "Exalted Orb")
    full_prefixes = Abstract((), (3, 0))
    assert bound.figure(full_prefixes) == pytest.approx(500.0)
    assert bound._lower[full_prefixes] == pytest.approx(price + 500.0)
    empty = Abstract((), (0, 0))
    assert price <= bound.figure(empty) <= 500.0
    assert bound.figure(Abstract((0,), (0, 0))) == 0.0  # the goal


def test_the_bound_is_off_where_its_premise_fails(data, snapshot):
    """No finite upper figure: off, nothing pruned; the search without the price bound gets no lower bound either."""
    goal = resolve_target(SPEED_1, data)
    offers = offers_for(data, goal.base_id, snapshot).offered
    start = Item.build(data, goal.base_id, 1, Rarity.NORMAL)
    assert MethodBound(data, goal, start, offers, math.inf).off is not None
    plan = plan_target(SPEED_1, snapshot, data, base_price=BASE, price_bound=False)
    assert plan.pruned == 0 and plan.pruned_above is None


@pytest.mark.parametrize("target", [SMALL_RARE, SPEED_1])
@pytest.mark.parametrize("above", [1.5, 4.0])
def test_above_the_mean_a_pruned_state_and_a_left_out_action_cost_at_least_starting_again(data, snapshot, target, above):
    """What the search runs: U well above the mean M (the ladder's first plan, 4,367.93 against 1,200.54 on reference craft 1).
    A state whose lower figure is at least U has every action at least M (starting again is a cheapest action there), and an action
    whose lower figure is at least U costs at least M; and the lower figures pass the exact ones by at most U - M (the stop)."""
    goal, offers, start, search, exact, mean = whole_search(data, target, snapshot)
    upper = above * mean
    bound = MethodBound(data, goal, start, offers, upper)
    assert bound.off is None
    for state, figures in exact.items():
        if state == search.start or search.is_goal(state) or bound.of(state) is None:
            continue
        lower = {action_name(data, action): figure for action, figure in bound._actions[bound.of(state)].items()}
        for name, figure in figures.items():
            assert lower[name] <= figure + (upper - mean) * (1 + 1e-9) + 1e-9, (state, name)
        if bound.lower(state) >= upper:
            assert min(figures.values(), default=math.inf) >= mean * (1 - 1e-9), state
        for action in bound.dear(state):
            assert figures.get(action_name(data, action), math.inf) >= mean * (1 - 1e-9), (state, action)


def test_the_bound_stops_its_work_at_the_runs_limit(data, snapshot):
    """A run whose limit is reached before the bound's laws are built: the bound is off with that reason and prunes nothing."""
    goal = resolve_target(SPEED_1, data)
    offers = offers_for(data, goal.base_id, snapshot).offered
    start = Item.build(data, goal.base_id, 1, Rarity.NORMAL)
    bound = MethodBound(data, goal, start, offers, 100.0, lambda: True)
    assert bound.off == "the run's limit came before the bound's laws were built"
    assert not bound.prunes(search_start_state(data, goal, offers, start))


def search_start_state(data, goal, offers, start):
    return Search(data, goal, offers, start, BASE.exalted).start
