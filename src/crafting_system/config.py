"""Where the data, cache and output directories are (ADR-0014), and the planner setting for Memory Strands (ADR-0040).

Shared infrastructure, outside the twelve modules: it imports none of them.

For each directory the first of these wins: an environment variable, the config file,
the built-in default. The config file is `crafting.toml` at the project root, or the file
named by `CRAFTING_CONFIG` instead. Relative paths in a config file count from that file's
directory; relative paths in environment variables and built-in defaults count from the
project root. Empty environment values count as unset. Nothing here creates a directory.

The setting `memory_strands` (`[planner]` table of the config file, `true` or `false`, default `false`) turns the Memory Strands
of the planner on: the Orb of Remembrance, the Foulborn orbs, the Orb of Unravelling and the tier cut of an item with strands.
A start item with strands turns it on by itself and the command line has `--strands`; neither is read here.

The setting `recipe_starts` (same table, `true` or `false`, default `true`) lets the planner compare the plain start item with
the start items a vendor recipe can make and keep the cheapest total (ADR-0059, ticket #330). With `false`, or `--no-recipe-starts`
for one run, the plan is the one made before recipe starts existed, byte for byte. Ticket #323 will turn every method on or off the
same way; this is its first setting.

The setting `max_imprints` (same table, a whole number of at least 1, default 1) is the most imprints one item holds at a time (ADR-0060, ticket #219); the first imprint multiplies the real state space by about 200, so the default is 1 and a route that wants two sets it.

The setting `recombinator_junk_craft` (same table, default `false`) offers the recombinator variant that crafts a cheap mod on each
input first (ADR-0035, ticket #216).

The setting `price_source` (same table, `ninja`, `trade` or `both`, default `both`) says which price a bought start item is priced
with: the poe.ninja price, the trade price, or the trade price with poe.ninja as the fallback when the trade price is missing or
stale (ADR-0061 decision 2, ticket #357).

The setting `price_gap_percent` (same table, a number above zero, default 20) is the gap between the trade price and the poe.ninja
price above which the answer flags it; 20 means 20%.

The settings `time_limit_seconds` and `memory_limit_mb` (same table) are the stop-and-say-so net of one plan (OR-33, tickets #537, #825): the time
(a number above zero, default 600, OR-33's 10 minutes) and the memory (a number of MB above zero, default `"share"`: 80% of the machine's memory,
`budget.MEMORY_SHARE`) after which the planner stops and says what it found and where it stopped; `"none"` sets no limit of that kind. The command
line has `--time-limit` and `--memory-limit` for one run. The defaults are `crafting_system.budget`'s, written here again because this module
imports nothing (`tests/test_budget.py` checks they agree).

The setting `second_time_limit_seconds` (same table, a number above zero, default 14400: 4 hours; `"none"` turns it off) is the second time
limit of a craft (#1712, OR-40): a plan that is not proved when `time_limit_seconds` ends, and whose search did not finish, is planned again
up to this limit, counted from the start of the craft, and the cheaper of the two plans is the answer (`planner.PlanSettings.second_limit_seconds`);
the plan of the first limit is shown meanwhile. A second limit not past the first sets no second stage. The command line has
`--second-time-limit` for one run.

The setting `recipe_time_share` (same table, a number above 0 and at most 1, default 0.25; `"none"` turns it off) is the share of a run's
first time limit (`time_limit_seconds`) that the plain command's run gives the search of the plan's short recipe (#2261, OR-62, OR-40): the
recipe is searched once, after the plan, in the run that made it, under the run's memory net, and kept with the plan (`--save-plan` saves it;
the `page` command prints it and searches nothing). At the default 600 s it is 150 s, after the plan; a run with no time limit gives the search
the recipe finder's own budget (`planner._recipe_search.SECONDS`). `planner.PlanSettings.recipe_share` is where the planner takes it.

The setting `review_ratio` (table `[benchmark]`, a number above 0 and at most 1, default 0.5, ticket #554) is the review line of `benchmark`:
a route whose planner mean is below this share of the guide's mean prints a "needs a human" row. It is a prompt for a person to look,
never a cut of the search or a verdict (OR-12).

The setting `review_tolerance` (same table, a number above 0 and below 1, default 0.2, ticket #634) is how far the ratio of a route that a person has
reviewed may move from the ratio at review, as a share of that ratio and either way, before `benchmark` prints "NEEDS A HUMAN AGAIN"
(prices drift week to week, so a ratio of 0.057 at review stays reviewed up to 0.068 and down to 0.046). It is a prompt, never a cut.
"""

import math
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

CONFIG_FILE_NAME = "crafting.toml"
CONFIG_ENV_VAR = "CRAFTING_CONFIG"

# config key -> (environment variable, built-in default)
_PATH_SETTINGS = {
    "data": ("CRAFTING_DATA_DIR", "local/data"),
    "cache": ("CRAFTING_CACHE_DIR", "local/cache"),
    "output": ("CRAFTING_OUTPUT_DIR", "local/output"),
}

_PLANNER_SETTINGS = (
    "memory_strands", "recipe_starts", "recombinator_junk_craft", "max_imprints", "price_source", "price_gap_percent", "time_limit_seconds", "memory_limit_mb", "second_time_limit_seconds",
    "recipe_time_share",
)  # fmt: skip
TIME_LIMIT_SECONDS = 600.0  # `budget.NET_SECONDS` (OR-33)
SECOND_TIME_LIMIT_SECONDS = 14_400.0  # the second time limit of a craft not proved at the first: 4 hours (#1712, OR-40)
RECIPE_TIME_SHARE = 0.25  # the short recipe search's share of a run's first time limit (#2261; a setting of the machine, OR-40)
NO_LIMIT = "none"  # the value of a limit setting that sets no limit
MEMORY_SHARE_SETTING = "share"  # the default memory limit: `budget.MEMORY_SHARE` of the machine's memory

# values of the `price_source` setting (ADR-0061 decision 2); kept here, not imported from prices/, because this module imports nothing
PRICE_SOURCES = ("ninja", "trade", "both")


@dataclass(frozen=True)
class Config:
    data_dir: Path
    cache_dir: Path
    output_dir: Path
    memory_strands: bool = False
    recipe_starts: bool = True
    recombinator_junk_craft: bool = False
    max_imprints: int = 1
    price_source: str = "both"
    price_gap_percent: float = 20.0
    benchmark_review_ratio: float = 0.5
    benchmark_review_tolerance: float = 0.2
    time_limit_seconds: float | None = TIME_LIMIT_SECONDS  # None: no time limit
    memory_limit_mb: float | str | None = MEMORY_SHARE_SETTING  # a number of MB, `MEMORY_SHARE_SETTING`, or None: no memory limit
    second_time_limit_seconds: float | None = SECOND_TIME_LIMIT_SECONDS  # None: no second stage
    recipe_time_share: float | None = RECIPE_TIME_SHARE  # None: no short recipe searched with the plan


def find_project_root(start: Path | None = None, *, search_up_to: Path | None = None) -> Path:
    """First directory at or above `start` (default: this package) holding `pyproject.toml`.

    The walk stops after `search_up_to` (default: it goes up to the filesystem root); this lets
    a test keep it inside a temporary folder. Without a match (a non-editable install) the
    current directory is the project root.
    """
    here = (start if start is not None else Path(__file__).parent).resolve()
    limit = search_up_to.resolve() if search_up_to is not None else None
    for directory in (here, *here.parents):
        if (directory / "pyproject.toml").is_file():
            return directory
        if directory == limit:
            break
    return Path.cwd()


def load_config(env: Mapping[str, str] | None = None, project_root: Path | None = None) -> Config:
    if env is None:
        env = os.environ
    root = Path(os.path.abspath(project_root if project_root is not None else find_project_root()))

    config_file, file_base = _config_file(env, root)
    from_file, planner, benchmark = _read_document(config_file) if config_file is not None else ({}, {}, {})

    resolved = {}
    for key, (env_var, default) in _PATH_SETTINGS.items():
        if not _is_blank(env.get(env_var)):
            raw, base = env[env_var], root
        elif key in from_file:
            raw, base = from_file[key], file_base
        else:
            raw, base = default, root
        resolved[key] = _absolute(base, raw)
    return Config(
        data_dir=resolved["data"],
        cache_dir=resolved["cache"],
        output_dir=resolved["output"],
        memory_strands=planner.get("memory_strands", False),
        recipe_starts=planner.get("recipe_starts", True),
        max_imprints=planner.get("max_imprints", 1),
        recombinator_junk_craft=planner.get("recombinator_junk_craft", False),
        price_source=planner.get("price_source", "both"),
        price_gap_percent=float(planner.get("price_gap_percent", 20.0)),
        benchmark_review_ratio=float(benchmark.get("review_ratio", 0.5)),
        benchmark_review_tolerance=float(benchmark.get("review_tolerance", 0.2)),
        time_limit_seconds=_limit(planner.get("time_limit_seconds", TIME_LIMIT_SECONDS)),
        memory_limit_mb=_limit(planner.get("memory_limit_mb", MEMORY_SHARE_SETTING)),
        second_time_limit_seconds=_limit(planner.get("second_time_limit_seconds", SECOND_TIME_LIMIT_SECONDS)),  # type: ignore[arg-type]
        recipe_time_share=_limit(planner.get("recipe_time_share", RECIPE_TIME_SHARE)),  # type: ignore[arg-type]
    )


def _limit(value: object) -> float | str | None:
    """A limit setting as read (`_read_planner` checked it): `NO_LIMIT` is None, a number a float, the memory share as it is."""
    if value == NO_LIMIT:
        return None
    if value == MEMORY_SHARE_SETTING:
        return value
    return float(value)  # type: ignore[arg-type]


def _is_blank(value: str | None) -> bool:
    """Unset, empty or only whitespace."""
    return value is None or not value.strip()


def _absolute(base: Path, raw: str) -> Path:
    """`raw` as an absolute path: a leading `~` is the home folder, a relative path counts from `base`."""
    try:
        path = Path(raw).expanduser()
    except RuntimeError as error:  # no home folder can be found
        raise ValueError(f"cannot expand {raw!r}: {error}") from error
    return Path(os.path.abspath(base / path))


def _config_file(env: Mapping[str, str], root: Path) -> tuple[Path | None, Path]:
    """The config file to read (None if the project has none) and the directory it counts from."""
    named = env.get(CONFIG_ENV_VAR)
    if not _is_blank(named):
        path = _absolute(root, named)
        if not path.is_file():
            raise ValueError(f"{CONFIG_ENV_VAR} names a config file that does not exist: {path}")
        return path, path.parent
    project_file = root / CONFIG_FILE_NAME
    return (project_file if project_file.is_file() else None), root


def _read_document(path: Path) -> tuple[dict[str, object], dict[str, object], dict[str, object]]:
    """The `[paths]`, `[planner]` and `[benchmark]` tables of a config file, each checked."""
    try:
        document = tomllib.loads(path.read_bytes().decode("utf-8-sig"))
    except UnicodeDecodeError as error:
        raise ValueError(f"{path}: not a UTF-8 text file (save it as UTF-8): {error}") from error
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path}: not valid TOML: {error}") from error

    unknown_tables = sorted(set(document) - {"paths", "planner", "benchmark"})
    if unknown_tables:
        raise ValueError(f"{path}: unknown key {unknown_tables[0]!r} (only [paths], [planner] and [benchmark] are allowed)")
    paths = document.get("paths", {})
    if not isinstance(paths, dict):
        raise ValueError(f"{path}: 'paths' must be a table")

    for key, value in paths.items():
        if key not in _PATH_SETTINGS:
            raise ValueError(
                f"{path}: unknown key {key!r} in [paths] (known: {', '.join(_PATH_SETTINGS)})"
            )
        if not isinstance(value, str) or _is_blank(value):
            raise ValueError(f"{path}: [paths] {key!r} must be a non-empty string")
    return paths, _read_planner(path, document.get("planner", {})), _read_benchmark(path, document.get("benchmark", {}))


def _read_benchmark(path: Path, table: object) -> dict[str, object]:
    if not isinstance(table, dict):
        raise ValueError(f"{path}: 'benchmark' must be a table")
    for key, value in table.items():
        if key == "review_ratio":
            if not (_is_percent(value) and value <= 1):
                raise ValueError(f"{path}: [benchmark] {key!r}: must be a number above 0 and at most 1 (0.5 means a planner at half the guide's cost)")
        elif key == "review_tolerance":
            if not (_is_percent(value) and value < 1):
                raise ValueError(
                    f"{path}: [benchmark] {key!r}: must be a number above 0 and below 1 (0.2 means a ratio may move by a fifth of the ratio at review; "
                    "1 or more would never flag a drop)"
                )
        else:
            raise ValueError(f"{path}: unknown key {key!r} in [benchmark] (known: review_ratio, review_tolerance)")
    return table


def _read_planner(path: Path, planner: object) -> dict[str, object]:
    if not isinstance(planner, dict):
        raise ValueError(f"{path}: 'planner' must be a table")
    for key, value in planner.items():
        if key not in _PLANNER_SETTINGS:
            raise ValueError(
                f"{path}: unknown key {key!r} in [planner] (known: {', '.join(_PLANNER_SETTINGS)})"
            )
        if key == "max_imprints":
            if not (type(value) is int and value >= 1):
                raise ValueError(f"{path}: [planner] 'max_imprints' must be a whole number of at least 1")
        elif key == "price_source":
            if type(value) is not str or value not in PRICE_SOURCES:
                raise ValueError(f"{path}: [planner] {key!r}: must be one of ninja, trade, both")
        elif key in ("time_limit_seconds", "memory_limit_mb", "second_time_limit_seconds"):
            allowed = (NO_LIMIT, MEMORY_SHARE_SETTING) if key == "memory_limit_mb" else (NO_LIMIT,)
            if value not in allowed and not _is_percent(value):
                words = " or ".join(f'"{each}"' for each in allowed)
                raise ValueError(f"{path}: [planner] {key!r}: must be a number above zero or {words}")
        elif key == "recipe_time_share":
            if value != NO_LIMIT and not (_is_percent(value) and value <= 1):
                raise ValueError(f'{path}: [planner] {key!r}: must be a number above 0 and at most 1 (0.25 means a quarter of the time limit) or "none"')
        elif key == "price_gap_percent":
            if not _is_percent(value):
                raise ValueError(
                    f"{path}: [planner] {key!r}: must be a number of percent above zero (20 means 20%)"
                )
        elif type(value) is not bool:
            raise ValueError(f"{path}: [planner] {key!r} must be true or false")
    return planner


def _is_percent(value: object) -> bool:
    """A finite int or float above zero; a bool is not a number here."""
    if type(value) not in (int, float):
        return False
    return math.isfinite(value) and value > 0
