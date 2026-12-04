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
