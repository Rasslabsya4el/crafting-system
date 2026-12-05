"""A bought start item holding a mod of two stats is searched on the trade site, and its plan needs no `--start-price` (#2228, OR-39, OR-55, OR-7).

`targets.buy_spec_of` searched a one-line, one-stat mod only and refused the rest, so a target whose bought start holds an added-damage mod or a
hybrid one had no plan unless the run gave its price. The buy spec now asks every line of such a mod (`targets.mod_buy_lines`):

* an added-damage line, "Adds (1-3) to (33-34) Lightning Damage to Attacks", is ONE trade stat, "Adds # to # Lightning Damage to Attacks",
  whose minimum is the average of the two lowest rolls, (1 + 33) / 2 = 17 (the trade site's reading of such a stat: open point #2255);
* each line of a hybrid mod is a filter of its own: "Adds (5-7) to (11-13) Chaos Damage" at (5 + 11) / 2 = 8 and "Attacks with this Weapon
  Penetrate (4-6)% Chaos Resistance" at 4.

The stat ids are the trade site's own list as recorded (`prices/trade_stats_recorded.json.gz`). A one-line, one-stat mod keeps its spec and key.
"""

import dataclasses
import json
from pathlib import Path
from urllib.parse import unquote

import pytest
from cli_support import R12, TODAY, price_file
from targets_support import DATA

from crafting_system.cli import main
from crafting_system.prices.query_compare import other_item
from crafting_system.prices.trade_query import BuyMod, BuySpec, StatFilter, build_query
from crafting_system.prices.trade_stats import recorded_trade_stats, resolve_buy_mod
from crafting_system.targets import buy_spec_of, load_target, mod_buy_lines

ADDED = "AddedLightningDamage5"  # "Adds (1-3) to (33-34) Lightning Damage to Attacks": one line, two stats
HYBRID = "LocalAddedChaosDamageAndPenetrationInfluence1"  # "Adds (5-7) to (11-13) Chaos Damage" / "Attacks with this Weapon Penetrate (4-6)% Chaos Resistance"
ADDED_STAT = "explicit.stat_1754445556"  # "Adds # to # Lightning Damage to Attacks" on the recorded list
CHAOS_STAT = "explicit.stat_3531280422"  # "Adds # to # Chaos Damage (Local)"
PENETRATE_STAT = "explicit.stat_3762412853"  # "Attacks with this Weapon Penetrate #% Chaos Resistance"

SWORD = """\
base: Rusted Sword
item_level: 84
influence: [hunter]
requirements:
  - family: IncreasedAttackSpeed
    min_tier: any
start: bought
start_item:
  rarity: rare
  mods:
    - mod: LocalAddedChaosDamageAndPenetrationInfluence1
      values: [5, 11, 4]
"""


@pytest.fixture()
def added_target(tmp_path):
    """R12's target with the bought amulet holding an added-damage prefix beside its fractured Lightning Resistance."""
    text = R12.read_text(encoding="utf-8").replace(
        "start_item:\n  rarity: rare\n  mods:\n",
        f"start_item:\n  rarity: rare\n  mods:\n    - mod: {ADDED}\n      values: [2, 33]\n",
    )
    path = tmp_path / "added.yaml"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture()
def hybrid_target(tmp_path):
    """A Hunter Rusted Sword bought with the hybrid Chaos Damage and Penetration prefix, crafted to an Attack Speed suffix."""
    path = tmp_path / "hybrid.yaml"
    path.write_text(SWORD, encoding="utf-8")
    return path


def _stats_of(spec) -> list[dict]:
    """The stat filters of the trade body the spec makes, as the site's JSON has them."""
    stats = recorded_trade_stats()
    filters = [resolve_buy_mod(mod, DATA.mods.values(), stats) for mod in spec.mods]
    (group,) = build_query(spec, filters).body()["query"]["stats"]
    return group["filters"]


def test_an_added_damage_mod_is_one_trade_stat_at_the_average_of_its_lowest_rolls(added_target):
    spec = buy_spec_of(DATA, load_target(added_target, DATA))

    assert BuyMod("Adds (1-3) to (33-34) Lightning Damage to Attacks", 17) in spec.mods
    assert {"id": ADDED_STAT, "disabled": False, "value": {"min": 17}} in _stats_of(spec)
    assert spec.name == (  # the key is the item's text
        "Paua Amulet, item level 84-100, Adds (1-3) to (33-34) Lightning Damage to Attacks, fractured +#% to Lightning Resistance (any tier)"
    )


def test_each_line_of_a_hybrid_mod_is_a_filter_of_its_own(hybrid_target):
    spec = buy_spec_of(DATA, load_target(hybrid_target, DATA))

    assert spec.mods == (
        BuyMod("Adds (5-7) to (11-13) Chaos Damage", 8),  # (5 + 11) / 2
        BuyMod("Attacks with this Weapon Penetrate (4-6)% Chaos Resistance", 4),
    )
    assert _stats_of(spec)[:2] == [
        {"id": CHAOS_STAT, "disabled": False, "value": {"min": 8}},
        {"id": PENETRATE_STAT, "disabled": False, "value": {"min": 4}},
    ]
    assert spec.name == (
        "Rusted Sword, item level 84-100, Hunter influence, "
        "Adds (5-7) to (11-13) Chaos Damage / Attacks with this Weapon Penetrate (4-6)% Chaos Resistance"
    )


def test_a_roll_above_the_lowest_moves_each_lines_minimum():
    # a fractured start asked at a roll (`planner._fractured_starts`): (6 + 12) / 2 = 9, and 5 on the line of one number; a half stays a half
    assert mod_buy_lines(DATA.mods[HYBRID], (6, 12, 5), fractured=True) == (
        ("Adds (5-7) to (11-13) Chaos Damage", 9),
        ("Attacks with this Weapon Penetrate (4-6)% Chaos Resistance", 5),
    )
    assert mod_buy_lines(DATA.mods[ADDED], (2, 33)) == (("Adds (1-3) to (33-34) Lightning Damage to Attacks", 17.5),)


def test_a_one_stat_mod_keeps_its_one_filter_and_its_key():
    spec = buy_spec_of(DATA, load_target(R12, DATA))
    assert spec.mods == (BuyMod("+(12-17)% to Lightning Resistance", None, fractured=True),)  # any tier (#522): no minimum
    assert spec.name == "Paua Amulet, item level 84-100, fractured +#% to Lightning Resistance (any tier)"
    assert mod_buy_lines(DATA.mods["LightningResist2"]) == (("+(12-17)% to Lightning Resistance", 12),)


def _plan_without_start_price(target: Path, tmp_path: Path, capsys) -> str:
    """Plan through the command with the start priced in the price file under its key, as a trade search stores it, and no --start-price."""
    key = buy_spec_of(DATA, load_target(target, DATA)).name
    prices = price_file()
    searched = next(entry for entry in prices.prices.values() if entry.source == "trade-api")  # a trade-site entry of the fixture, 4 Chaos
    prices = dataclasses.replace(prices, prices={**prices.prices, key: searched})
    out = tmp_path / "policy.json"
    code = main(
        [str(target), "--json", str(out), "--methods", "chaos-orb", "--time-limit", "none", "--memory-limit", "none"],
        data=DATA, prices=prices, env={}, today=TODAY,
    )  # fmt: skip
    said = capsys.readouterr()
    assert code == 0, said.err
    assert "cannot be written as a trade search" not in said.out
    assert json.loads(out.read_text(encoding="utf-8"))
    return unquote(target.with_suffix(".route.html").read_text(encoding="utf-8"))


def test_a_start_with_an_added_damage_mod_is_planned_and_its_buy_step_names_the_filter(added_target, tmp_path, capsys):
    page = _plan_without_start_price(added_target, tmp_path, capsys)

    assert "Search on the trade site" in page
    assert "Adds # to # Lightning Damage to Attacks (average at least 17)" in page  # the buy step's line, as the trade link filters it
    assert f'"id":"{ADDED_STAT}","disabled":false,"value":{{"min":17}}' in page


def test_a_start_with_a_hybrid_mod_is_planned_and_its_buy_step_names_both_filters(hybrid_target, tmp_path, capsys):
    page = _plan_without_start_price(hybrid_target, tmp_path, capsys)

    assert "Search on the trade site" in page
    assert "Adds # to # Chaos Damage (average at least 8)" in page
    assert "Attacks with this Weapon Penetrate #% Chaos Resistance (at least 4)" in page
    assert f'"id":"{CHAOS_STAT}","disabled":false,"value":{{"min":8}}' in page
    assert f'"id":"{PENETRATE_STAT}","disabled":false,"value":{{"min":4}}' in page


def test_a_line_of_fixed_numbers_is_read_at_those_numbers():
    # "Adds 1 to 5 Lightning Damage to Attacks": a tier whose two stats do not roll, (1 + 5) / 2 = 3 (checker of #2228)
    assert mod_buy_lines(DATA.mods["AddedLightningDamage1"]) == (("Adds 1 to 5 Lightning Damage to Attacks", 3),)


def test_a_stored_search_is_compared_when_a_line_has_no_minimum_beside_one_that_has():
    # a hybrid's line that shows no stat's number has no minimum; the comparison of a stored search sorted None beside a number and failed
    spec = BuySpec(name="x", base_type="Paua Amulet", rarity="rare", mods=(BuyMod("+(44-47) to maximum Energy Shield", 44), BuyMod("Regenerate 0.4% of Energy Shield per second")))
    filters = [StatFilter("explicit.stat_1", min=44), StatFilter("explicit.stat_2")]
    assert other_item(spec, build_query(spec, filters).body()) is None
    lower = [StatFilter("explicit.stat_1", min=40), StatFilter("explicit.stat_2")]
    assert other_item(spec, build_query(spec, lower).body()) == "price taken for a wider item (a lower minimum)"
