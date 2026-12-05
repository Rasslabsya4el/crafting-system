"""A good plan whose bought start holds a mod of two stats gets its route page and exit 0 (#2221, OR-39, OR-55, OR-13).

The buy step's trade search is built from the target (`targets.buy_spec_of`), which searches one-line, one-stat mods only: an added-damage
mod ("Adds (1-3) to (33-34) Lightning Damage to Attacks", two stats) is refused with `StartBuyError`. The planner already takes that refusal
where the run gives the start's price (`planner/_plan.py`); the command's page did not, so the plan was printed and written, and the command
then failed with exit 1 and no page. The page is now written with the buy step and no trade link, and the command says why there is none.
"""

import json

import pytest
from cli_support import R12, TODAY, price_file
from targets_support import DATA

from crafting_system.cli import main
from crafting_system.targets import StartBuyError, buy_spec_of, load_target

TWO_STAT = "AddedLightningDamage5"  # "Adds (1-3) to (33-34) Lightning Damage to Attacks": one line, two stats


@pytest.fixture()
def two_stat_target(tmp_path):
    """R12's target with the bought amulet holding an added-damage prefix beside its fractured Lightning Resistance."""
    text = R12.read_text(encoding="utf-8").replace(
        "start_item:\n  rarity: rare\n  mods:\n",
        f"start_item:\n  rarity: rare\n  mods:\n    - mod: {TWO_STAT}\n      values: [2, 33]\n",
    )
    path = tmp_path / "two-stat.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_start_of_the_target_cannot_be_written_as_a_trade_search(two_stat_target):
    with pytest.raises(StartBuyError, match=TWO_STAT):
        buy_spec_of(DATA, load_target(two_stat_target, DATA))


def test_a_plan_with_a_two_stat_start_mod_writes_its_page_and_ends_0(two_stat_target, tmp_path, capsys):
    out = tmp_path / "policy.json"

    code = main(
        [str(two_stat_target), "--json", str(out), "--start-price", "5", "--methods", "harvest-reforge", "--time-limit", "none", "--memory-limit", "none"],
        data=DATA, prices=price_file(), env={}, today=TODAY,
    )  # fmt: skip

    said = capsys.readouterr()
    assert code == 0, said.err
    assert "Error" not in said.err
    page = tmp_path / "two-stat.route.html"
    assert page.is_file()
    assert json.loads(out.read_text(encoding="utf-8"))  # the plan is written as before
    assert f"Route view written to {page}" in said.out
    # the command says what the page's buy step cannot spell out, and why (OR-13)
    assert "the start item's listing cannot be written as a trade search" in said.out
    assert TWO_STAT in said.out
    assert "Search on the trade site" not in page.read_text(encoding="utf-8")  # no link that would find another item
