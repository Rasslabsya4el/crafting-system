"""The run's limits (#1881; OR-39, OR-40): a time, memory or states net is a setting of the machine the run is on, never a constant here.

The limits are PoE1's neutral `crafting_system.budget.Budget`, read from the planner settings of `crafting_system.config` (the
`[planner]` table of `crafting.toml`: `time_limit_seconds`, default 600; `memory_limit_mb`, default `"share"`, 80% of the machine's
memory; `"none"` for no limit of that kind) when the caller of `plan_target` passes none. A caller may pass its own `Budget`: a states
net (`Budget.in_states`, the same plan on every machine, for tests and measurements), or `Budget.unlimited()`.

What a limit stops is the search's walk over the states (`search.Search.actions`): before it builds a state's actions it asks the net,
and once a limit is reached every state it has not built keeps one action, "buy a new base and start again". The solve then runs over
the states searched, so the plan is an executable plan with its exact mean (every action it takes is one the game has), the best found
over those states; the answer names the limit (`Plan.stopped`, OR-13), or, when no plan reaches the goal within them, the refusal does
("no plan found yet", OR-33). One state's build asks the net too, between two actions and inside an action's making (#1905,
`search.py`), so a state that takes seconds does not carry the walk past its limit.

A time net is shared between the walk and the solve after it (#1905): the walk stops at `WALK_SHARE` of the net (a stop that leaves a
stop says so: "stopped 6 s before the time limit of 60 s, to leave room for what follows", `search.stop_words`), and the solve, on what the walk
kept, may run until `AFTER_NET` of the net past it (`budget.AFTER_NET`, 5%; the solve asks between two of its steps,
`solver.solve_packed_model(late=...)`). So a run under a time net answers by the net plus 5% of it, or past that is refused with the
reason (`entry.py`); one step of the walk's making or of the solve that has begun runs to its end, and the solve's steps are short (a
sweep or a policy evaluation, a fraction of a second on hundreds of thousands of states). The solve took 3.4 s on 14,170 states after
a 60 s walk, 5 s on 38,555 after 174 s (#1881, `.claude/scratch/t1881/`): 6% and 3% of the walk, inside the 15% the net leaves it.
A memory net holds for the walk, not for the solve after it, which allocates its arrays past it (a 4,000 MB net stopped the walk at
4,008 MB and the run peaked at about 4,430 MB, #1881).

PoE1's aim and proof gap (`Budget.aim_seconds`, `Budget.gap`) are not read: this search is one exact solve over the offered actions,
with no rounds to stop at a gap. The second time limit (`Config.second_time_limit_seconds`, #1712) is PoE1's second stage and has none
here.
"""

from collections.abc import Callable

from crafting_system.budget import AFTER_NET, Budget, Clock, default_memory_mb
from crafting_system.config import MEMORY_SHARE_SETTING, Config, load_config

STAGE = "the search"
WALK_SHARE = 0.9  # the share of a time net the walk may take; the rest, and `AFTER_NET` of the net past it, is the solve's (#1905)


def budget_of(config: Config) -> Budget:
    """The run's limits from the planner settings `config` (see the module docstring): its time and memory nets, no aim, no gap."""
    memory = config.memory_limit_mb
    if memory == MEMORY_SHARE_SETTING:
        memory = default_memory_mb()
    return Budget(aim_seconds=None, seconds=config.time_limit_seconds, memory_mb=memory, gap=0.0)  # type: ignore[arg-type]


def machine_budget() -> Budget:
    """The limits of the machine this run is on: its planner settings (`config.load_config`)."""
    return budget_of(load_config())


def solve_deadline(clock: Clock | None) -> Callable[[], bool] | None:
    """What the solve after the walk asks between two of its steps (`late`): whether the run is `AFTER_NET` of its time net past the
    net; None with no time net (see the module docstring)."""
    if clock is None or clock.budget.seconds is None:
        return None
    deadline = clock.budget.seconds * (1 + AFTER_NET)
    return lambda: clock.elapsed() >= deadline
