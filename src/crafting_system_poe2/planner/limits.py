"""The run's limits (#1881; OR-39, OR-40): a time, memory or states net is a setting of the machine the run is on, never a constant here.

The limits are PoE1's neutral `crafting_system.budget.Budget`, read from the planner settings of `crafting_system.config` (the
`[planner]` table of `crafting.toml`: `time_limit_seconds`, default 600; `memory_limit_mb`, default `"share"`, 80% of the machine's
memory; `"none"` for no limit of that kind) when the caller of `plan_target` passes none. A caller may pass its own `Budget`: a states
net (`Budget.in_states`, the same plan on every machine, for tests and measurements), or `Budget.unlimited()`.

What a limit stops is the search's walk over the states (`search.Search.actions`): before it builds a state's actions it asks the net,
and once a limit is reached every state it has not built keeps one action, "buy a new base and start again". The solve then runs over
the states searched, so the plan is an executable plan with its exact mean (every action it takes is one the game has), the best found
over those states; the answer names the limit (`Plan.stopped`, OR-13), or, when no plan reaches the goal within them, the refusal does
("no plan found yet", OR-33). The solve itself, after the walk, is not stopped: it runs on what the walk kept, on packed arrays (a few seconds for
tens of thousands of states, `entry.py`). A memory net holds for the walk, not for the solve after it, which allocates its arrays past it
(a 4,000 MB net stopped the walk at 4,008 MB and the run peaked at about 4,430 MB, #1881).

PoE1's aim and proof gap (`Budget.aim_seconds`, `Budget.gap`) are not read: this search is one exact solve over the offered actions,
with no rounds to stop at a gap. The second time limit (`Config.second_time_limit_seconds`, #1712) is PoE1's second stage and has none
here.
"""

from crafting_system.budget import Budget, default_memory_mb
from crafting_system.config import MEMORY_SHARE_SETTING, Config, load_config

STAGE = "the search"


def budget_of(config: Config) -> Budget:
    """The run's limits from the planner settings `config` (see the module docstring): its time and memory nets, no aim, no gap."""
    memory = config.memory_limit_mb
    if memory == MEMORY_SHARE_SETTING:
        memory = default_memory_mb()
    return Budget(aim_seconds=None, seconds=config.time_limit_seconds, memory_mb=memory, gap=0.0)  # type: ignore[arg-type]


def machine_budget() -> Budget:
    """The limits of the machine this run is on: its planner settings (`config.load_config`)."""
    return budget_of(load_config())
