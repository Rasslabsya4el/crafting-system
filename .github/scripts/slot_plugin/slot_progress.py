"""A pytest plugin `run_shard.py` loads into each slot (`-p slot_progress`, ticket #2254): before each test starts (its
fixtures included) it writes into the file named by `CRAFTING_SLOT_PROGRESS` the time and the test's id, one line, so a
slot killed at the shard's timeout is named in the job's log by the test it was running and for how long.

Without the variable it does nothing. Standard library only; it lives in a folder of its own so that putting it on
`PYTHONPATH` makes nothing else importable.
"""

import os
import time

PROGRESS_VARIABLE = "CRAFTING_SLOT_PROGRESS"


def pytest_runtest_logstart(nodeid, location):
    path = os.environ.get(PROGRESS_VARIABLE)
    if path:
        with open(path, "w", encoding="utf-8") as progress:
            progress.write(f"{time.time():.3f}\t{nodeid}\n")
