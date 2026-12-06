"""One budget of time and memory for a whole plan, and one list of what bound (ticket #825; OR-12, OR-13, OR-32, OR-33).

A run of the planner is one `Budget`: the time it aims at (`aim_seconds`, about a minute: the point after which the exact proof gives way to the
stop at a proved 1%, OR-32), and a stop-and-say-so net of time and memory (`seconds`, `memory_mb`; OR-33's 10 minutes until every method family
has its bound). The figures are named settings (`AIM_SECONDS`, `NET_SECONDS`, `MEMORY_SHARE`), never route constants; the user sets them in the
planner settings or on the command line (#537).

**One clock.** `Budget.start()` gives the `Clock` of the run. Every stage reads the same clock: the search (a `Net` made from what is left,
`Clock.left`), the walks of the whole graph and the bound pruning (`checkpoint`, between two states), the Lock's check, the risk's attempt runs (the
time left, #745), the start options (one clock across them). No stage has a fixed share but the bound's build (below). The stages that make the answer (the walks, the bound
pruning, the search) may take the whole net: until a plan closes there is nothing to show. The stages that refine an answer already in hand (the
Lock's check, the percentiles, which OR-34 adds after the route) take what is left, and when nothing is left they say so and the answer is kept
(the plan without the Lock; the percentiles of a coarser step, or of the slower method). Inside the search, the bound's build takes at most
a quarter of the time it is given (`planner._envelope_plan.build_stop`), a hand-set share set from the search/build ratio on R04 (3.7) and R14 (6.2);
a search that begins with a plan in hand (a round of offers after the first plan) keeps no room for its search and its build may take it all (#1099).
A run counted in states (`Budget.in_states`) has no time net: each stage counts its own work instead, as `in_states` says (#1101).

**What bound.** A stage that a limit stopped records it on the clock (`Clock.bind`), with the stage, the limit and its figures; the plan lists
them all in one limit of its answer (`planner._limits.budget_limit`, #378). A stop never passes silently (OR-12): a stage either finishes, or stops at a
point the answer states (OR-13).

**Where the clock is.** `running(clock)` makes it the run's clock for a block (`active()`), so a check deep in a walk needs no argument passed down
through every layer, and a plan inside another (a start option, a reading of a rule axis) shares the run's clock instead of starting its own. A
`checkpoint` past the net raises `BudgetExceeded`, which is a `BaseException`: the stage's own `except Exception` (a pool that fell back to a
serial run, a refused offer) must not swallow the stop and run on.

**Memory.** `process_mb` reads the resident memory of a process on Linux (`/proc`), Windows (`GetProcessMemoryInfo`, the working set) and macOS
(`proc_pidinfo`, the resident size) (#540); `physical_mb` the machine's memory, of which the default memory net is `MEMORY_SHARE`.
"""

import contextlib
import contextvars
import ctypes
import math
import os
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

AIM_SECONDS = 60.0  # OR-32, OR-33: a plan aims at about a minute; past it the search stops at its proved gap (OR-39, #925), and the forecast of the walk paths reads it
PROOF_GAP = 0.01  # OR-32, OR-39: past the aim, the search stops by itself when its plan is proved to cost at most this share more than the cheapest; 0 keeps the exact proof (#826, #925)
NET_SECONDS = 600.0  # OR-33: the stop-and-say-so net of a plan, until every method family has its bound (#822, ticket 4)
MEMORY_SHARE = 0.8  # the default memory net: this share of the machine's physical memory (a runner of 16 GB stops at 12.8 GB, before it is killed)
EARLY_SECONDS = 1.0  # a stage that stops this much or more before its time limit stopped early, to leave room for what follows (`Binding.early`)
MEMORY_POLL_SECONDS = 0.5  # a checkpoint reads the memory at most this often (the clock it reads every time)
ASK_EVERY = 1024  # a making under a net on the clock (`asking`) looks at the clock once every this many pieces: one kernel can take minutes and gigabytes (#1238)
ASK_SECONDS = 0.25  # ... and asks its net at most this often: a question reads the memory of the process and its workers (`parallel.held_mb`: microseconds under the net, its own pace past it, #1252)
BUILD_PER_STATE = 100.0  # a run counted in states (`Budget.in_states`): the bound's build of a search may do this many pieces of work per state of that search's net (#1101; `Budget.build_per_state`)

AFTER_NET = 0.05  # the share of its time net the work that prices or refines an answer already in hand may take past the net (the pricing of the answer after a stop, `planner._envelope.LAST_PRICING`, #1516; the cost figures' moments, `risk._regen.moments_late`, #1553): a share of the net, so the same on any machine (OR-39, OR-40)

NO_PLAN = "no plan found yet"  # what a stop leaves when the stage had no plan to keep (OR-33)

TIME = "time"
MEMORY = "memory"
STATES = "states"
PIECES = "pieces of work"  # the unit of the bound's build in a run counted in states: a (member, offer) pair it looks at, or one offer's floor worked out (#1101)


@dataclass(frozen=True)
class Budget:
    """The time and memory one run may take (see the module text). None for a figure means no limit of that kind.

    `aim_seconds` is what the plan aims at: under it the envelope search keeps proving, past it the search stops at the proved `gap` (OR-39 as
    the dispatcher decided on #925; `_plan.search_gap`), and the retired forecast of `_decide` reads it for a walk asked for by name; with no aim
    the stop at the gap applies from the first round. `seconds` and `memory_mb` are the
    net that stops the run and says so; `states` is a net on the states the envelope search knows (for tests and measurements), asked between
    its rounds: beside a time or memory net the search's first plan is built whole before the first round, so its reach can pass the figure. A
    run with a states net and no time net counts its work in states (`in_states`), and its plan then does not depend on the machine's speed:
    there the net is asked at every state of the first plan's chain and of each round, and inside the making of each kernel (`Allowance`, #1105),
    so the search knows at most the figure.
    `build_per_state` is read only by a run counted in states: the bound's build of each search may do that many pieces of work (`PIECES`) per
    state of the search's own states net, as under the time net it may take a quarter of the search's seconds (`_envelope_plan.build_stop`);
    a search that begins with a plan in hand (a round of offers after the first plan) may take the whole: `1 + SEARCH_PER_BUILD` times that (#1099).
    `gap` is the proof the run owes once the plan has passed its aim (OR-32 as narrowed by OR-39, #925): the envelope search then stops by itself
    at the first round whose plan is proved to cost at most this share more than the cheapest; 0 keeps the proof exact. A craft whose proof
    closes inside the aim is proved the cheapest; a longer one ends at the gap it proved. Every figure is a setting of the machine and the user the run is for, never a constant sized
    for one machine (OR-40).
    """

    aim_seconds: float | None = AIM_SECONDS
    seconds: float | None = NET_SECONDS
    memory_mb: float | None = None
    states: int | None = None
    gap: float = PROOF_GAP
    build_per_state: float = BUILD_PER_STATE

    def __post_init__(self) -> None:
        if not (self.gap >= 0 and math.isfinite(self.gap)):
            raise ValueError(f"the budget's gap is a share, zero or more (0.01 is 1%); got {self.gap!r}")
        if not (self.build_per_state > 0 and math.isfinite(self.build_per_state)):
            raise ValueError(f"the budget's build_per_state is a number of pieces of work per state, above zero; got {self.build_per_state!r}")
        for name in ("aim_seconds", "seconds", "memory_mb"):
            value = getattr(self, name)
            if value is not None and not (value >= 0 and math.isfinite(value)):
                raise ValueError(f"the budget's {name} must be a number, zero or more, or None for no limit; got {value!r}")

    @classmethod
    def unlimited(cls) -> "Budget":
        """No aim, no net and no gap: every stage runs to its end and every proof is exact (a library call, a measurement, a test of the exact answer)."""
        return cls(None, None, None, None, 0.0)

    @property
    def counted(self) -> bool:
        """Whether the run counts its work in states (`in_states`): a states net and no time net."""
        return self.seconds is None and self.states is not None

    @classmethod
    def in_states(cls, states: int, gap: float = 0.0, build_per_state: float = BUILD_PER_STATE) -> "Budget":
        """A run counted in work, not seconds: a net of `states` states known, no aim, no time net and no memory net, and the proof `gap` from
        the first round (0: exact). Nothing that decides anything in the run then reads the clock, so the same target under the same figure gives
        the same plan and the same answer on every machine (#886); the cost figures' ladder has no time net either (`risk._regen.ladder_net`).

        Every stage counts its work in a unit of its own and stops by it, saying so (OR-12, OR-13; #1101):
        - every envelope search of the run (each round of offers, the plan without the metamod crafts, an Awakener's Orb's donors, each start
          option) counts the states it knows on one account of the run (`Clock.spend`): a search's net is the states left (a donor's, an equal
          share of them, as the time net shares its seconds), and the rounds share theirs (`_rounds.StatesMeter`). A search knows at most its
          net: each kernel is made on an allowance of the states it may still know, what it makes counted as it is made, each stage of the
          making (`STAGES`: an end state of the draws, a group, a spread, a way, a roll, an outcome, a state added, a spread state) on its own
          count held to that allowance (`Allowance`, #1105), and a kernel that would pass it is left unmade and the search stops there with its
          plan in hand. A stage counts the pieces it makes, not the states new to the search (#1137): one kernel's making holds at most
          `len(STAGES)` (8) times the states left, and it can be cut while its new states would still fit, when one stage makes more pieces
          than the kernel has new states (an outcome the search knows already, a way that merges with another, an end state met at an earlier
          draw). Measured on the first draw of R05 and R12 (#1137) the largest stage, the ways, made 1.17 times the kernel's states, all of
          them new; a kernel made whole is checked on its new states alone;
        - the bound's build of a search counts pieces of work (`PIECES`: a (member, offer) pair it looks at, or one offer's floor worked out,
          the binding step's included), at most `build_per_state` per state of its search's net: the time net's build takes a quarter of its
          search's seconds, and a share of a count in another unit is a ratio of the two (a planner setting, not a constant sized for a runner);
          a search that begins with a plan in hand (a round after the first plan) keeps no room for its search and has `1 + SEARCH_PER_BUILD`
          times that (#1099);
        - the Lock's check after the plan counts every state its walks meet (one per `checkpoint` of its stage), up to `states` of its own: under the time net it takes what
          the search left, and a count has nothing left once the search used its net.
        **One kernel** (#1104, #1105). The kernel of an action that draws mods is made whole from its pool's distribution
        (`abstraction.Abstraction._distribution`, `actions.draw.exact_distributions`), cached for the run, and its size is set by the pool and
        by what the kinds keep of the junk, not by `states`: where an enabled action reads the junk (a bench craft, with every method on), one
        kernel can take gigabytes. R12 at `in_states(1000)` with every method on (#1104, on the owner's server): the build stopped at 101,511 of
        100,000 pieces with its 7 distributions holding 3,160,130 outcomes (2.6 GB), the first plan's chain met one kernel of 468,779 outcomes
        (468,781 states known, the limit 1,000), and the Lock's gains grew one distribution by about 12 GB until the process was killed at 16 GB.
        The search's kernels are now counted inside their making (above, #1105): a search knows at most `states`, and the work of one of its
        kernels is bounded by `len(STAGES)` times the states it has left (one allowance per stage). That first draw of R05 has 303,948 states
        and R12's 468,779, every one new to the search (#1137), so neither route has a plan under a count below those figures (#1146). The kernels the bound's build makes (#1126) and
        the Lock's gains (#1125) are not counted inside: each counts a kernel asked for, never the work inside it, so their memory and time do
        not follow `states` yet. A run under the time net has the same kernels, and its memory net is never read inside the making of one.
        Its figure is a test setting, chosen per record by measurement, never a limit of a user's run (the site and the command keep the time
        net, OR-39, OR-40). It is the setting of every golden, fixture, benchmark record and test that checks a cost or a page of a target whose
        offers split into rounds."""
        if isinstance(states, bool) or not (isinstance(states, int) and states >= 1):
            raise ValueError(f"the budget's states net is a whole number of states, one or more; got {states!r}")
        return cls(None, None, None, states, gap, build_per_state)

    @classmethod
    def default(cls) -> "Budget":
        """OR-33's budget: about a minute aimed at, a net of 10 minutes, and `MEMORY_SHARE` of the machine's memory (none where it cannot be read)."""
        return cls(AIM_SECONDS, NET_SECONDS, default_memory_mb())

    def start(self) -> "Clock":
        return Clock(self)


def default_memory_mb() -> float | None:
    """`MEMORY_SHARE` of the machine's physical memory, in MB, or None where the machine does not say."""
    total = physical_mb()
    return None if total is None else MEMORY_SHARE * total


@dataclass(frozen=True)
class Binding:
    """A limit that stopped a stage: which stage, which limit (`TIME`, `MEMORY`, `STATES`), its figure and what was reached when it stopped.

    `what` says in words what the stage gave up or kept (OR-13), e.g. "no plan found yet" or "the coarser step was kept"."""

    stage: str
    limit: str
    given: float
    reached: float
    what: str = ""
    kept: float = 0.0  # MB a memory limit kept free for what follows the stage (the pricing of the plan after a search's stop, #2243)

    @property
    def early(self) -> bool:
        """Whether the stage stopped at least `EARLY_SECONDS` before its time limit, to leave room for what follows (not a reading of the clock a
        moment short of the limit: a clock's steps are as coarse as 15 ms on Windows)."""
        return self.limit == TIME and self.given - self.reached >= EARLY_SECONDS

    def words(self) -> str:
        """The binding in a player's words: "the search stopped at the time limit of 600 s (601 s spent): no plan found yet"."""
        if self.early:  # a stage that stopped early to leave room for what follows it (the bound's build)
            figure = f"{self.given - self.reached:,.0f} s before the time limit of {self.given:,.0f} s, to leave room for what follows ({self.reached:,.0f} s spent)"
        elif self.limit == TIME:
            figure = f"the time limit of {self.given:,.0f} s ({self.reached:,.0f} s spent)"
        elif self.limit == MEMORY:
            figure = f"the memory limit of {self.given:,.0f} MB ({self.reached:,.0f} MB held" + (
                f", and {self.kept:,.0f} MB kept free to work out the cost of the plan after the stop)" if self.kept else ")"
            )
        else:
            figure = f"the limit of {self.given:,.0f} {self.limit} ({self.reached:,.0f} reached)"
        return f"{self.stage} stopped {'' if self.early else 'at '}{figure}" + (f": {self.what}" if self.what else "")


class BudgetExceeded(BaseException):
    """A checkpoint past the net: the stage stops at once. A `BaseException`, so that no `except Exception` of a stage runs on past it."""

    def __init__(self, binding: Binding) -> None:
        super().__init__(binding.words())
        self.binding = binding

    def __reduce__(self):  # a pool worker that meets the net hands the stop back to its parent, which unpickles it
        return (BudgetExceeded, (self.binding,))


@dataclass
class Clock:
    """The clock of one run: when it began, what it may take, and the limits that bound (`bindings`, in the order they bound)."""

    budget: Budget
    began: float = field(default_factory=lambda: time.perf_counter())
    bindings: list[Binding] = field(default_factory=list)
    stage: str = "the plan"  # the stage running now (`stage`), named in a binding a checkpoint meets
    what: str = NO_PLAN  # what a stop of that stage leaves, as the answer says it (OR-13)
    stops: bool = True  # whether a checkpoint stops the stage; False for a stage that stops itself at its own net and keeps what it found (the search)
    spent: int = 0  # a run counted in states: the states its envelope searches knew, on one account (`spend`, `states_left`)
    cap: int | None = None  # a run counted in states: the checkpoints the running stage's walk may pass, one per state (`stage(states=)`)
    walked: int = 0  # the checkpoints met under `cap`
    _memory_read: float = field(default=-math.inf, repr=False)
    _memory: float | None = field(default=None, repr=False)

    def elapsed(self) -> float:
        return time.perf_counter() - self.began

    def left(self) -> float | None:
        """The seconds left to the net, never below 0; None with no time net."""
        given: Budget = self.budget
        if given.seconds is None:
            return None
        return max(given.seconds - self.elapsed(), 0.0)

    def states_left(self) -> int | None:
        """The states left on the run's account (`spend`), never below 0; None with no states net."""
        given: Budget = self.budget
        return None if given.states is None else max(given.states - self.spent, 0)

    def spend(self, states: int | None) -> None:
        """Count on the run's account the states an envelope search knew (a run counted in states; nothing otherwise)."""
        if self.budget.counted and states:
            self.spent += int(states)

    def memory(self, fresh: bool = False) -> float | None:
        """The memory this process holds, in MB, read at most every `MEMORY_POLL_SECONDS` unless `fresh`."""
        now = time.perf_counter()
        if fresh or now - self._memory_read >= MEMORY_POLL_SECONDS:
            self._memory, self._memory_read = process_mb(), now
        return self._memory

    def over(self, stage: str, what: str = "", held: float | None = None) -> Binding | None:
        """The binding a stage meets now, if the time or the memory net is reached; nothing is recorded (`bind` does that).

        `held` is the memory to compare with the net when the caller read it itself (a pool: this process and its workers); else this process's."""
        given: Budget = self.budget
        seconds = given.seconds
        if seconds is not None:
            spent = self.elapsed()
            if spent >= seconds:
                return Binding(stage, TIME, seconds, spent, what)
        if given.memory_mb is not None:
            if held is None:
                held = self.memory()
            if held is not None and held >= given.memory_mb:
                return Binding(stage, MEMORY, given.memory_mb, held, what)
        return None

    def bind(self, binding: Binding) -> Binding:
        """Record that `binding` stopped its stage (once: a stop seen again by an outer stage is not listed twice)."""
        if binding not in self.bindings:
            self.bindings.append(binding)
        return binding

    def check(self, stage: str, what: str = "") -> None:
        """Raise `BudgetExceeded` (and record the binding) when the net is reached; otherwise nothing."""
        found = self.over(stage, what)
        if found is not None:
            raise BudgetExceeded(self.bind(found))


_active: contextvars.ContextVar[Clock | None] = contextvars.ContextVar("crafting_system_budget_clock", default=None)  # per thread and task: two plans at once (the website service) each have their own


def active() -> Clock | None:
    """The clock of the run in progress, or None outside one (a library call with no budget)."""
    return _active.get()


@contextlib.contextmanager
def running(clock: Clock | None) -> Iterator[Clock | None]:
    """Make `clock` the run's clock for the block; a block inside a run that already has one keeps the run's (one clock per run)."""
    outer = _active.get()
    if outer is not None or clock is None:
        yield outer
        return
    token = _active.set(clock)
    try:
        yield clock
    finally:
        _active.reset(token)


@contextlib.contextmanager
def apart(clock: Clock) -> Iterator[Clock]:
    """Make `clock` the active clock for the block, even inside a run that has one: a part of the run with a limit of its own (each start
    option's share of the break-evens, `planner._starts.with_break_evens`, #2152). The run's clock goes on counting its own time, and a run
    counted in states is charged the states the part spent; what stopped the part is on `clock`, never on the run's."""
    outer = _active.get()
    token = _active.set(clock)
    try:
        yield clock
    finally:
        _active.reset(token)
        if outer is not None:
            outer.spend(clock.spent)


def checkpoint() -> None:
    """Stop the running stage (`BudgetExceeded`) when the run's net is reached; nothing outside a run. Cheap enough for every state of a walk:
    it reads the clock every time and the memory at most every `MEMORY_POLL_SECONDS`."""
    clock = _active.get()
    if clock is not None and clock.stops:
        if clock.cap is not None:  # a stage of a run counted in states: one state of its walk (`stage(states=)`), never the clock
            clock.walked += 1
            if clock.walked > clock.cap:
                raise BudgetExceeded(clock.bind(Binding(clock.stage, STATES, clock.cap, clock.walked, clock.what)))
        clock.check(clock.stage, clock.what)


# The stages of a kernel's making, each counted on its own (`Allowance.add`, #1105, #1137): the draw walk's end states (every step's, the
# intermediate ones included), its groups of end states, the entries of a part's spread over its labels, the ways of spreading a group,
# the entries of an outcome spread over roll laws before the last, the outcomes of concrete rolls, the states added to the kernel and the
# states a spend spreads them over. A making holds at most `len(STAGES)` times its allowance.
STAGES = ("end state", "group", "spread", "way", "roll", "outcome", "state", "spread state")


class OutcomesCut(BaseException):
    """The making of one kernel made more outcomes than its `Allowance` (a run counted in states, #1105): the kernel is left unmade.

    A `BaseException`, like `BudgetExceeded`, so that no `except Exception` (or `except ValueError`, a refusal) inside the making swallows it; the
    envelope search that opened the allowance catches it and ends there as at its states net, keeping the plan in hand (`_envelope.Search._kernel`).
    """

    def __init__(self, allowance: "Allowance", stage: str) -> None:
        made = allowance.made[stage]
        super().__init__(f"the making of one kernel made {made:,} {stage}s, {allowance.given:,} were allowed")
        self.given = allowance.given
        self.made = made
        self.stage = stage


@dataclass
class Allowance:
    """The outcomes the kernel being made may still make (#1105): the states its search may still know under a count.

    One kernel of a drawing action is made whole from its pool's distribution (`actions.draw.exact_distributions`), hundreds of thousands of
    outcomes for a pool whose junk is tracked, and the count between two kernels never sees them: one expansion took R05 at a net of 1,000
    states to 303,950 (#1101). The engine and the kernel's assembly count here what they make as they make it, each stage of the making on its
    own count (`stage`, one of `STAGES`: an end state of the draws, a group of them, a spread built, a way of drawing grown, a roll spread, an
    outcome of concrete rolls, a state of the kernel added, a spread state; `made`), each as it is built, and the first stage to pass `given`
    raises `OutcomesCut`. Each stage is held to `given` apart, because one outcome is met once at each stage: a sum over the stages would cut
    a kernel of a few new states at a fraction of the net (#1137). So every structure of the making holds at most `given` entries (the
    multinomial table of one roll law, `_rolls.multinomial`, is the one left uncounted: its size is set by the law's values, not by the
    pool), and a kernel made whole still has its new states checked against the net by its search. Only a search counted in states opens
    one with a `given`; elsewhere a making counts nothing.

    `ask` (with `given` None: `asking`, #1238, #1217) is the net of a stage that runs on the clock: the making looks at the clock once every `every`
    pieces it makes (`add`, and `tick` for a piece that is not an outcome, a member of a key listed) and asks it at most every `seconds`
    (a question reads `/proc`), and once it gives a reason the making
    stops (`NetReached`, a `BaseException` like `OutcomesCut`, so that no `except` inside the making swallows it). One
    kernel of the listing draw under `Reads.influenced` grew past 12 GB with no question asked (R20 with the Orb of Dominance, #1238). A piece
    is a step of bounded work, so the questions come at a bounded interval on the clock. A count (`given` set) is never asked: a run counted
    in states stops where it stopped before, on every machine."""

    given: int | None
    made: dict[str, int] = field(default_factory=dict)
    ask: Callable[[], str | None] | None = None
    every: int = ASK_EVERY
    seconds: float = ASK_SECONDS  # the least time between two questions
    since: int = 0  # the pieces made since the clock was last looked at
    asked: float = field(default_factory=lambda: time.perf_counter())  # when `ask` was last asked (the allowance's opening at first)

    def add(self, stage: str = "state", count: int = 1) -> None:
        if self.given is not None:
            made = self.made[stage] = self.made.get(stage, 0) + count
            if made > self.given:
                raise OutcomesCut(self, stage)
        if self.ask is not None:
            self.tick(count)

    def tick(self, count: int = 1) -> None:
        """`count` pieces of work made: ask the net (`ask`) once `every` of them have been made since the clock was last looked at and `seconds` have passed since the last question, and raise `NetReached`
        with its reason once it gives one; nothing without a net."""
        if self.ask is None:
            return
        self.since += count
        if self.since >= self.every:
            self.since = 0
            now = time.perf_counter()
            if now - self.asked < self.seconds:
                return
            self.asked = now
            reason = self.ask()
            if reason is not None:
                raise NetReached(reason)


class NetReached(BaseException):
    """The net of a stage on the clock (`asking`) was reached inside the making of a kernel or of a key's members (#1238, #1217): the making is
    left unmade (nothing half made is kept: a distribution is cached only once whole), and the stage that opened the net stops as at its net,
    with `reason` in its words."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


_allowance: contextvars.ContextVar[Allowance | None] = contextvars.ContextVar("crafting_system_budget_allowance", default=None)


def allowed() -> Allowance | None:
    """The allowance of the kernel being made now (`counting`, `asking`), or None: read once by a maker, which then counts on it as it makes."""
    return _allowance.get()


def counts() -> bool:
    """Whether the making in progress is counted in states (`counting`, a `given`), not only asked."""
    allowance = _allowance.get()
    return allowance is not None and allowance.given is not None


@contextlib.contextmanager
def asking(ask: Callable[[], str | None] | None, every: int | None = None) -> Iterator[Allowance | None]:
    """Ask `ask` from the makings inside the block, looking at the clock once every `every` pieces they make (`Allowance.tick`) and asking at most every `ASK_SECONDS`: the net of a stage on the clock and on memory,
    which gives the reason once it is reached; the making then raises `NetReached` (#1238, #1217). `every` is `ASK_EVERY` by default. Nothing with `ask` None, nor inside a count (`counting`): a run counted in states keeps its stop
    points. An `asking` inside another takes its place for the block: the inner stage's net is the one that stops it."""
    outer = _allowance.get()
    if ask is None or (outer is not None and outer.given is not None):
        yield outer
        return
    token = _allowance.set(Allowance(None, ask=ask, every=ASK_EVERY if every is None else every, seconds=ASK_SECONDS))
    try:
        yield _allowance.get()
    finally:
        _allowance.reset(token)


@contextlib.contextmanager
def unasked() -> Iterator[None]:
    """No allowance in the block: the making of a pool worker, which its parent's net does not reach (the parent asks between two results)."""
    token = _allowance.set(None)
    try:
        yield
    finally:
        _allowance.reset(token)


@contextlib.contextmanager
def counting(given: int) -> Iterator[Allowance]:
    """Count the outcomes made inside the block on a fresh allowance of `given` (`Allowance`); the block's maker raises `OutcomesCut` past it."""
    allowance = Allowance(max(int(given), 0))
    token = _allowance.set(allowance)
    try:
        yield allowance
    finally:
        _allowance.reset(token)


@contextlib.contextmanager
def stage(name: str, what: str = NO_PLAN, *, stops: bool = True, states: int | None = None) -> Iterator[Clock | None]:
    """Name the stage that runs in the block and what a stop inside it leaves (a binding met there says both); nothing outside a run.

    With `stops` False the checkpoints inside the block do nothing: the stage is given the net (`Clock.left`) and stops itself between two of its
    rounds, keeping the best it found (the envelope search), where a checkpoint deep inside a round would throw that away. `states` (a run
    counted in states) is the number of checkpoints, one per state its walk meets, the stage may pass: the next one stops it with a binding in
    states; None keeps the cap of the stage around it."""
    clock = _active.get()
    if clock is None:
        yield None
        return
    saved = clock.stage, clock.what, clock.stops
    counted = clock.cap, clock.walked
    clock.stage, clock.what, clock.stops = name, what, stops
    if states is not None:
        clock.cap, clock.walked = states, 0
    try:
        yield clock
    finally:
        clock.stage, clock.what, clock.stops = saved
        if states is not None:  # a stage inside it with no cap of its own counts on its cap, and keeps the count
            clock.cap, clock.walked = counted


# ---- memory --------------------------------------------------------------------------------------------------------------------------


def process_mb(pid: int | None = None) -> float | None:
    """The resident memory of a process (this one when `pid` is None) in MB, or None where it cannot be read (#540).

    Linux: `VmRSS` of the status file of the process under proc. Windows: the working set (`GetProcessMemoryInfo`). macOS: the resident size (`proc_pidinfo`). These are
    the memory the process holds now, not its peak, so a net read twice sees it fall as well as rise.
    """
    if sys.platform == "win32":
        return _windows_mb(pid)
    found = _proc_mb(pid)
    if found is not None:
        return found
    if sys.platform == "darwin":
        return _darwin_mb(pid)
    return None


def _proc_mb(pid: int | None) -> float | None:
    try:
        with open(os.path.join(os.sep, "proc", "self" if pid is None else str(pid), "status"), encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except (OSError, ValueError):
        pass
    return None


class _Counters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("PageFaultCount", ctypes.c_uint32),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


_QUERY = 0x1000 | 0x0010  # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ


def _windows_mb(pid: int | None) -> float | None:
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Counters), ctypes.c_uint32]
        handle = kernel.GetCurrentProcess() if pid is None else kernel.OpenProcess(_QUERY, 0, pid)
        if not handle:
            return None
        try:
            counters = _Counters()
            counters.cb = ctypes.sizeof(_Counters)
            if not kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return None
            return counters.WorkingSetSize / (1024 * 1024)
        finally:
            if pid is not None:
                kernel.CloseHandle(handle)
    except (AttributeError, OSError):
        return None


class _TaskInfo(ctypes.Structure):  # struct proc_taskinfo of <sys/proc_info.h>
    _fields_ = [
        ("virtual_size", ctypes.c_uint64),
        ("resident_size", ctypes.c_uint64),
        ("total_user", ctypes.c_uint64),
        ("total_system", ctypes.c_uint64),
        ("threads_user", ctypes.c_uint64),
        ("threads_system", ctypes.c_uint64),
        ("policy", ctypes.c_int32),
        ("faults", ctypes.c_int32),
        ("pageins", ctypes.c_int32),
        ("cow_faults", ctypes.c_int32),
        ("messages_sent", ctypes.c_int32),
        ("messages_received", ctypes.c_int32),
        ("syscalls_mach", ctypes.c_int32),
        ("syscalls_unix", ctypes.c_int32),
        ("csw", ctypes.c_int32),
        ("threadnum", ctypes.c_int32),
        ("numrunning", ctypes.c_int32),
        ("priority", ctypes.c_int32),
    ]


def _darwin_mb(pid: int | None) -> float | None:
    try:
        libproc = ctypes.CDLL(os.path.join(os.sep, "usr", "lib", "libproc.dylib"))
        info = _TaskInfo()
        size = ctypes.sizeof(info)
        if libproc.proc_pidinfo(os.getpid() if pid is None else pid, 4, ctypes.c_uint64(0), ctypes.byref(info), size) != size:  # PROC_PIDTASKINFO
            return None
        return info.resident_size / (1024 * 1024)
    except (AttributeError, OSError):
        return None


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_uint32),
        ("dwMemoryLoad", ctypes.c_uint32),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def physical_mb() -> float | None:
    """The machine's physical memory in MB, or None where it cannot be read; on Linux no more than the limit of the process's container (cgroup)."""
    if sys.platform == "win32":
        try:
            status = _MemoryStatus()
            status.dwLength = ctypes.sizeof(_MemoryStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
                return status.ullTotalPhys / (1024 * 1024)
        except (AttributeError, OSError):
            pass
        return None
    try:
        total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / (1024 * 1024)
    except (AttributeError, OSError, ValueError):
        return None
    limit = _cgroup_mb()
    return total if limit is None else min(total, limit)


CGROUP_FILES = (
    os.path.join(os.sep, "sys", "fs", "cgroup", "memory.max"),
    os.path.join(os.sep, "sys", "fs", "cgroup", "memory", "memory.limit_in_bytes"),
)  # cgroup v2, then v1


def _cgroup_mb() -> float | None:
    """The memory limit of the container this process runs in, in MB, or None when it has none (`max`) or there is no such file."""
    for path in CGROUP_FILES:
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read().strip()
        except OSError:
            continue
        if text.isdigit():
            return int(text) / (1024 * 1024)
        return None
    return None
