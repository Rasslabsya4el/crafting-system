"""The common denominator of a kernel's chances is made under the net's questions, and the weights are the same integers as before (#2318,
OR-39, OR-40).

The probe of #2312 (`.claude/scratch/t2312/probe.{mem,stacks}`) saw one draw kernel of the every-method sweep spend about 25 s in one call of
`math.lcm` over every outcome's denominator, with no question of the net possible inside it: a time net could be passed by that call's length.
`abstraction.integer_weights` now folds the common denominator one distinct denominator at a time and asks the net after each, makes the
quotient of each distinct denominator once, and divides the weights in place. The weights it gives are the same integers (exact, never
rounded), so no plan changes: the belt of `test_planner_blocking_crafts` (183.00 Chaos, worked by hand in `test_second_time_limit`) is checked
kernel by kernel against the making of before. What a search does with a `NetReached` raised inside the making (the kernel left unmade, the
plan in hand kept) is #2312's, through the planner's entry in `test_plan_kept_on_memory_death_2312`; the kernels of the belt's later search
have one distinct denominator each (its first search has one kernel of two), so the fold's own questions are shown here on hand-worked kernels.
"""

import math
from fractions import Fraction
from functools import reduce

import pytest
from test_plan_kept_on_memory_death_2312 import every_piece_asks, one_stage  # noqa: F401 (fixture)
from test_planner_blocking_crafts import _prices, data  # noqa: F401 (fixtures)
from test_proof_words import rounds  # noqa: F401 (fixture)
from test_second_time_limit import Shown, _target

from crafting_system import budget as budget_module
from crafting_system.abstraction import _kernel, integer_weights
from crafting_system.planner import plan_cost, plan_target


def weights_before(kernel):
    """`integer_weights` as #2312 left it, without the net: one `math.lcm` over every outcome's denominator, then each weight, then the gcd."""
    common = math.lcm(*(chance.denominator for chance in kernel.values()))
    scaled = {state: chance.numerator * (common // chance.denominator) for state, chance in kernel.items()}
    divisor = reduce(math.gcd, scaled.values())
    return {state: weight // divisor for state, weight in scaled.items()}


# by hand: 2/9, 4/9 and 1/3 on the common denominator 9 are 2, 4, 3 (no common factor); 2/9 and 4/9 alone are 2 and 4, divided by 2
SHARED = {"a": Fraction(2, 9), "b": Fraction(4, 9), "c": Fraction(1, 3)}
PART = {"a": Fraction(2, 9), "b": Fraction(4, 9)}


@pytest.mark.parametrize(("kernel", "weights"), [(SHARED, {"a": 2, "b": 4, "c": 3}), (PART, {"a": 1, "b": 2})], ids=["shared", "divided"])
def test_the_weights_are_the_hand_worked_integers_with_a_net_or_without(every_piece_asks, kernel, weights):
    assert integer_weights(kernel) == weights == weights_before(kernel)
    with budget_module.asking(lambda: None):
        assert integer_weights(kernel) == weights


def test_the_common_denominator_is_folded_under_the_net(monkeypatch, every_piece_asks):
    # four coprime denominators: the net is asked after each is folded in, before any weight is made (one `math.lcm` of all asked nothing)
    events = []
    real_lcm = math.lcm

    def lcm(*args):
        events.append("lcm")
        return real_lcm(*args)

    monkeypatch.setattr(_kernel.math, "lcm", lcm)
    kernel = {i: Fraction(1, p) for i, p in enumerate((7, 11, 13, 17))}
    kernel[4] = 1 - sum(kernel.values())  # 1 - 2,431+1,547+1,309+1,001 over 17,017 = 10,729/17,017
    with budget_module.asking(lambda: events.append("ask")):
        weights = integer_weights(kernel)
    made = list(events)  # what the making did (the check below calls `math.lcm` too)
    assert weights == weights_before(kernel) == {0: 2_431, 1: 1_547, 2: 1_309, 3: 1_001, 4: 10_729}
    assert made[:8] == ["lcm", "ask"] * 4  # 7, 11, 13 and 17 folded in (the last outcome's 17,017 is a fifth)
    assert made.count("lcm") == 5  # the distinct denominators, each once
    # the questions: one per denominator folded, one per quotient made, one per outcome weighed (no division: the gcd is 1)
    assert made.count("ask") == 5 + 5 + 5


def test_a_net_reached_inside_the_fold_makes_no_weight(monkeypatch, every_piece_asks):
    kernel = {i: Fraction(1, p) for i, p in enumerate((7, 11, 13, 17))}
    kernel[4] = 1 - sum(kernel.values())
    events = []
    real_lcm = math.lcm

    def lcm(*args):
        events.append("lcm")
        return real_lcm(*args)

    def net():
        events.append("ask")
        return "the process held 7,000 MB, the limit is 6,144 MB" if events.count("ask") == 2 else None

    monkeypatch.setattr(_kernel.math, "lcm", lcm)
    with pytest.raises(budget_module.NetReached, match="7,000 MB"), budget_module.asking(net):
        integer_weights(kernel)
    assert events == ["lcm", "ask", "lcm", "ask"]  # stopped after the second of five denominators: the common one was not whole yet


def test_repeated_denominators_are_folded_once(monkeypatch, every_piece_asks):
    # a draw's outcomes share few denominators: 1,000 outcomes of 1/1,000 fold one denominator, not 1,000
    asked = []
    with budget_module.asking(lambda: asked.append(1)):
        weights = integer_weights({i: Fraction(1, 1_000) for i in range(1_000)})
    assert set(weights.values()) == {1}
    assert len(asked) == 1 + 1 + 1_000  # one fold, one quotient, one per outcome


def test_every_kernel_of_the_belt_is_weighed_as_before(tmp_path, data, rounds, monkeypatch):
    # through the planner's entry: every kernel the run weighs gets the integers of the making of before, and the plan is the hand-worked one
    real = _kernel.integer_weights
    seen = []

    def weights(kernel):
        out = real(kernel)
        assert out == weights_before(kernel)
        seen.append(len(kernel))
        return out

    monkeypatch.setattr(_kernel, "integer_weights", weights)
    monkeypatch.setattr("crafting_system.planner._envelope_plan.integer_weights", weights)
    plan = plan_target(data, _target(tmp_path, data), _prices(), one_stage(Shown(), budget=None))
    assert seen and max(seen) > 1
    assert round(plan_cost(plan), 2) == 183.0

