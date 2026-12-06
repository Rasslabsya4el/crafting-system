"""R12 on the real 3.29.3.3 dump: the guide's numbers as weight shares, and the whole command (ticket #26).

These tests need the cached dump (`<cache dir>/repoe-fork/3.29.3.3/`; point `CRAFTING_CACHE_DIR` at
it) and skip cleanly without it; CI fetches it (ticket #165). The guide (PoE Vault, "Fractured-lightning-resistance +1
Lightning amulet") quotes single-draw weight shares; the pool builder reproduces them on the 3.29
weights, ADR-0020. The solver's chance that the finished item holds the mod is reported next to them
and is NOT compared with the guide: later draws of the same click feed it too.

Every test here plans with the CLASSIC offers (`cli_support.CLASSIC_KINDS`, `CLASSIC_OFFERS` below): what a target with no
`actions:` was offered before #886 turned every beta method on, so its records of before hold. It is not a test of the default plan:
with every method on, a real route gives no plan within CI's time and memory, and the heavy benchmark records those plans.
"""

from fractions import Fraction

import pytest
from abstraction_support import real_game_data
from cli_support import R12, geometric_p90_clicks, given_file, price_file, read_json
from cli_support import run as run_command

from crafting_system.actions import HarvestReforge
from crafting_system.cli import make_plan, verify, weight_share
from crafting_system.items import ExplicitMod, Item, Rarity, tier_table
from crafting_system.targets import load_target

CLASSIC_OFFERS = True  # tests/conftest.py: this module plans with `cli_support.CLASSIC_KINDS` (#886)

AMULET = "Metadata/Items/Amulets/Amulet1"
RESIST = "LightningResist1"
GEM = "GlobalLightningGemLevel1"
LIGHTNING = "lightning"
LIFEFORCE_PRICE = 0.03458  # Primal Crystallised Lifeforce on poe.ninja, Allflame, 2026-10-31
GUIDE_CHAOS_TOTAL = 213_850  # the guide's total for the natural odds: 200 / 213,850 = 0.0935%; the pool equals it since #310
RUNS = 2_000


@pytest.fixture(scope="module")
def data():
    return real_game_data()


def amulet(data, *, level: int, fractured_resist: bool) -> Item:
    mods = ()
    if fractured_resist:
        mod = data.mods[RESIST]
        low = tuple(min(stat.min, stat.max) for stat in mod.stats)
        mods = (ExplicitMod(RESIST, low, fractured=True),)
    return Item.build(data, base_id=AMULET, rarity=Rarity.RARE, item_level=level, mods=mods)


def test_reforge_lightning_is_200_in_14950(data):
    wanted, total = weight_share(data, amulet(data, level=86, fractured_resist=False), [GEM], LIGHTNING)

    assert (wanted, total) == (200, 14_950)
    assert f"{float(Fraction(wanted, total)) * 100:.3f}%" == "1.338%"


def test_reforge_lightning_with_the_fractured_lightning_resistance_is_200_in_6950(data):
    wanted, total = weight_share(data, amulet(data, level=86, fractured_resist=True), [GEM], LIGHTNING)

    assert (wanted, total) == (200, 6_950)
    assert f"{float(Fraction(wanted, total)) * 100:.2f}%" == "2.88%"


def test_the_chaos_share_at_item_level_86_is_200_in_213850_the_guides_number(data):
    wanted, total = weight_share(data, amulet(data, level=86, fractured_resist=False), [GEM], None)

    assert (wanted, total) == (200, 213_850)
    assert f"{float(Fraction(wanted, total)) * 100:.4f}%" == "0.0935%"
    assert total == GUIDE_CHAOS_TOTAL  # the 800 more it had up to #310 were IncreasedCastSpeed2Royale, a Battle Royale copy


def test_the_solver_chance_of_one_click_sits_next_to_the_shares_and_is_not_the_guides_number(data):
    target = load_target(R12, data)

    q = float(HarvestReforge(LIGHTNING).outcomes(data, target.start_item).chance_all([GEM]))

    assert q == pytest.approx(0.031717, abs=1e-6)  # 3.17% for a click, against the share 2.88%: not compared


def test_the_command_on_the_real_r12_amulet(tmp_path, data, capsys):
    q = float(HarvestReforge(LIGHTNING).outcomes(data, load_target(R12, data).start_item).chance_all([GEM]))
    click = 50 * LIFEFORCE_PRICE

    # the start given (OR-6): since #656 R12's bought start (a Rare whose every mod is fractured) is a listing whose other mods are drawn first
    # (OR-43); the command's policy, odds and shares are read on the amulet itself, whose cost a given start does not count
    code, out = run_command(tmp_path, target=given_file(tmp_path), data=data, prices=price_file(lifeforce=LIFEFORCE_PRICE, data=data))

    document = read_json(out)
    assert code == 0
    (state,) = document["states"]
    assert state["action"] == "Harvest Reforge Lightning"
    assert state["goal_chance_per_use"] == pytest.approx(q, rel=1e-12)
    totals = document["totals"]
    assert totals["mean_cost"]["value"] == pytest.approx(click / q, rel=1e-9)
    assert totals["p90"]["value"] == pytest.approx(click * geometric_p90_clicks(q), rel=1e-9)
    shares = {(s["action"], s["wanted_weight"], s["candidate_weight"]): s for s in document["single_draw_shares"]}
    harvest = shares[("Harvest Reforge Lightning", 200, 6_950)]
    assert harvest["share"] == pytest.approx(0.02878, abs=1e-5)
    assert harvest["chance_of_one_use"] == pytest.approx(q, rel=1e-12)
    assert "200/6,950 = 2.88%" in capsys.readouterr().out
    assert document["timings_seconds"]["risk_evaluate"] >= 0.0


def test_verify_agrees_with_the_computed_mean_on_the_real_amulet(data):
    plan = make_plan(data, load_target(R12, data), price_file(lifeforce=LIFEFORCE_PRICE, data=data))

    check = verify(data, plan, runs=RUNS, seed=11)

    assert check.agrees, check.reason
    assert check.report.successes == RUNS
    assert check.computed_mean == pytest.approx(4.0 + plan.mean_remaining)



def test_without_a_lifeforce_price_the_reforge_is_dropped_and_the_chaos_orb_policy_is_returned(tmp_path, data, capsys):
    code, out = run_command(tmp_path, target=given_file(tmp_path), data=data, prices=price_file(lifeforce=None, data=data))  # given (OR-6), no draw first (#656)

    document = read_json(out)
    assert code == 0
    dropped = {label: limit["names"] for limit in document["limits"] if limit["kind"] == "unpriced" for label in limit["labels"]}
    assert dropped.pop("Harvest Reforge Lightning") == ["Primal Crystallised Lifeforce"]
    assert dropped and all(name.startswith(("Bench craft", "Remove", "Harvest Reforge")) or "Essence of" in name for name in dropped)
    # the price file of this test holds no essence and no bench currency
    (state,) = document["states"]
    assert state["action"] == "Chaos Orb"
    assert 0.0 < state["goal_chance_per_use"] < 0.01  # about 0.42% a Chaos Orb, the weights are huge integers
    assert state["reach_probability"] == pytest.approx(1.0)
    assert document["totals"]["mean_cost"]["value"] == pytest.approx(1.0 / state["goal_chance_per_use"], rel=1e-9)  # a given start costs 0
    printed = capsys.readouterr().out
    assert "(no price for Primal Crystallised Lifeforce)" in printed
    (essences,) = [limit for limit in document["limits"] if limit["what"] == "These essences have no price"]  # #487: one line for them all, not one for each
    assert essences["count"] > 5 and all("Essence of" in label for label in essences["labels"]) and essences["names"] == []
    assert all(f"(no price for {label})" not in printed for label in essences["labels"])
    assert f"These essences have no price, {essences['count']:,} in all: {', '.join(essences['labels'])}." in printed
