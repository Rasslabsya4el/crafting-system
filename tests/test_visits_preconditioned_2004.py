"""The visits of a route page solved where the plain iteration stalls and the cycles are too tangled to solve exactly (#2004).

R17's hinted plan (306,896 kernel classes) left `_route_flow._solved` unsolved: BiCGSTAB flat at a backward error of 1.0, the exact solve by the
cycles refused (17,757 cut rows, 1.0e9 cells past `WOODBURY_CELLS`), and the preconditioned solve of #1484 never tried, as the page's terms had no
sparse form. Every good of its price list then had no count. The fixture is that shape made small, as `test_solver_packed_preconditioned.py` makes
it for the plan's values: one ring of `STATES` states, each a step of its own kernel to the next for a free cost, the last paying 1 c and leaving
for the goal with chance `EXIT`, else back to the first; a memory for the Woodbury step that holds none of its cut rows ("a small machine").

Hand-worked numbers: a run goes round the ring until it leaves, so every state is visited 1 / EXIT times; the free step is used
(STATES - 1) / EXIT times and the paid one 1 / EXIT times, and the mean cost is their sum times the costs.
"""

import math
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from items_support import DATA

from crafting_system.actions.beast_mods import BeastSideSwap
from crafting_system.cli import _route_flow
from crafting_system.cli._plan_file import load_plan, save_plan
from crafting_system.cli._price_marks import _counts, expected_uses
from crafting_system.cli._route_flow import Chain, Kernels, _solved
from crafting_system.items import Side
from crafting_system.planner._offers import Offer, PricedOffer
from crafting_system.solver import _packed_chain

STATES = 5_000  # above `_packed_chain.INVERT_LIMIT` (4,000): the ring is cut and its rows put back by the Woodbury step
EXIT = 1e-4
FREE = 1e-8
LABELS = ("free step", "paid step")


def ring(states: int = STATES, exit_chance: float = EXIT) -> Chain:
    """State `i < states - 1` moves to `i + 1` by its own kernel; the last to the goal (`states`) with `exit_chance`, else to 0."""
    sizes = [1] * (states - 1) + [2]
    ptr = np.concatenate(([0], np.cumsum(sizes))).astype(np.int64)
    succ = np.concatenate((np.arange(1, states), [states, 0])).astype(np.int64)
    prob = np.concatenate((np.ones(states - 1), [exit_chance, 1.0 - exit_chance]))
    key = np.zeros(states, dtype=np.int64)
    key[-1] = 1
    cost = np.full(states, FREE)
    cost[-1] = 1.0
    return Chain(
        list(range(states)), ["goal"], key, tuple(("action", label) for label in LABELS), cost, np.arange(states, dtype=np.int64),
        Kernels(ptr, succ, None, prob), lambda i: None,
    )  # fmt: skip


@pytest.fixture
def small_machine(monkeypatch):
    monkeypatch.setattr(_packed_chain, "WOODBURY_CELLS", 1_000)  # no room to put back a cut row: the exact solve cannot be made


def test_without_a_sparse_form_the_stalled_ring_has_no_counts(small_machine, monkeypatch):
    monkeypatch.setattr(_route_flow._PushTerms, "sparse", lambda self: None)  # main before #2004

    uses = expected_uses(ring(), LABELS)

    assert not _solved(ring()).solved
    assert all(math.isinf(count) for count in uses.values())


def test_the_stalled_ring_is_solved_by_the_preconditioned_iteration_to_the_hand_counts(small_machine):
    chain = ring()

    uses = expected_uses(chain, LABELS)
    done = _solved(chain)

    assert done.solved and done.finishing.all()
    assert uses["free step"] == pytest.approx((STATES - 1) / EXIT, rel=1e-9)
    assert uses["paid step"] == pytest.approx(1 / EXIT, rel=1e-9)
    assert done.visits == pytest.approx(np.full(STATES, 1 / EXIT), rel=1e-9)
    assert float(done.visits @ chain.cost) == pytest.approx(((STATES - 1) * FREE + 1.0) / EXIT, rel=1e-9)  # the counts add up to the mean cost


def test_where_the_cycles_fit_the_same_counts_come_from_the_exact_solve():
    uses = expected_uses(ring(), LABELS)

    assert uses["free step"] == pytest.approx((STATES - 1) / EXIT, rel=1e-9) and uses["paid step"] == pytest.approx(1 / EXIT, rel=1e-9)


def test_the_hitting_chances_have_a_sparse_form_with_the_rows_of_the_states_not_free_kept_as_given():
    """`_PullTerms.sparse`: the free rows of `I - T` times `leave`, a state not free its own value; solved directly it gives `x = b + T x`."""
    import scipy.sparse as sp
    import scipy.sparse.linalg as sla

    chain = ring(states=50, exit_chance=0.25)
    finishing = _route_flow._can_finish(chain)
    system = _route_flow._system(chain, finishing)
    free = np.ones(system.nt, dtype=bool)
    free[10] = False
    terms = _route_flow._PullTerms(system, free)
    b = np.linspace(0.1, 1.0, system.nt)
    form = terms.sparse()

    matrix = sp.csc_matrix((form.value, (form.row, form.col)), shape=(form.size, form.size))
    x = sla.spsolve(matrix, form.scale * b)

    assert x == pytest.approx(b + terms.apply(x), rel=1e-12)
    assert x[10] == pytest.approx(b[10])


def test_a_saved_plan_solves_its_visits_again_when_it_is_read(tmp_path: Path):
    """A chain saved with a failed visits solve cached on it (R17's hinted plan) is read back without it: the code that reads it solves again."""
    chain = ring(states=50, exit_chance=0.25)
    failed = _route_flow._Solved(np.ones(chain.m, dtype=bool), np.zeros(chain.m), False, None, math.inf)
    object.__setattr__(chain, "_solved", ((_route_flow.DENSE_LIMIT, _route_flow.ACCEPT_RESIDUAL, _route_flow.VISITS_TOLERANCE), failed))
    assert all(math.isinf(count) for count in expected_uses(chain, LABELS).values())  # the cache is what the page reads

    read = load_plan(save_plan(tmp_path / "ring.plan", chain, None, DATA), DATA).plan

    assert "_solved" not in read.__dict__
    uses = expected_uses(read, LABELS)
    assert uses["free step"] == pytest.approx(49 / 0.25, rel=1e-12) and uses["paid step"] == pytest.approx(4.0, rel=1e-12)


def test_a_plan_file_of_older_code_that_kept_a_failed_solve_is_read_without_it(tmp_path: Path, monkeypatch):
    chain = ring(states=50, exit_chance=0.25)
    failed = _route_flow._Solved(np.ones(chain.m, dtype=bool), np.zeros(chain.m), False, None, math.inf)
    object.__setattr__(chain, "_solved", ((_route_flow.DENSE_LIMIT, _route_flow.ACCEPT_RESIDUAL, _route_flow.VISITS_TOLERANCE), failed))
    with monkeypatch.context() as old_code:  # the file as the code before #2004 wrote it: the whole `__dict__`, the failed solve with it
        old_code.setattr(Chain, "__getstate__", lambda self: dict(self.__dict__))
        path = save_plan(tmp_path / "old.plan", chain, None, DATA)

    read = load_plan(path, DATA).plan

    assert "_solved" not in read.__dict__ and read.m == 50
    assert expected_uses(read, LABELS)["paid step"] == pytest.approx(4.0, rel=1e-12)


def test_the_currency_a_stand_in_is_paid_in_counts_none_of_its_uses():
    """A beast recipe's rare beasts of any kind are paid as Chaos Orbs (`Action.stand_ins`): they are counted as the beasts, and the Chaos Orb
    row lists no uses of its own, so the rows add up to the plan's cost once (R17's hinted plan: 679.57 of each, counted twice)."""
    swap = BeastSideSwap(Side.PREFIX)
    parts = (("Farric Wolf Alpha", 1, 2.0, "poe.ninja"), ("Chaos Orb", 3, 3.0, "a setting"))
    priced = PricedOffer(Offer(swap.label(DATA), swap, dict(swap.resources(DATA))), 5.0, parts)
    plan = SimpleNamespace(abstraction=SimpleNamespace(data=DATA), offer_of=lambda action: priced)

    counts = _counts(plan, {"swap": swap})

    assert counts == {"Farric Wolf Alpha": {"swap": 1}, "Chaos Orb": {"swap": 0}}
    assert set(swap.stand_ins(DATA)) == {"Chaos Orb"}


def test_inside_the_report_net_the_factors_are_not_begun_past_it_and_the_counts_are_said_not_computed(small_machine, monkeypatch):
    """The page draws inside `report_net`; the incomplete factors (one call no `ask` can cut) are refused past its net (`NoRoom`), the visits
    are left unsolved and the counts are not finite (the page says they could not be computed), never a run killed by the kernel."""
    from crafting_system import parallel
    from crafting_system.cli._report_net import report_net

    monkeypatch.setattr(parallel, "held_mb", lambda under=None, paced=True: 1_000.0)
    monkeypatch.setattr(_route_flow, "ask", lambda *args, **kwargs: None)  # the report's own check between blocks of edges: this process may hold more than the test's net
    with report_net(1_000.5):
        assert parallel.active_memory_net() == 1_000.5
        uses = expected_uses(ring(), LABELS)
    assert parallel.active_memory_net() is None
    assert all(math.isinf(count) for count in uses.values())


@pytest.fixture(scope="module")
def two_leaves_plan():
    """A plan through the planner's entry whose policy has 199 item states on 13 kernels (a bought item, a reforge that loops back, swaps)."""
    from cli_support import price_file
    from test_cli_route_view import TWO_LEAVES, judged_plan

    from crafting_system.prices import PriceEntry
    from crafting_system.targets import parse_target, start_price_key

    target = parse_target(TWO_LEAVES, DATA, source="two.yaml")
    prices = price_file(start=None)
    prices.prices[start_price_key(DATA, target)] = PriceEntry(4.0, "trade-api")
    return judged_plan(target, prices)


def test_through_the_planners_entry_a_plan_whose_visits_only_the_preconditioned_solve_gives_has_every_count_adding_to_its_cost(two_leaves_plan, monkeypatch):
    """A planned item (a reforge that loops back) with the plain solves taken away: no dense solve, BiCGSTAB
    stopped at one step, no exact solve by the cycles; its counts come from the preconditioned solve, and the rows of its price list times their
    prices add up to the plan's cost: the start price and the crafting cost (OR-7)."""
    from crafting_system.cli._price_marks import price_uses
    from crafting_system.cli._route_chain import chain_of_plan
    from crafting_system.solver import _packed_ilu, _packed_linear

    made: list = []

    class Spied(_packed_ilu.Preconditioned):
        def __init__(self, system, drop=None, fill=None):
            super().__init__(system, drop, fill)
            self.max_iter = 4_000  # (the plain iteration's rail is cut to one step below; the preconditioned one keeps its own)
            made.append(self.size)

    monkeypatch.setattr(_route_flow, "DENSE_LIMIT", 0)
    monkeypatch.setattr(_packed_linear, "BICGSTAB_ITERATIONS", 1)
    monkeypatch.setattr(_route_flow._PushTerms, "exact", lambda self: None)
    monkeypatch.setattr(_packed_ilu, "Preconditioned", Spied)
    plan = two_leaves_plan

    uses = price_uses(plan, plan.view_policy, chain=chain_of_plan(plan), all_uses=True)

    assert made  # the counts came from the preconditioned solve
    assert uses and all(use.uses is not None and math.isfinite(use.uses) for use in uses)
    total = math.fsum(use.uses * use.chaos for use in uses)
    cost = plan.start_price.chaos + plan.craft_mean
    assert total == pytest.approx(cost, rel=0.01)  # the ticket's bar
    # exactly, but for the first draw of the bought item, which buys nothing and is counted at 0.05 c once (ADR-0064, the start is visited once)
    assert total + 0.05 == pytest.approx(cost, rel=1e-9)


def test_a_verifying_simulation_whose_workers_pass_the_net_runs_its_blocks_here(monkeypatch):
    """Inside the report's net (`--verify`, #2004 checker) a pool of simulation workers that passes it is killed (`MemoryNetReached`): the
    blocks then run in this process, with the same figures as a run of one process, never a traceback after the plan's record is written."""
    from simulator_support import ITEMS, chain_policy, holds_target

    from crafting_system import parallel
    from crafting_system.simulator import _simulate, simulate

    coin = {"S": (2.0, (("goal", 1), ("S", 2)))}
    alone = simulate(DATA, chain_policy(coin), ITEMS["S"], holds_target, runs=40, seed=5, block=10, workers=1)

    class Passed:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def map(self, *args, **kwargs):
            raise parallel.MemoryNetReached("the workers passed the net")

    monkeypatch.setattr(_simulate.parallel, "WorkerPool", Passed)
    monkeypatch.setattr(_simulate.parallel, "can_inherit", lambda: True)
    report = simulate(DATA, chain_policy(coin), ITEMS["S"], holds_target, runs=40, seed=5, block=10, workers=2)

    assert report == alone


_NOT_A_NUMBER = re.compile(r"\b(inf|nan)\b", re.IGNORECASE)
_MARKET_CLAIMS = ("more than the market showed", "whether the market holds that many")


def test_a_given_route_with_no_finite_mean_keeps_the_steps_own_count_on_its_page():
    """The gap route of `test_cli_route_view`: its policy never finishes, so the solved count of every good is not finite, while its steps
    have finite uses: the page's Buy list says the steps' figure (the Chaos Orb's ≈27), never "inf", "nan" or "could not be computed" for it."""
    from test_cli_route_view import GAP_ROUTE, given, page_of, two_leaf_plan  # noqa: F401  (the module's helpers, not its fixtures)

    from crafting_system.cli._price_marks import price_uses
    from crafting_system.cli._route_player import _counts, units_of
    from crafting_system.cli._route_view import _View

    plan = two_leaf_plan.__wrapped__()
    inp = given(plan, GAP_ROUTE)
    solved = {use.name: use for use in price_uses(plan, inp.policy, inp.risk.mean.value, all_uses=True)}
    assert math.isinf(solved["Chaos Orb"].uses)  # the mix: the solve gives no count ...

    page = page_of(inp)

    assert "Chaos Orb: 1 c each, you use about 26.7 (step 3)" in page  # ... the steps do, and the page says theirs
    assert not _NOT_A_NUMBER.search(re.sub(r"<[^>]+>", " ", page))


@pytest.mark.parametrize("unsolved", [math.inf, math.nan], ids=["inf", "nan"])
def test_a_count_that_could_not_be_solved_makes_no_market_claim_and_prints_no_inf_or_nan(unsolved, monkeypatch):
    """R12's plan with a thin Lifeforce market (10 units, where the plan buys hundreds) and its visits not solved: the step's cost lines make
    no claim on the market (`priced_lines`), and no line prints "inf" or "nan"; the count is said not computed."""
    from cli_support import LIFEFORCE, R12, price_file

    from crafting_system.cli import _price_marks, make_plan
    from crafting_system.cli._route_view import route_page
    from crafting_system.cli._report import build_report
    from crafting_system.prices import PriceEntry
    from crafting_system.prices.provenance import EXCHANGE, Provenance
    from crafting_system.targets import load_target

    prices = price_file()
    prices.prices[LIFEFORCE] = PriceEntry(0.01, "poe.ninja", None, None, Provenance(EXCHANGE, "Test", "2026-10-30", 10.0))
    plan = make_plan(DATA, load_target(R12, DATA), prices)
    assert any(claim in route_page(build_report(plan, DATA), DATA) for claim in _MARKET_CLAIMS)  # solved: the thin market is said

    monkeypatch.setattr(_route_flow, "DENSE_LIMIT", 0)
    monkeypatch.setattr(_route_flow, "_linear", lambda n, terms, b: None)  # the visits are refused
    real = _price_marks.expected_uses
    monkeypatch.setattr(_price_marks, "expected_uses", lambda chain, labels: {label: unsolved for label in real(chain, labels)})
    page = route_page(build_report(plan, DATA), DATA)

    text = re.sub(r"<[^>]+>", " ", page)
    assert not _NOT_A_NUMBER.search(text)
    assert not any(claim in text for claim in _MARKET_CLAIMS)
    assert "could not be computed" in text
