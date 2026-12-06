"""The exact draw asks the run's net as every structure of its making grows, its last build included (#2220; #1238, OR-39, OR-40).

`actions.draw.exact_distributions` asked the net (`budget.asking`, through `Allowance.add`) as its walk, its groups and its spreads grew, but not as
it built the outcomes it returns: one dict entry for each outcome, about 0.9 KB each beside what the walk holds. On a draw of 48 labels over 43
weight classes and 3 + 3 free slots (4.8 million outcomes) that build took the process from 6.8 to 11.0 GB with no question asked
(`.claude/scratch/t2220/replay-full.log`), and a run under a 12,288 MB net was killed by the kernel at 16.7 GB, with no plan and no words. Now
the build asks as it grows (`Allowance.tick`, one question per `budget.ASK_EVERY` outcomes at most), and so does the abstraction's reading of
the draw into state terms (`Abstraction._expanded_distribution`); the store does not copy a walk it will not keep.

A tick is never a count: a run counted in states makes the same pieces and stops where it stopped before (pinned below on hand-worked numbers).
No test here reads the clock or allocates: memory is a figure the test gives.
"""

from fractions import Fraction

import pytest
from coarse_support import abstraction
from proto_draw_support import draws, family
from test_packed_walk_light import START_ITEM, make_offers

from crafting_system import budget, parallel
from crafting_system.abstraction import Abstraction
from crafting_system.actions import draw
from crafting_system.items import Side
from crafting_system.planner import _envelope
from crafting_system.planner._envelope import Net, NoPolicy
from crafting_system.planner._envelope_plan import envelope_result

PREFIX, SUFFIX = Side.PREFIX, Side.SUFFIX
REASON = "the test net"

# A hand pool: two prefix families of two mods each, two suffix families (one of two mods), three draws, two slots a side.
POOL = (
    family("A", PREFIX, ("A1", 100), ("A2", 300)),
    family("B", PREFIX, ("B1", 100), ("B2", 50)),
    family("C", SUFFIX, ("C1", 70), ("C2", 30)),
    family("D", SUFFIX, 400),
)
FREE = {PREFIX: 2, SUFFIX: 2}


def made(**kwargs):
    return draw.exact_distributions(POOL, FREE, None, draws(3), 0, lambda mod: mod.id, (), **kwargs)[0]


@pytest.fixture(autouse=True)
def every_piece_asks(monkeypatch):
    """Every piece asks its net, whatever the clock reads; no question reads `/proc`."""
    monkeypatch.setattr(budget, "ASK_EVERY", 1)
    monkeypatch.setattr(budget, "ASK_SECONDS", 0.0)
    monkeypatch.setattr(parallel, "held_mb", lambda under=None: 1.0)


# ---- the draw alone, on hand-counted pieces -----------------------------------------------------------------------------------------------


def test_the_build_of_the_outcomes_asks_once_for_each_outcome():
    plain = made()
    with budget.counting(10**9) as counted:  # the pieces of the walk, counted as a run counted in states counts them
        made()
    pieces = sum(counted.made.values())
    asked = []
    with budget.asking(lambda: asked.append(1) or None):
        assert made() == plain
    assert len(asked) == pieces + len(plain)  # the walk's pieces, then one question for each outcome built; before #2220: the pieces only


def test_a_net_reached_inside_the_build_stops_the_draw():
    with budget.counting(10**9) as counted:
        made()
    pieces = sum(counted.made.values())
    asked = []

    def net():  # reached at the first question past the walk's pieces: inside the build of the outcomes
        asked.append(1)
        return REASON if len(asked) > pieces else None

    with pytest.raises(budget.NetReached) as reached, budget.asking(net):
        made()
    assert reached.value.reason == REASON and len(asked) == pieces + 1


def test_the_draw_under_a_net_that_is_not_reached_is_the_same_to_the_last_digit_and_in_the_same_order():
    plain = made()
    with budget.asking(lambda: None):
        asked = made()
    assert list(asked.items()) == list(plain.items())  # the same outcomes, the same exact chances, the same order
    assert sum(plain.values()) == 1 and all(isinstance(chance, Fraction) for chance in plain.values())


def test_a_run_counted_in_states_counts_the_same_pieces_as_before():
    """The pieces of this draw, counted by hand on the code before #2220 (35f72055): a tick is not a count, so they stay."""
    with budget.counting(10**9) as counted:
        plain = made()
    assert counted.made == {"end state": 14, "group": 4, "spread": 12, "way": 32}
    assert len(plain) == 20
    with pytest.raises(budget.OutcomesCut) as cut, budget.counting(31):  # cut where it was cut: at the 32nd way
        made()
    assert (cut.value.stage, cut.value.made) == ("way", 32)
    with budget.counting(32):  # and made whole at 32, as before
        made()


def test_the_store_does_not_copy_a_walk_it_will_not_keep(monkeypatch):
    copied = []
    real_add = draw.DrawStore._add
    monkeypatch.setattr(draw.DrawStore, "_add", lambda self, key, entry: copied.append(entry) or real_add(self, key, entry))  # gets the copy
    with draw.sharing(limit=1) as store:  # a limit of one outcome: no walk of this pool is kept
        first = made()
        assert copied == []  # before #2220 the walk was copied, then refused
        assert len(store) == 0 and store.walks == 1
        assert made() == first and store.walks == 2  # made again, the same


# ---- through the planner's entry: the search's memory net met inside the draw's build ---------------------------------------------------


def test_the_search_stops_at_its_memory_net_inside_the_draws_build_and_says_so(monkeypatch):
    """The memory the search reads passes its net only once a draw the search makes has begun its build (the first outcome made, `frozenset`
    in the draw): the code before #2220 asked nothing until the draw had built every outcome; now the build's first question stops it, with the
    words of a stop inside the making of a kernel, and the search ends with them."""
    ab = abstraction()
    built = []
    searching = []
    netted = _envelope.Search._netted_kernel

    def making(self, state, position):  # the search's own making of a kernel (the bound's build before it asks its own net)
        searching.append(1)
        try:
            return netted(self, state, position)
        finally:
            searching.pop()

    def outcome(pairs):  # the draw's build makes each outcome with `frozenset`: a mark of how far it went
        if searching:
            built.append(1)
        return frozenset(pairs)

    monkeypatch.setattr(_envelope.Search, "_netted_kernel", making)

    monkeypatch.setattr(draw, "frozenset", outcome, raising=False)
    monkeypatch.setattr(_envelope, "resident_mb", lambda under=None: 10_000.0 if built else 1.0)
    with pytest.raises(NoPolicy) as stopped:
        envelope_result(ab, ab.compress(START_ITEM), make_offers(), net=Net(memory_mb=5_000.0))
    words = str(stopped.value.stopped)
    assert "10,000 MB" in words and "inside the making of the next action's outcomes: it was left unmade" in words
    assert len(built) == 1  # stopped at the first outcome built, not after the draw's last


def test_the_search_under_a_net_it_never_reaches_finds_the_same_plan(monkeypatch):
    ab = abstraction()
    free = envelope_result(ab, ab.compress(START_ITEM), make_offers())
    monkeypatch.setattr(_envelope, "resident_mb", lambda under=None: 1.0)
    ab = abstraction()
    netted = envelope_result(ab, ab.compress(START_ITEM), make_offers(), net=Net(memory_mb=5_000.0))
    assert netted.solution.values == free.solution.values and netted.solution.policy == free.solution.policy


def test_the_reading_of_a_draw_into_state_terms_asks_once_for_each_entry(monkeypatch):
    """`Abstraction._expanded_distribution` builds one entry for each outcome of the draw read through the abstraction (the Chaos Orb's kernel at
    the start): every question the kernel's making asks is a piece it counts (`Allowance.add`), an outcome the draw builds or such an entry."""
    entries, outcomes = [], []
    reading, engine = Abstraction._expanded_distribution, draw.exact_distributions

    def read(self, signature, part):
        found = reading(self, signature, part)
        entries.append(len(found))
        return found

    def drawn(*args, **kwargs):
        found = engine(*args, **kwargs)
        outcomes.append(sum(map(len, found)))
        return found

    monkeypatch.setattr(Abstraction, "_expanded_distribution", read)
    monkeypatch.setattr(draw, "exact_distributions", drawn)
    chaos = make_offers()[0].offer.action
    counted_ab = abstraction()
    with budget.counting(10**9) as counted:  # the pieces, counted (a count asks nothing)
        counted_ab.kernel(counted_ab.compress(START_ITEM), chaos)
    entries.clear(), outcomes.clear()
    asked = []
    ab = abstraction()
    with budget.asking(lambda: asked.append(1) or None):
        ab.kernel(ab.compress(START_ITEM), chaos)
    assert entries and outcomes and sum(entries) > 1
    assert len(asked) == sum(counted.made.values()) + sum(outcomes) + sum(entries)


def test_the_views_of_one_walk_under_a_net_that_is_not_reached_are_the_same_to_the_last_digit():
    """A walk read through views (one coarser label each, one of them needing a label: a Fractured Fossil's reading) builds each view's
    outcomes in the same loop: the same dicts, in the same order, asked or not."""
    views = [(lambda mod: mod.id[0], None), (lambda mod: mod.id in ("A1", "C2"), lambda value: value in ("A1", "C2"))]

    def walked():
        return draw.exact_distributions(POOL, FREE, None, {2: Fraction(1, 3), 3: Fraction(2, 3)}, 0, lambda mod: mod.id, views)

    plain = walked()
    with budget.asking(lambda: None):
        asked = walked()
    assert [list(shown.items()) for shown in asked] == [list(shown.items()) for shown in plain]
    assert len(plain) == 3 and all(plain)
