"""Write `fixtures/short_recipe/R10-record.json.gz` and `R10-draft.json` from the saved R10 plan and the prototype's R10 recipe (#1816), and
`R10-search-A1.json.gz`, `R10-search-A2.json.gz`: the same plan as far as the recipe search reads it at one and at two signs a catch (#1967).

Run on the owner's server, where the plan file is: `uv run --no-sync python tests/short_recipe_record.py [SCRATCH_FOLDER]` (default: the parent of `CRAFTING_CACHE_DIR`). The plan was
written by older plan-making code and is read as the board pipeline reads it (`check_code=False`).
"""

import gzip
import json
import os
import sys
from pathlib import Path

from crafting_system.cli._plan_file import load_plan
from crafting_system.data import load_game_data
from crafting_system.planner import RecipeDraft, record_world

SEARCH_SECONDS = 3600.0  # the search ends by itself long before: no record is cut by the clock


def main() -> None:
    scratch = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(os.environ["CRAFTING_CACHE_DIR"]).parent  # the server's scratch folder
    plans = json.loads((scratch / "craftboard-out-1130/plans.json").read_text())
    proto = json.loads((scratch / "steps/sign/readings/fixes/outB/R10-A2-K3.json").read_text())
    draft = RecipeDraft.from_dict(proto)
    plan = load_plan(scratch / plans["R10"], load_game_data(), check_code=False).plan
    out = Path(__file__).parent / "fixtures" / "short_recipe"
    out.mkdir(parents=True, exist_ok=True)
    (out / "R10-draft.json").write_text(json.dumps(draft.to_dict(), indent=1) + "\n", encoding="utf-8")
    text = json.dumps(record_world(plan, draft, signs=2), separators=(",", ":")) + "\n"
    with gzip.GzipFile(out / "R10-record.json.gz", "wb", mtime=0) as fh:  # mtime 0: the same plan writes the same bytes
        fh.write(text.encode("utf-8"))
    for signs in (1, 2):
        text = json.dumps(record_world(plan, None, catches=3, signs=signs, seconds=SEARCH_SECONDS), separators=(",", ":")) + "\n"
        with gzip.GzipFile(out / f"R10-search-A{signs}.json.gz", "wb", mtime=0) as fh:
            fh.write(text.encode("utf-8"))


if __name__ == "__main__":
    main()
