"""The planner's offer of a Perfect or Corrupted essence with a Crystallisation omen (#1934, `offers.offers_for`), on the planner's
excerpt and the snapshot of 2026-12-03 without its bases (as `test_planner_rare.py`): on Tasalian Greaves the replacing essences are
Essence of the Abyss, of Hysteria and of Horror; the action's outcomes are tested in `test_actions_essence_crystallisation.py`."""

import dataclasses

import pytest
from test_planner_entry import BOOTS, data  # noqa: F401 (data: the fixture)
from test_planner_rare import snapshot  # noqa: F401 (snapshot: the fixture)

from crafting_system_poe2.actions import ReplaceWithEssence
from crafting_system_poe2.items import Side
from crafting_system_poe2.planner import offers_for
from crafting_system_poe2.planner.offers import action_name

SINISTRAL, DEXTRAL = "Omen of Sinistral Crystallisation", "Omen of Dextral Crystallisation"


def test_the_planner_offers_each_replacing_essence_with_each_priced_omen_at_the_sum_of_the_prices(data, snapshot):
    """Asked (`replacing_essences`), each Perfect or Corrupted essence of the base comes alone and with each omen, at the essence's
    price plus the omen's (Essence of Horror 248.3 thin, Omen of Sinistral Crystallisation 248.3, Omen of Dextral Crystallisation
    41.7492, both market prices in the snapshot); the plan names the pair, and the thin essence's words stay on it."""
    asked = offers_for(data, BOOTS, snapshot, replacing_essences=True)
    pairs = {action_name(data, offer.action): offer for offer in asked.offered if _essence_omen(offer.action)}
    essences = {data.essences[offer.action.essence_id].name for offer in asked.offered if isinstance(offer.action, ReplaceWithEssence)}
    assert set(pairs) == {f"{essence} with {omen}" for essence in essences for omen in (SINISTRAL, DEXTRAL)}
    horror = snapshot.prices["Essence of Horror"]
    sinistral = pairs[f"Essence of Horror with {SINISTRAL}"]
    horror_id = next(essence_id for essence_id, essence in data.essences.items() if essence.name == "Essence of Horror")
    assert sinistral.action == ReplaceWithEssence(horror_id, Side.PREFIX)
    assert sinistral.price == pytest.approx(248.3 + 248.3)
    assert pairs[f"Essence of Horror with {DEXTRAL}"].price == pytest.approx(248.3 + 41.7492)
    assert sinistral.marked == f"Essence of Horror: {horror.words(snapshot)}"
    assert [item.name for item in asked.not_offered] == ["Fracturing Orb"]  # offered only when asked for itself (#2042)
    assert not any(item.name in (SINISTRAL, DEXTRAL) for item in asked.unpriced)


def test_an_omen_with_no_price_is_left_out_once_and_its_pairs_not_offered(data, snapshot):
    prices = dataclasses.replace(snapshot, prices={name: entry for name, entry in snapshot.prices.items() if name != DEXTRAL})
    asked = offers_for(data, BOOTS, prices, replacing_essences=True)
    assert [item.name for item in asked.unpriced].count(DEXTRAL) == 1
    assert not any(_essence_omen(offer.action) is Side.SUFFIX for offer in asked.offered)
    assert any(_essence_omen(offer.action) is Side.PREFIX for offer in asked.offered)


def test_not_asked_the_omens_stand_once_each_among_the_goods_offered_only_when_asked(data, snapshot):
    default = offers_for(data, BOOTS, snapshot)
    assert not any(isinstance(offer.action, ReplaceWithEssence) for offer in default.offered)
    left_out = [item.name for item in default.not_offered]
    assert left_out[-2:] == [SINISTRAL, DEXTRAL] and left_out.count(SINISTRAL) == 1


def _essence_omen(action):
    """The Crystallisation omen's side of a Perfect or Corrupted essence's offer; None for any other offer (an orb's side omen too)."""
    return action.omen if isinstance(action, ReplaceWithEssence) else None
