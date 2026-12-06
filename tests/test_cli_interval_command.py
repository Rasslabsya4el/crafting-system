"""A plan whose actions read a rule axis, solved at every reading and shown with its interval, end to end through the command (ticket #589).

No action the planner offers today reads an axis that is not `planned` (the recombinator and the Awakener's Orb take donors, which the planner
refuses), so the test registers a toy kind: a "lucky craft" that adds R12's "+1 to Level of all Lightning Skill Gems" with a chance the sources
are taken to leave open (the toy axis `toy.luck`, 1/5, 1/2 or 4/5, planned at 1/2), and leaves the amulet as it was otherwise. It is cheap, so
the plan uses it at every reading, and its mean cost is then the craft's price over that chance, worked by hand in `MEANS`.
"""

import dataclasses
import json
from collections.abc import Iterator
from fractions import Fraction

import pytest
from cli_support import R12, R12_KINDS, TODAY, given, given_file, price_file
from items_support import DATA, roll

from crafting_system.actions import Action, Adds, Axis, Finite, Kind, NotApplicableError, OutOfScopeError, Reading, Reads, registered
from crafting_system.budget import Budget
from crafting_system.cli import PlanError, build_report, make_plan
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.planner._axes import AXIS_WORDS, AxisWords
from crafting_system.cli._main import main
from crafting_system.cli._reach import policy_states
from crafting_system.data import GameData
from crafting_system.items import Item, ItemError, Rarity
from crafting_system.prices import PriceEntry
from crafting_system.targets import load_target

GEM = "GlobalLightningGemLevel1"
LUCK = Axis("toy.luck", (Fraction(1, 5), Fraction(1, 2), Fraction(4, 5)), Fraction(1, 2))
LUCKY = "Toy Lucky Craft"
PRICE = 0.01  # Chaos a use, far below a Harvest reforge: the plan takes the craft at every reading


@dataclasses.dataclass(frozen=True)
class LuckyCraft(Action):
    """Adds the +1 Lightning gem mod to a rare item that lacks it with the chance of the reading; otherwise the item is unchanged."""

    def label(self, data: GameData | None = None) -> str:
        return LUCKY

    def resources(self, data: GameData | None = None) -> dict[str, int]:
        return {LUCKY: 1}

    def reads(self, data: GameData) -> Reads:
        return Reads(junk=True, families=frozenset(data.mods[GEM].families))

    def adds(self, data: GameData | None = None, item: Item | None = None) -> Adds:
        return Adds(draws=False)

    def rule_axes(self, data: GameData) -> tuple[Axis, ...]:
        return (LUCK,)

    def outcomes(self, data: GameData, item: Item, reading: Reading | None = None) -> Finite:
        if item.rarity is not Rarity.RARE or any(entry.mod_id == GEM for entry in item.mods):
            raise NotApplicableError("the toy craft works on a rare item without the gem mod")
        luck = (reading or Reading()).get(LUCK.name, LUCK.plan)
        try:
            crafted = item.changed(data, mods=(*item.mods, roll(GEM)))
        except ItemError as error:
            raise NotApplicableError("the gem mod does not fit on the item") from error
        return Finite(data, item, ((luck, crafted), (1 - luck, item)))


def _members(data: GameData, item: Item) -> Iterator[Action]:
    if item.rarity is Rarity.RARE:
        yield LuckyCraft()


LUCKY_KIND = Kind("toy-lucky-craft", _members, order=903)
MEANS = {Fraction(1, 5): PRICE * 5, Fraction(1, 2): PRICE * 2, Fraction(4, 5): PRICE * 5 / 4}  # a geometric number of uses, each PRICE


def r12(*extra: str):
    """R12 with its reforges named and the toy's (#886: with every method on, and the blocking crafts that bench crafts bring, the axis is
    solved at every reading in every round, which held 3.5 GB and 48 s a test on CI; a test here reads the interval, not the rounds). Loaded
    once the toy kinds are registered."""
    return dataclasses.replace(load_target(R12, DATA), actions=("chaos-orb", "harvest-reforge", LUCKY_KIND.name, *extra))


def r12_given(*extra: str):
    """`r12` with its start given (OR-6): since #656 R12's bought start (a Rare whose every mod is fractured) is a listing whose other mods are
    drawn first (OR-43); a test of the axis reads the craft's loop from the item, so its route is the craft alone and its costs `MEANS`."""
    return given(r12(*extra))


def route_labels(plan) -> set[str]:
    """The actions the plan takes in the states its route reaches from the start."""
    return {plan.policy[state].label for state in policy_states(plan.start, plan.policy, plan.is_goal) if not plan.is_goal(state)}


@pytest.fixture
def lucky(monkeypatch):
    monkeypatch.setitem(AXIS_WORDS, LUCK.name, AxisWords("luck", "the chance of the toy craft"))
    with registered(LUCKY_KIND):
        yield dataclasses.replace(price_file(), prices={**price_file().prices, LUCKY: PriceEntry(PRICE, "test")})


def test_a_plan_that_reads_an_axis_is_solved_at_every_reading_not_refused(lucky):
    plan = make_plan(DATA, r12_given(), lucky)

    assert plan.readings is not None
    assert route_labels(plan) == {LUCKY}
    assert plan.mean_remaining == pytest.approx(MEANS[LUCK.plan])  # the plan is the route at the plan reading
    costs = {reading[LUCK.name]: cost.value for reading, cost in plan.readings.plan.costs.items()}
    assert costs == pytest.approx(MEANS)  # the driver's costs are without the start item; the answer adds it


def test_the_report_carries_the_interval_of_the_plan_over_the_grid(lucky):
    report = build_report(make_plan(DATA, r12_given(), lucky), DATA)

    assert report.interval is not None and report.interval.axes == (LUCK.name,)
    assert report.interval.plan_reading == "luck = 0.5"
    assert report.interval.best.value == pytest.approx(MEANS[Fraction(4, 5)])  # the start item included: given, it costs 0 (OR-6)
    assert report.interval.worst.value == pytest.approx(MEANS[Fraction(1, 5)])
    assert report.interval.worst_reading == "luck = 0.2"


def test_the_command_shows_the_interval_in_the_text_the_json_and_the_page(lucky, tmp_path, capsys, monkeypatch):
    from crafting_system.cli import _main

    # counted in states, not in the default budget's memory share: a process that already holds real game data stops at once (tests/conftest.py)
    monkeypatch.setattr(_main, "run_budget", lambda *args, **kwargs: Budget.in_states(100_000))
    out = tmp_path / "policy.json"
    # R12 planned with the methods of `r12`, given as the run's setting (#405)
    # its start given (OR-6): the craft's loop from the item, no draw of a bought listing first (#656)
    code = main([str(given_file(tmp_path)), "--json", str(out), "--methods", ",".join(r12().actions)], data=DATA, prices=lucky, env={}, today=TODAY)

    shown = capsys.readouterr().out
    assert code == 0, shown
    assert "Plan and its interval" in shown and "luck = 0.2: the plan costs" in shown
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["interval"]["rule_axes"] == [{"axis": LUCK.name, "words": "the chance of the toy craft"}]
    assert [row["reading"] for row in document["interval"]["readings"]] == ["luck = 0.2", "luck = 0.5", "luck = 0.8"]
    page = (tmp_path / f"{R12.stem}.route.html").read_text(encoding="utf-8")
    assert "the chance of the toy craft" in page
    assert f"{MEANS[Fraction(4, 5)]:,.2f} to {MEANS[Fraction(1, 5)]:,.2f} Chaos over the grid" in page  # the given start costs 0 (OR-6)


def test_a_solver_that_takes_no_reading_is_refused_with_the_rule_in_words(lucky):
    with pytest.raises(PlanError, match="the chance of the toy craft"):
        make_plan(DATA, r12(), lucky, solver="packed")


def test_the_envelope_search_plans_every_reading_as_the_whole_walk_does(lucky):
    # each reading is searched by the envelope search (#1111): the same plan and the same costs at every reading as the walk of every item
    searched, walked = make_plan(DATA, r12_given(), lucky, solver="envelope"), make_plan(DATA, r12_given(), lucky, solver="object")

    assert searched.search is not None and walked.search is None
    for plan in (searched, walked):
        assert route_labels(plan) == {LUCKY}
        costs = {reading[LUCK.name]: cost.value for reading, cost in plan.readings.plan.costs.items()}
        assert costs == pytest.approx(MEANS)


def test_a_plan_whose_route_reads_no_axis_has_no_interval_block(lucky):
    dear = dataclasses.replace(lucky, prices={**lucky.prices, LUCKY: PriceEntry(1e6, "test")})  # the reforge wins: the plan never crafts

    plan = make_plan(DATA, r12(), dear)

    # dearer than buying the amulet again and following the plan made without it, at every reading: cut before any reading is searched (#1111)
    assert plan.readings is None and LUCKY not in route_labels(plan)
    assert any(LUCKY in limit.labels for limit in plan.limits if limit.what == "Not searched")
    assert build_report(plan, DATA).interval is None


def test_a_time_budget_applies_to_a_plan_searched_at_every_reading(lucky):
    plan = make_plan(DATA, r12(), lucky, budget=60.0)

    assert plan.readings is not None and plan.approximation is None and plan.search is not None
    assert "The time budget was not applied" not in [limit.what for limit in plan.limits]


# R12's five methods and the lucky craft, through the planner's entry, counted in states (#1111). On main before #1111 each reading was solved
# whole (three walks of every item; over 100 s and 2 GB on the cheap case, past 160 s on the dear one): a net of this many states is the
# whole run's here, and it never binds: the dear craft is cut before any reading is searched, and the cheap one is searched once per reading.
NAMED_STATES = 1_000


def r12_named_and_lucky():
    """R12 with `R12_KINDS` named and the toy's: the case of #1111."""
    return dataclasses.replace(load_target(R12, DATA), actions=(*R12_KINDS, LUCKY_KIND.name))


def test_a_dear_craft_that_reads_an_axis_is_cut_before_any_reading_is_searched(lucky):
    dear = dataclasses.replace(lucky, prices={**lucky.prices, LUCKY: PriceEntry(1e6, "test")})

    plan = plan_target(DATA, r12_named_and_lucky(), dear, PlanSettings(recipe_starts=False, budget=Budget.in_states(NAMED_STATES)))

    assert plan.readings is None and LUCKY not in route_labels(plan)
    assert plan.search is not None and plan.search.exact and plan.search.touched <= NAMED_STATES
    assert any(LUCKY in limit.labels for limit in plan.limits if limit.what == "Not searched")


def test_a_cheap_craft_that_reads_an_axis_is_searched_once_per_reading(lucky):
    plan = plan_target(DATA, given(r12_named_and_lucky()), lucky, PlanSettings(recipe_starts=False, budget=Budget.in_states(NAMED_STATES)))

    assert plan.readings is not None and route_labels(plan) == {LUCKY}
    assert plan.search is not None and plan.search.exact
    costs = {reading[LUCK.name]: cost.value for reading, cost in plan.readings.plan.costs.items()}
    assert costs == pytest.approx(MEANS)
    assert plan.readings.proven_optimal


SHAKY = "Toy Shaky Craft"


@dataclasses.dataclass(frozen=True)
class ShakyCraft(LuckyCraft):
    """The lucky craft, but with no rule at the lowest reading: the model of that reading leaves it out (a gap)."""

    def label(self, data: GameData | None = None) -> str:
        return SHAKY

    def resources(self, data: GameData | None = None) -> dict[str, int]:
        return {SHAKY: 1}

    def outcomes(self, data: GameData, item: Item, reading: Reading | None = None) -> Finite:
        if (reading or Reading()).get(LUCK.name, LUCK.plan) == Fraction(1, 5):
            raise OutOfScopeError("no rule for the toy craft at this reading")
        return super().outcomes(data, item, reading)


def test_a_gap_of_another_reading_is_said_in_the_limits(lucky):
    shaky = Kind("toy-shaky-craft", lambda data, item: (ShakyCraft(),) if item.rarity is Rarity.RARE else (), order=904)
    prices = dataclasses.replace(lucky, prices={**lucky.prices, SHAKY: PriceEntry(PRICE, "test")})
    with registered(shaky):
        plan = make_plan(DATA, r12("toy-shaky-craft"), prices)

    assert not plan.abstraction.gaps.entries()  # the plan reading has a rule everywhere
    said = [limit for limit in plan.limits if any(text.startswith(SHAKY) for text in limit.labels)]
    assert said, [limit.what for limit in plan.limits]


WIDE = Axis("toy.wide", (Fraction(1, 2), Fraction(1)), Fraction(1))
WIDER = "Toy Wider Craft"


@dataclasses.dataclass(frozen=True)
class WiderCraft(LuckyCraft):
    """Sure at the plan reading; at the other, a failure adds Life instead, an item the plan reading never reaches (another support)."""

    def label(self, data: GameData | None = None) -> str:
        return WIDER

    def resources(self, data: GameData | None = None) -> dict[str, int]:
        return {WIDER: 1}

    def rule_axes(self, data: GameData) -> tuple[Axis, ...]:
        return (WIDE,)

    def outcomes(self, data: GameData, item: Item, reading: Reading | None = None) -> Finite:
        if item.rarity is not Rarity.RARE or any(entry.mod_id in (GEM, "IncreasedLife1") for entry in item.mods):
            raise NotApplicableError("the toy craft works on a rare item without the gem mod or Life")
        luck = (reading or Reading()).get(WIDE.name, WIDE.plan)
        try:
            crafted = item.changed(data, mods=(*item.mods, roll(GEM)))
            missed = item.changed(data, mods=(*item.mods, roll("IncreasedLife1")))
        except ItemError as error:
            raise NotApplicableError("the mod does not fit on the item") from error
        return Finite(data, item, ((Fraction(1), crafted),) if luck == 1 else ((luck, crafted), (1 - luck, missed)))


def test_a_reading_whose_outcomes_reach_what_the_plan_reading_never_searched_is_planned_as_by_the_whole_walk(monkeypatch):
    # #1111 (the checker's case): a search from the state the plan's route reaches only under the other reading would restart at that state, not
    # at the start item, so the readings are then solved whole, and the costs are the whole walk's
    monkeypatch.setitem(AXIS_WORDS, WIDE.name, AxisWords("width", "the chance of the toy craft"))
    kind = Kind("toy-wider-craft", lambda data, item: (WiderCraft(),) if item.rarity is Rarity.RARE else (), order=905)
    prices = dataclasses.replace(price_file(), prices={**price_file().prices, WIDER: PriceEntry(PRICE, "test")})
    with registered(kind):
        target = dataclasses.replace(load_target(R12, DATA), actions=("chaos-orb", "harvest-reforge", kind.name))
        plans = [make_plan(DATA, target, prices, solver=solver) for solver in ("envelope", "object")]

    tables = [
        {(c[WIDE.name], r[WIDE.name]): cost.value for c, route in plan.readings.routes.items() for r, cost in route.costs.items()} for plan in plans
    ]
    assert tables[0] == pytest.approx(tables[1])
    assert plans[0].readings.robust_differs == plans[1].readings.robust_differs
