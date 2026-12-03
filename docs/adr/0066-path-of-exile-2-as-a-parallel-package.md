# Path of Exile 2 is a parallel package that shares only the game-neutral modules

Amends ADR-0017 and adds a note to ADR-0018 ([#1833](https://github.com/Rasslabsya4el/crafting-system/issues/1833)).

ADR-0017 kept Path of Exile 2 out of scope. On 2026-12-03 the owner's direction changed that: the PoE2 planner is developed in parallel with PoE1, while the dense work on tests and the reference crafts stays on PoE1. How it is built is the dispatcher chat's call (OR-50), and this ADR is that call, taken from a design study of the same day that compared the three options below; the study is a working note of the dispatcher chat and is not in the repository, so what this ADR rests on is said here.

## Decision

1. **PoE2 lives in its own package, `src/crafting_system_poe2/`, in this repo**, installed by the same `pyproject.toml` (`[tool.uv.build-backend] module-name` lists both packages). Its tests live in `tests_poe2/`.
2. **Still one ruleset per process, now one per package.** ADR-0017 stands inside each package: `crafting_system` is pinned to one PoE1 patch, `crafting_system_poe2` will be pinned to one PoE2 patch. Nothing makes one planner serve two games.
3. **PoE2 imports from `crafting_system` only the game-neutral modules**, each by its public names (`from crafting_system.solver import name`, never a private file such as `crafting_system.solver._graph`, a private name, or the bare package):
   - `solver`: the stochastic shortest path and its packed solve (ADR-0010, ADR-0063);
   - `risk`: the metrics of a fixed policy (ADR-0006);
   - `budget`: the run's time and memory limits;
   - `parallel`: the worker pool;
   - `config`: the settings and folders of a run (ADR-0014).

   Each of them imports only the others of this list, which is what makes them neutral; the PoE2 layering test checks that too, so a PoE1 change that made one of them read a game module would fail there first.
4. **PoE2 holds its own game modules** in ADR-0018's order: `data`, `rules`, `items`, `actions`, `abstraction`, `prices`, `targets`, `planner`. Each may import only those before it and the neutral modules above. Code it needs from PoE1's game modules is copied and reworked, never imported. When a copy turns out to be the same code in both packages (the envelope search, the offer floors, the pool draw, the rules registry, the pin and fetch of the data), it is lifted into a neutral module both import, as a PoE1 ticket in its own queue, once PoE2 plans end to end.
5. **Nothing under `crafting_system` imports `crafting_system_poe2`.** PoE1 tickets never wait for PoE2, and PoE1's recorded numbers cannot move because of it.
6. **`tests_poe2/` is outside PoE1's `testpaths`** and runs as a CI job of its own (`ci.yml`, job `poe2`: Ubuntu on a PR push, Ubuntu and Windows in the integration run, OR-57). Its result is part of `CI summary`. PoE1's shards and their time do not change.

`tests_poe2/test_layering_poe2.py` checks 3, 4 and 5 on every import written as `import` or `from ... import` (relative, inside a function) or as an `import_module` / `__import__` call with a literal name, and checks its own checker on planted sources. A name built at run time is not seen by it and is refused in review.

This ADR adds no PoE2 game rule, data or method; the package is a skeleton until the tickets after #1833. It changes nothing in what the beta is (OR-37, OR-55) or in the work on the site (OR-53).

### Considered options

- **A ruleset switch inside one planner** (a `ruleset` argument through `data`, `rules`, `items`, `actions`, `abstraction`, `targets`, `prices` and `planner`). Rejected: rule constants are read with `get_rule` at import time across the game modules, and the item, target and state types carry PoE1-only fields (influence, Eldritch implicits, Memory Strands, imprints). Making them per ruleset rewrites the files PoE1 tickets edit every day, with conflicts and a risk to PoE1's recorded numbers and speed.
- **A fork** (a second repo or a long-lived branch). Rejected: every kernel fix and speed-up of PoE1 would be ported by hand, with two process files and two CIs; OR-50's "easy to copy and rework for PoE2" would become "copied once and drifted".
- **A parallel package with no fence.** Rejected: nothing would stop PoE2 from reaching into PoE1's game modules, which is how a ruleset switch would come back by the side door.

Origin: the owner's direction of 2026-12-03 in the dispatcher chat; [#1833](https://github.com/Rasslabsya4el/crafting-system/issues/1833).
