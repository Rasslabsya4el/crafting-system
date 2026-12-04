"""A plan says which goods it prices at a thin or an old price (#1947; OR-8): through `plan_target`, on a hand-made price file.

The file is `test_planner_entry.py`'s snapshot with Greater Essence of Ruin priced (its `ruin_priced`), its marks set by hand on the
four goods the first proof uses (`test_first_proof_movement_speed_and_the_essence_mod`): the Greater Orb of Transmutation a market
price (128 trades counted on 2026-12-03, as the snapshot has it), the Greater Orb of Augmentation an old price (2 trades counted
on the file's day; the price is the league's last market price, read 2026-12-01), Greater Essence of the Mind a thin market (3 trades
counted), Greater Essence of Ruin a line never judged (no `counted`, `thin` None: a file written before #1842). The figures are the
snapshot's, so the plan and its mean are the first proof's: a thin or an old price is offered at its figure, marked (OR-8), never
dropped and never a plain price.
"""

import dataclasses
from datetime import UTC, datetime

import pytest
from test_planner_entry import MOVEMENT_SPEED_AND_RUIN, RUIN_NAME, data, ruin_priced, snapshot  # noqa: F401 (fixtures)

from crafting_system_poe2.planner import plan_target
from crafting_system_poe2.prices.price_file import PriceEntry
from crafting_system_poe2.targets import resolve_target

TRANSMUTATION = "Greater Orb of Transmutation"
AUGMENTATION = "Greater Orb of Augmentation"
MIND = "Greater Essence of the Mind"
OLD_READ = datetime(2026, 12, 1, 9, 0, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def marked(ruin_priced):
    prices = dict(ruin_priced.prices)
    prices[TRANSMUTATION] = dataclasses.replace(prices[TRANSMUTATION], counted=128, thin=False, old=False)
    prices[AUGMENTATION] = dataclasses.replace(prices[AUGMENTATION], counted=2, thin=False, old=True, observed_at=OLD_READ)
    prices[MIND] = dataclasses.replace(prices[MIND], counted=3, thin=True, old=False)
    assert prices[RUIN_NAME] == PriceEntry(144.0, "test")  # never judged
    return dataclasses.replace(ruin_priced, prices=prices)


def line_of(plan, action: str) -> str:
    return next(line for line in plan.lines() if line.startswith(f"{action} ("))


def test_a_plan_says_which_goods_it_prices_at_a_thin_or_an_old_price(data, ruin_priced, marked):
    plan = plan_target(MOVEMENT_SPEED_AND_RUIN, marked, data, desecration=False)
    assert plan.mean_cost == plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, desecration=False).mean_cost  # offered at its figure (OR-8)
    used = {step.move.action for step in plan.steps}
    assert {TRANSMUTATION, AUGMENTATION, MIND, RUIN_NAME} <= used

    assert line_of(plan, TRANSMUTATION).startswith(f"{TRANSMUTATION} (0.5001 Exalted Orbs a use): on ")  # a market price, no mark
    assert line_of(plan, AUGMENTATION).startswith(
        f"{AUGMENTATION} (0.1 Exalted Orbs a use; an old price, the market now too thin: the last market price (2 trades counted "
        "that day; poe.ninja Currency, Runes of Aldur, read 2026-12-01)): on "
    )
    assert line_of(plan, MIND).startswith(
        f"{MIND} (0.09525 Exalted Orbs a use; a thin market, not a market price: 3 trades counted that day (poe.ninja Essences, "
        "Runes of Aldur, read 2026-12-03)): on "
    )
    assert line_of(plan, RUIN_NAME).startswith(
        f"{RUIN_NAME} (144 Exalted Orbs a use; a price not judged as a market (test, Runes of Aldur, read 2026-12-03)): on "
    )
    marks = dict(plan.marked)  # every offered good not at a market price, the snapshot's thin essences too
    assert TRANSMUTATION not in marks
    assert {name: marks[name] for name in (AUGMENTATION, MIND, RUIN_NAME)} == {
        name: marked.prices[name].words(marked) for name in (AUGMENTATION, MIND, RUIN_NAME)
    }
    assert set(marks) == {name for name, _ in plan.considered if marked.prices[name].thin is not False or marked.prices[name].old}
    restart = next(line for line in plan.lines() if line.startswith("buy a new Tasalian Greaves and start again ("))
    assert restart.startswith("buy a new Tasalian Greaves and start again (7.4 Exalted Orbs a use): on ")


def test_a_start_base_priced_by_a_thin_line_of_the_price_file_says_so(data, marked):
    """With no trade-site base of item level 82, the start is the price file's line by the base's name; a thin one is marked."""
    base = PriceEntry(3.0, "poe.ninja", "Armour", counted=1, thin=True)
    prices = dataclasses.replace(marked, bases={}, prices={**marked.prices, "Tasalian Greaves": base})
    plan = plan_target(MOVEMENT_SPEED_AND_RUIN, prices, data, desecration=False)
    assert plan.start_price == 3.0 and plan.start_fact == base.words(prices)
    assert (
        "Buy a normal Tasalian Greaves, item level 82: 3 Exalted Orbs (a thin market, not a market price: 1 trade counted that day "
        "(poe.ninja Armour, Runes of Aldur, read 2026-12-03))." in plan.lines()
    )
    market = dataclasses.replace(base, counted=40, thin=False)
    at_market = dataclasses.replace(prices, prices={**prices.prices, "Tasalian Greaves": market})
    priced = plan_target(MOVEMENT_SPEED_AND_RUIN, at_market, data, desecration=False)
    assert priced.start_fact is None and "Buy a normal Tasalian Greaves, item level 82: 3 Exalted Orbs." in priced.lines()


def test_a_replacing_essence_offered_when_asked_carries_its_price_words(data, marked):
    """A Perfect or Corrupted essence (`ReplaceWithEssence`, #1920) offered when asked carries its thin price's words as any good does,
    and left out by default its line ("Left out, offered only when asked") names them (`Unpriced.marked`). A plan with them offered
    takes minutes on these boots (#1936), so the offer is checked here and the line in `test_planner_rare_state.py`."""
    from crafting_system_poe2.actions import ReplaceWithEssence
    from crafting_system_poe2.planner import offers_for

    goal = resolve_target(MOVEMENT_SPEED_AND_RUIN, data)
    horror = "Essence of Horror"
    asked = offers_for(data, goal.base_id, marked, replacing_essences=True, desecration=False)
    replacing = [offer for offer in asked.offered if isinstance(offer.action, ReplaceWithEssence)]
    offer = next(offer for offer in replacing if data.essences[offer.action.essence_id].name == horror)
    assert offer.marked == marked.prices[horror].words(marked) and marked.prices[horror].thin
    left_out = {item.name: item.marked for item in offers_for(data, goal.base_id, marked, desecration=False).not_offered}
    assert left_out[horror] == offer.marked
