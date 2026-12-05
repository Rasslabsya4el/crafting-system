"""The short recipes of the hand prototype re-priced through the planner's entry (#1816, PR 1), to the cent of the prototype's figures.

`fixtures/short_recipe/R10-record.json.gz` is the R10 plan's own kernel as far as its recipe reads it (`record_world`, written on the server
by `python tests/short_recipe_record.py`): it runs everywhere, CI on Ubuntu and Windows included. The five recipes on their saved plans run
only where the plan files are (the owner's server: `CRAFTING_RECIPE_PLANS`, or the parent of `CRAFTING_CACHE_DIR`, holds `craftboard-out-1130/plans.json`);
elsewhere they are skipped.
"""

from __future__ import annotations

import gzip
import json
import math
import os
from pathlib import Path

import pytest

from crafting_system.cli._recipe_text import recipe_text
from crafting_system.planner import RecipeDraft, RecipeRefused, RecordedWorld, short_recipe

HERE = Path(__file__).parent / "fixtures" / "short_recipe"

# the prototype's totals (start item + steps + finish), rules 1-5, two signs a catch at most, three catches a step
SAVED = {"R10": 38.795044430456, "R12": 40.93, "R05": 108.62749165091661, "R08": 208.01, "R09": 146.42}
OVER = {"R10": 0.0, "R12": 0.0, "R05": 0.0, "R08": 0.190, "R09": 0.231}  # the price of simplicity the prototype gave, to 0.1%


def test_r10_recorded_kernel_reprices_to_the_cent():
    with gzip.open(HERE / "R10-record.json.gz", "rt", encoding="utf-8") as fh:
        record = json.load(fh)
    draft = RecipeDraft.from_dict(json.loads((HERE / "R10-draft.json").read_text(encoding="utf-8")))
    r = short_recipe(RecordedWorld(record), draft, signs=2)
    assert round(r.mean, 2) == 38.80 and math.isclose(r.mean, SAVED["R10"], rel_tol=1e-9)
    assert math.isclose(r.plan_mean, 38.79504443045601, rel_tol=1e-9)
    # play order (#2135 g): the Beastcraft that mends an essence's miss comes before the bench craft every finished item passes through
    assert [s.action for s in r.steps] == ["Shrieking Essence of Spite", "Beastcraft Add Prefix Remove Suffix",
                                          "Bench craft (21-25)% chance to Avoid Elemental Ailments"]
    # rule 10: Beastcraft's 'no Intelligence -> again' only met items it refuses; it now leads straight to the essence step
    beast = r.steps[1]
    assert any(c.to == 1 for c in beast.catches) and r.normalised
    text = recipe_text(r)
    assert "Shrieking Essence of Spite always gives" in text and "(a suffix)" in text
    # the owner's form asks one sign a catch: the R10 draft has a catch of two, so it is refused under the default
    with pytest.raises(RecipeRefused, match="too many signs"):
        short_recipe(RecordedWorld(record), draft)


# the server's scratch folder: named, or the parent of the shared game-data folder (`CRAFTING_CACHE_DIR`, CLAUDE.md "Data")
PLANS = os.environ.get("CRAFTING_RECIPE_PLANS") or (str(Path(os.environ["CRAFTING_CACHE_DIR"]).parent) if os.environ.get("CRAFTING_CACHE_DIR") else ".")
DRAFTS = Path(PLANS) / "steps/sign/readings/fixes/outB"


@pytest.mark.parametrize("craft", sorted(SAVED))
def test_saved_plan_reprices_to_the_cent(craft):
    plans = Path(PLANS) / "craftboard-out-1130/plans.json"
    draft_file = DRAFTS / f"{craft}-A2-K3.json"
    if not plans.exists() or not draft_file.exists():
        pytest.skip("the saved plans live on the owner's server only")
    from crafting_system.cli._plan_file import load_plan
    from crafting_system.data import load_game_data

    plan = load_plan(Path(PLANS) / json.loads(plans.read_text())[craft], load_game_data(), check_code=False).plan
    r = short_recipe(plan, RecipeDraft.from_dict(json.loads(draft_file.read_text())), signs=2)
    assert round(r.mean, 2) == round(SAVED[craft], 2)
    assert abs(r.over_plan - OVER[craft]) < 0.0005


def test_r10_record_is_the_saved_plan_kernel():
    plans = Path(PLANS) / "craftboard-out-1130/plans.json"
    draft_file = DRAFTS / "R10-A2-K3.json"
    if not plans.exists() or not draft_file.exists():
        pytest.skip("the saved plans live on the owner's server only")
    from crafting_system.cli._plan_file import load_plan
    from crafting_system.data import load_game_data
    from crafting_system.planner import record_world

    plan = load_plan(Path(PLANS) / json.loads(plans.read_text())["R10"], load_game_data(), check_code=False).plan
    fresh = json.loads(json.dumps(record_world(plan, RecipeDraft.from_dict(json.loads(draft_file.read_text())), signs=2)))
    with gzip.open(HERE / "R10-record.json.gz", "rt", encoding="utf-8") as fh:
        assert fresh == json.load(fh)


def test_r10_text_in_one_mod_format_with_what_a_beast_craft_takes():
    # the words of the plan's world (#2135 b, c, i): every mod line `text · T2`, a bench craft `· crafted`, the beast craft's rare beasts
    # named as the goods they are, at the planner's fixed price, and what one use takes said on its step
    with gzip.open(HERE / "R10-record.json.gz", "rt", encoding="utf-8") as fh:
        record = json.load(fh)
    draft = RecipeDraft.from_dict(json.loads((HERE / "R10-draft.json").read_text(encoding="utf-8")))
    text = recipe_text(short_recipe(RecordedWorld(record), draft, signs=2))
    assert "(T1)" not in text and "(T2)" not in text and "bench craft (" not in text and "essence mod" not in text
    assert "- prefix: 30% increased Movement Speed · T2" in text
    assert "- suffix: (21-25)% chance to Avoid Elemental Ailments · crafted" in text
    assert "(one use takes 1 × Farric Wolf Alpha and 3 × rare beast of any kind)" in text
    assert "- rare beast of any kind: 1.000 c (approximate: no price list holds them: a fixed price is used)" in text
    # OR-47: the essence's mod by its essence on the essence's step; on the target, its tier or the essence (a step is reached both ways)
    assert "Shrieking Essence of Spite always gives +(43-50) to Intelligence · from the Shrieking essence (a suffix)" in text
    assert "- suffix: +(43-50) to Intelligence · T2, which the Shrieking essence also makes" in text
    assert "Prices (league Allflame, fetched 2026-07-31):" in text
