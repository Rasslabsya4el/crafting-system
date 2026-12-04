"""Shared fixtures of the PoE2 tests.

`pinned_export` is the pinned PoE2 game data, loaded offline through `load_game_data` (every file checked against the pin in
the cache, `CRAFTING_CACHE_DIR`). Where the cache does not hold it, a test that needs it is skipped, unless
`CRAFTING_POE2_DATA_REQUIRED=1` is set: then it fails. The CI job `poe2` fetches the pinned data and sets that variable (#1973),
so a missing export makes the job red instead of green with skips. Fill the cache with `python -m crafting_system_poe2.data fetch`.

The split over CI jobs is PoE1's (#2063): the hooks of `tests/shard_support.py` (`--shard`, `--shard-durations`, `--record-durations`,
`--shard-report`), so `.github/scripts/run_shard.py` runs the PoE2 suite in slots the way it runs PoE1's (docs/ci.md). That module
imports no game code; `tests/` is appended to the path, after everything else, so no module of PoE1's tests shadows another.
Run the two suites as two pytest commands, never as one: each conftest adds the same options.
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).resolve().parents[1] / "tests"))

from shard_support import (  # noqa: E402, F401  (pytest finds a hook by its name in this module)
    pytest_addoption,
    pytest_collection_modifyitems,
    pytest_runtest_logreport,
    pytest_sessionfinish,
)

from crafting_system_poe2.data import GameData, MissingDataError, load_game_data

DATA_REQUIRED_VARIABLE = "CRAFTING_POE2_DATA_REQUIRED"


def data_required() -> bool:
    return os.environ.get(DATA_REQUIRED_VARIABLE) == "1"


@pytest.fixture(scope="session")
def pinned_export() -> GameData:
    try:
        return load_game_data()
    except MissingDataError as error:
        if data_required():
            pytest.fail(f"{DATA_REQUIRED_VARIABLE}=1 and the pinned PoE2 export is not in the cache: {error}", pytrace=False)
        pytest.skip(f"the pinned PoE2 export is not in the cache: {error}")
